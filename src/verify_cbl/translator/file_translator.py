"""
Full-file COBOL to Java translator with hybrid verification.

This module translates entire COBOL files to Java, using:
- Z3 formal verification for mathematical statements (COMPUTE, ADD, etc.)
- LLM translation for control flow and I/O (IF, PERFORM, DISPLAY, etc.)

The result is a complete Java class that compiles and has formally verified
financial calculations.

Key Pattern: Context Injection
- All variable names are deterministically mapped COBOL->Java
- LLM receives exact variable names to use (no invention allowed)
- Class skeleton is generated first, LLM fills in logic only

Usage:
    >>> from verify_cbl.agent import OllamaLLM
    >>> translator = FileTranslator(llm=OllamaLLM())
    >>> result = translator.translate_file("legacy.cbl", "Modern.java")
    >>> print(f"Translated {result.statements_total} statements")
"""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from verify_cbl.agent import MigrationAgent, MockLLM
from verify_cbl.engine import FuzzingEngine
from verify_cbl.ir import NumericType, RoundingOp
from verify_cbl.parsers import (
    CobolComputeParser,
    JavaMathParser,
    JavaSymbolTable,
    JavaVariableInfo,
    read_java,
    SymbolTable,
    StatementType,
    CobolStatement,
    CobolParagraph,
    StatementClassifier,
    ProcedureDivisionParser,
)
from verify_cbl.reporting import AuditRecord, StatementAudit, VerificationMethod
from verify_cbl.scanners import DataDivisionScanner

from verify_cbl.translator.types import (
    VerificationLevel,
    TranslatedBlock,
    TranslationResult,
    LLMProvider,
    ProgressPhase,
    ProgressEvent,
    ProgressCallback,
)
from verify_cbl.translator.context import (
    NameMapper,
    TranslationContext,
)
from verify_cbl.translator.code_generator import JavaCodeGenerator


BODY_VERBS = (
    "COMPUTE|ADD|SUBTRACT|MULTIPLY|DIVIDE|MOVE|DISPLAY|ACCEPT|CALL|EVALUATE|IF|INITIALIZE"
    "|INSPECT|PERFORM|READ|REWRITE|SET|STRING|UNSTRING|WRITE"
)
"""The verbs that can start a statement inside a loop."""


class FileTranslator:
    """Full-file COBOL to Java translator with hybrid verification.

    Translates entire COBOL files to Java using:
    - Z3 formal verification for mathematical statements
    - LLM translation for control flow and I/O

    Key Feature: Context Injection
    - All variable names are deterministically mapped
    - LLM receives exact variable names to use
    - Ensures compiler-ready output

    Example:
        >>> from verify_cbl.agent import OllamaLLM
        >>> translator = FileTranslator(llm=OllamaLLM())
        >>> result = translator.translate_file("legacy.cbl", "Modern.java")
        >>> if result.success:
        ...     print(f"Translated to {result.output_file}")
    """

    # LLM prompt templates with context injection
    STRUCTURE_PROMPT = """Translate this COBOL code to Java.
Output ONLY the Java code, no explanations.

{variable_context}

COBOL code to translate:
{cobol_code}

Rules:
1. Use the EXACT variable names from the mapping above
2. Use 'this.varName' for all variable references
3. For MOVE statements: this.target = this.source; or this.target = new BigDecimal("value");
4. For DISPLAY: System.out.println("text" + this.varName);
5. For PERFORM: call the method, e.g., calcGross();
6. Do NOT declare local BigDecimal variables for mapped variables

Java code (using this.varName for all variables):"""

    CONTROL_FLOW_PROMPT = """Translate this COBOL control flow to Java.
Output ONLY the Java code, no explanations.

{variable_context}

COBOL code:
{cobol_code}

Rules:
1. Use 'this.varName' for all variable references
2. IF becomes: if (this.var.compareTo(value) > 0) {{ }}
3. ELSE becomes: else {{ }}
4. END-IF closes the block
5. For comparisons:
   - GREATER THAN: .compareTo(x) > 0
   - LESS THAN: .compareTo(x) < 0
   - EQUAL: .compareTo(x) == 0
6. Do NOT declare local variables for mapped COBOL variables

Java code:"""

    MATH_PROMPT = """Translate this COBOL mathematical statement to Java.
Output ONLY the Java statement, no explanations.

{variable_context}

COBOL: {cobol_stmt}

Rules:
1. Use BigDecimal arithmetic methods: .add(), .subtract(), .multiply(), .divide()
2. Use 'this.varName' for variable references
3. When COBOL uses ROUNDED, use .setScale(2, RoundingMode.HALF_UP)
4. When COBOL does NOT use ROUNDED, use .setScale(2, RoundingMode.DOWN)
5. Format: this.target = this.a.multiply(this.b).setScale(2, RoundingMode.HALF_UP);

Java statement:"""

    def __init__(
        self,
        llm: LLMProvider | None = None,
        max_math_attempts: int = 3,
        z3_timeout_ms: int = 2000,
        fuzzing_iterations: int = 10_000,
        fuzzing_seed: int | None = None,
        verbose: bool = True,
    ) -> None:
        """Initialize the file translator.

        Args:
            llm: LLM provider for structure translation. If None, uses MockLLM.
            max_math_attempts: Max attempts for math verification.
            z3_timeout_ms: Timeout for Z3 solver.
            fuzzing_iterations: Number of fuzzing iterations for fallback verification.
            fuzzing_seed: Explicit seed for reproducibility, or None for random.
            verbose: Print progress messages.
        """
        self.llm = llm or MockLLM()
        self.max_math_attempts = max_math_attempts
        self.z3_timeout_ms = z3_timeout_ms
        self.fuzzing_iterations = fuzzing_iterations
        self.fuzzing_seed = fuzzing_seed
        self.verbose = verbose

        self.scanner = DataDivisionScanner()
        self.parser = ProcedureDivisionParser()
        self.generator = JavaCodeGenerator()
        self.classifier = StatementClassifier()  # For re-classifying statements

        # Migration agent for math statements
        self.math_agent = MigrationAgent(
            llm=llm,
            max_attempts=max_math_attempts,
            z3_timeout_ms=z3_timeout_ms,
            verbose=False,
        )

        # Fuzzing engine for fallback verification (P0.2 industrial fix)
        self.fuzzing_engine = FuzzingEngine(num_iterations=fuzzing_iterations)

    def translate_file(
        self,
        input_path: str | Path,
        output_path: str | Path,
        audit_path: str | Path | None = None,
        class_name: str | None = None,
        progress_callback: ProgressCallback | None = None,
    ) -> TranslationResult:
        """Translate a COBOL file to Java.

        Args:
            input_path: Path to COBOL source file.
            output_path: Path for output Java file.
            audit_path: Optional path for audit JSON file (for compliance).
            class_name: Optional class name override. If not provided, derived from output_path.
            progress_callback: Optional callback for real-time progress updates.

        Returns:
            TranslationResult with translated code and statistics.
        """

        def emit(phase: ProgressPhase, msg: str, current: int = 0, total: int = 0,
                 detail: str = "", verified: bool | None = None) -> None:
            """Helper to emit progress events."""
            if progress_callback:
                progress_callback(ProgressEvent(
                    phase=phase, message=msg, current=current, total=total,
                    detail=detail, verified=verified
                ))
        input_path = Path(input_path)
        output_path = Path(output_path)

        # Create audit record for compliance tracking (P1.3)
        audit = AuditRecord.create(
            cobol_file=input_path,
            java_file=output_path,
            z3_timeout_ms=self.z3_timeout_ms,
            fuzzing_iterations=self.fuzzing_iterations,
            fuzzing_seed=self.fuzzing_seed,
        )

        # Determine class name: use provided name or derive from output path
        effective_class_name = class_name if class_name else self._derive_class_name(output_path)

        # Initialize result
        result = TranslationResult(
            success=False,
            java_code="",
            class_name=effective_class_name,
            source_file=str(input_path),
            output_file=str(output_path),
        )

        # Read source file
        if not input_path.exists():
            result.errors.append(f"File not found: {input_path}")
            return result

        content = input_path.read_text(encoding="utf-8", errors="replace")

        # Step 1: Scan DATA DIVISION for variables
        emit(ProgressPhase.SCANNING, "Scanning DATA DIVISION for variables...")
        if self.verbose:
            print(f"[1/5] Scanning DATA DIVISION...")

        scan_result = self.scanner.scan_content(content, str(input_path))
        if scan_result.errors:
            result.errors.extend(scan_result.errors)

        emit(ProgressPhase.SCANNING, f"Found {len(scan_result.variables)} variables",
             detail=f"Variables: {', '.join(v.name for v in scan_result.variables[:5])}{'...' if len(scan_result.variables) > 5 else ''}")
        if self.verbose:
            print(f"      Found {len(scan_result.variables)} variables")

        # Step 2: Create Name Mapper (deterministic mapping)
        emit(ProgressPhase.MAPPING, "Creating COBOL→Java variable mappings...")
        if self.verbose:
            print(f"[2/5] Creating variable name mapping...")

        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        emit(ProgressPhase.MAPPING, f"Mapped {len(name_mapper.get_all_java_names())} variables")
        if self.verbose:
            print(f"      Mapped {len(name_mapper.get_all_java_names())} variables")

        # Step 3: Parse PROCEDURE DIVISION
        emit(ProgressPhase.PARSING, "Parsing PROCEDURE DIVISION statements...")
        if self.verbose:
            print(f"[3/5] Parsing PROCEDURE DIVISION...")

        paragraphs = self.parser.parse_file(content)
        total_stmts = sum(len(p.statements) for p in paragraphs)
        emit(ProgressPhase.PARSING, f"Found {len(paragraphs)} paragraphs, {total_stmts} statements",
             detail=f"Paragraphs: {', '.join(p.name for p in paragraphs[:3])}{'...' if len(paragraphs) > 3 else ''}")
        if self.verbose:
            print(f"      Found {len(paragraphs)} paragraphs, {total_stmts} statements")

        # Create translation context
        ctx = TranslationContext(
            class_name=result.class_name,
            source_file=str(input_path.name),
            name_mapper=name_mapper,
            scan_result=scan_result,
            paragraphs=paragraphs,
        )

        # Step 4: Translate each paragraph
        emit(ProgressPhase.TRANSLATING, "Translating COBOL statements to Java...")
        if self.verbose:
            print(f"[4/5] Translating paragraphs...")

        translated_paragraphs: list[tuple[str, str]] = []
        stmt_count = 0
        for para_idx, para in enumerate(paragraphs):
            emit(ProgressPhase.TRANSLATING,
                 f"Translating paragraph {para.name}",
                 current=para_idx + 1, total=len(paragraphs),
                 detail=f"{len(para.statements)} statements")
            java_code = self._translate_paragraph(para, ctx, result, emit, stmt_count, total_stmts)
            translated_paragraphs.append((para.name, java_code))
            stmt_count += len(para.statements)

        # Count total statements from translated blocks (not from source statements)
        # This properly counts nested COMPUTEs inside IF-ELSE and PERFORM VARYING
        result.statements_total = len(result.blocks)

        # Step 5: Generate Java class
        emit(ProgressPhase.GENERATING, "Generating Java class structure...")
        if self.verbose:
            print(f"[5/5] Generating Java class...")

        result.java_code = self.generator.generate(
            ctx=ctx,
            paragraphs=translated_paragraphs,
            verified_count=result.statements_verified,
            llm_count=result.statements_llm,
        )

        # Write output file
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(result.java_code, encoding="utf-8")

        # Generate audit record from translated blocks (P1.3)
        for block in result.blocks:
            stmt_audit = StatementAudit(
                line_number=block.line_number,
                cobol_statement=block.original_cobol,
                java_code=block.java_code,
                verification_method=block.verification_method,
                verification_passed=block.verification_passed,
                overflow_risk=block.overflow_risk,
                counter_example=None,  # Could be populated from verification result
            )
            audit.add_statement(stmt_audit)

        # Finalize and save audit record
        audit.finalize(output_path)
        result.audit_record = audit

        if audit_path:
            audit.save_json(audit_path)
            if self.verbose:
                print(f"  Audit saved: {audit_path}")

        result.success = True

        # Emit completion
        emit(ProgressPhase.COMPLETE,
             f"Translation complete! {result.statements_verified}/{result.statements_total} verified",
             current=result.statements_total, total=result.statements_total,
             detail=f"Verified: {result.statements_verified}, LLM: {result.statements_llm}")

        if self.verbose:
            print(f"\n{'='*60}")
            print(f"Translation complete!")
            print(f"  Statements total:    {result.statements_total}")
            print(f"  Verified:            {result.statements_verified}")
            print(f"  LLM translated:      {result.statements_llm}")
            print(f"  Confidence level:    {audit.confidence_level}")
            print(f"  Output: {output_path}")
            print(f"{'='*60}")

        return result

    def _translate_paragraph(
        self,
        paragraph: CobolParagraph,
        ctx: TranslationContext,
        result: TranslationResult,
        emit: callable = None,
        stmt_offset: int = 0,
        total_stmts: int = 0,
    ) -> str:
        """Translate a single paragraph to Java."""
        java_lines: list[str] = []

        # Group consecutive non-math statements for batch LLM translation
        current_batch: list[CobolStatement] = []

        for stmt_idx, stmt in enumerate(paragraph.statements):
            # Emit progress for each statement
            if emit:
                global_idx = stmt_offset + stmt_idx + 1
                stmt_preview = stmt.text[:50] + "..." if len(stmt.text) > 50 else stmt.text
                phase = ProgressPhase.VERIFYING if stmt.is_verified_math else ProgressPhase.TRANSLATING
                emit(phase, f"Processing: {stmt_preview}",
                     current=global_idx, total=total_stmts,
                     detail=f"Type: {stmt.type.value}")
            if stmt.is_verified_math:
                # Flush any pending batch
                if current_batch:
                    batch_java = self._translate_batch_llm(current_batch, ctx, result)
                    java_lines.append(batch_java)
                    current_batch = []

                # Translate math statement with Z3 verification
                java_code = self._translate_math_statement(stmt, ctx, result)
                java_lines.append(java_code)

            elif stmt.type in (StatementType.SECTION, StatementType.PARAGRAPH):
                # Skip section/paragraph headers
                continue

            elif stmt.type == StatementType.STOP_RUN:
                # Flush batch and add return
                if current_batch:
                    batch_java = self._translate_batch_llm(current_batch, ctx, result)
                    java_lines.append(batch_java)
                    current_batch = []

                java_lines.append("return; // STOP RUN")

            else:
                # Accumulate for batch LLM translation
                current_batch.append(stmt)

        # Flush final batch
        if current_batch:
            batch_java = self._translate_batch_llm(current_batch, ctx, result)
            java_lines.append(batch_java)

        return "\n".join(java_lines)

    @staticmethod
    def _assign_to_target(java: str, stmt: CobolStatement, ctx: TranslationContext) -> str:
        """Give the value to the field of the COBOL target, not to a new local variable."""
        if not stmt.target_variable:
            return java
        field = f"this.{ctx.name_mapper.to_java(stmt.target_variable)}"
        return re.sub(r"\A\s*BigDecimal\s+\w+\s*=", f"{field} =", java)

    def _translate_math_statement(
        self,
        stmt: CobolStatement,
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> str:
        """Translate a mathematical statement with Z3 verification.

        IMPORTANT: This method ALWAYS adds a block to result.blocks,
        even when errors occur, to ensure all statements are tracked.
        """
        try:
            # Convert ADD/SUBTRACT/MULTIPLY/DIVIDE to COMPUTE format for the agent
            cobol_stmt = self._normalize_to_compute(stmt)

            # Check for COBOL intrinsic functions that need special handling
            special_java = self._handle_cobol_function(cobol_stmt, ctx, stmt)
            if special_java is not None:
                # Written from a template: nothing compared it with the COBOL
                result.verification_failures.append(
                    f"Line {stmt.line_number}: {stmt.text} - written from a template, not checked"
                )
                java_code = self._apply_context_to_java(special_java, ctx)
                block = TranslatedBlock(
                    java_code=java_code,
                    original_cobol=stmt.text,
                    verification_method="template",
                    verification_level=VerificationLevel.UNVERIFIED,
                    line_number=stmt.line_number,
                )
                result.blocks.append(block)
                return f"// FROM A TEMPLATE, not checked: {stmt.text}\n{java_code}"

            # Build variable definitions string for the agent
            vars_str = ",".join(
                f"{v.name}:{v.pic}"
                for v in ctx.scan_result.variables
                if v.name in stmt.variables_used and v.pic
            )

            # Use the migration agent
            self.llm.reset()  # Reset LLM state for fresh translation
            agent_result = self.math_agent.translate(cobol_stmt, vars_str)

            if agent_result.success:
                result.statements_verified += 1

                # Convert variable names to use this. prefix
                java_code = self._apply_context_to_java(
                    agent_result.java_code or "",
                    ctx
                )

                # Determine verification level based on method
                proved = agent_result.final_method == VerificationMethod.FORMAL
                level = VerificationLevel.PROVEN if proved else VerificationLevel.STATISTICAL

                block = TranslatedBlock(
                    java_code=java_code,
                    original_cobol=stmt.text,
                    verification_method="formal" if proved else "hybrid",
                    verification_level=level,
                    was_verified=True,
                    verification_passed=True,
                    line_number=stmt.line_number,
                )
                result.blocks.append(block)

                # Add comment showing verification
                return f"// VERIFIED: {stmt.text}\n{java_code}"

            else:
                # Verification failed - use LLM fallback with fuzzing verification (P0.2)
                error_msg = agent_result.error_message or "Z3 verification failed"
                result.verification_failures.append(
                    f"Line {stmt.line_number}: {stmt.text} - {error_msg}"
                )
                result.statements_llm += 1

                fallback = self._assign_to_target(self._translate_math_llm(stmt, ctx), stmt, ctx)

                # P0.2: Re-verify LLM output with fuzzing
                fuzzing_passed = self._verify_with_fuzzing(stmt, fallback, ctx, result)

                verification_method = "llm_fuzzing_verified" if fuzzing_passed else "llm_unverified"
                level = VerificationLevel.STATISTICAL if fuzzing_passed else VerificationLevel.LLM_UNVERIFIED
                block = TranslatedBlock(
                    java_code=fallback,
                    original_cobol=stmt.text,
                    verification_method=verification_method,
                    verification_level=level,
                    was_verified=True,
                    verification_passed=fuzzing_passed,
                    line_number=stmt.line_number,
                    error_message=error_msg if not fuzzing_passed else "",
                )
                result.blocks.append(block)

                if fuzzing_passed:
                    return f"// FUZZING VERIFIED: {stmt.text}\n{fallback}"
                else:
                    return f"// WARNING: LLM output NOT verified\n// COBOL: {stmt.text}\n{fallback}"

        except Exception as e:
            # CRITICAL: Ensure a block is ALWAYS added, even on exceptions
            # This prevents "missing" statements in the UI
            error_msg = f"Translation error: {type(e).__name__}: {str(e)}"
            result.verification_failures.append(
                f"Line {stmt.line_number}: {stmt.text} - {error_msg}"
            )
            result.statements_llm += 1

            # Create a basic fallback - just a comment with the error
            fallback = f"// ERROR: Could not translate\n// {stmt.text}\n// TODO: Manual review required"

            block = TranslatedBlock(
                java_code=fallback,
                original_cobol=stmt.text,
                verification_method="error",
                verification_level=VerificationLevel.FAILED,
                was_verified=False,
                verification_passed=False,
                line_number=stmt.line_number,
                error_message=error_msg,
            )
            result.blocks.append(block)

            return f"// ERROR: Translation failed - {error_msg}\n// COBOL: {stmt.text}\n// TODO: Manual review required"

    def _apply_context_to_java(self, java_code: str, ctx: TranslationContext) -> str:
        """Apply context to Java code - convert variable names to this.varName.

        This ensures that even if the agent generates 'varName', we convert it
        to 'this.varName' for consistency.

        Handles these cases:
        1. BigDecimal varName = ... -> this.varName = ...
        2. varName (standalone) -> this.varName
        3. BigDecimal this.varName = ... -> this.varName = ... (cleanup)
        """
        result = java_code

        # FIRST: Handle BigDecimal declarations that should be assignments
        # e.g., "BigDecimal taxAmount = ..." -> "this.taxAmount = ..."
        for java_name in ctx.name_mapper.get_all_java_names():
            # Pattern: BigDecimal varName =
            pattern = rf'BigDecimal\s+{re.escape(java_name)}\s*='
            result = re.sub(pattern, f'this.{java_name} =', result)

        # SECOND: Replace standalone variable names with this.varName
        # Be careful not to replace inside strings or where this. already present
        for java_name in ctx.name_mapper.get_all_java_names():
            pattern = rf'\b(?<!this\.)(?<!\")({re.escape(java_name)})\b(?!\")'
            result = re.sub(pattern, f'this.{java_name}', result)

        # THIRD: Cleanup any malformed "BigDecimal this.varName =" patterns
        # that might have been created by the agent or earlier passes
        for java_name in ctx.name_mapper.get_all_java_names():
            pattern = rf'BigDecimal\s+this\.{re.escape(java_name)}\s*='
            result = re.sub(pattern, f'this.{java_name} =', result)

        # FOURTH: Fix naked numeric literal assignments to BigDecimal fields
        # e.g., "this.hours = 40;" -> "this.hours = BigDecimal.valueOf(40);"
        # e.g., "this.rateHour = 25.50;" -> "this.rateHour = new BigDecimal("25.50");"
        for java_name in ctx.name_mapper.get_all_java_names():
            # Pattern for decimal numbers: this.varName = 123.45;
            decimal_pattern = rf'(this\.{re.escape(java_name)}\s*=\s*)(\d+\.\d+)\s*;'
            result = re.sub(decimal_pattern, r'\1new BigDecimal("\2");', result)
            # Pattern for integer numbers: this.varName = 123;
            int_pattern = rf'(this\.{re.escape(java_name)}\s*=\s*)(\d+)\s*;'
            result = re.sub(int_pattern, r'\1BigDecimal.valueOf(\2);', result)

        return result

    def _handle_cobol_function(
        self,
        cobol_stmt: str,
        ctx: TranslationContext,
        stmt: CobolStatement,
    ) -> str | None:
        """Handle COBOL intrinsic functions directly without LLM.

        Returns generated Java code, or None if no special handling needed.
        """
        cobol_upper = cobol_stmt.upper()

        # Check for FUNCTION NUMVAL
        if "FUNCTION NUMVAL" in cobol_upper and "ANNUITY" not in cobol_upper:
            return self._generate_numval_java(cobol_stmt, ctx, stmt)

        # Check for FUNCTION ANNUITY
        if "FUNCTION ANNUITY" in cobol_upper:
            return self._generate_annuity_java(cobol_stmt, ctx, stmt)

        # Check for FUNCTION PRESENT-VALUE
        if "FUNCTION PRESENT-VALUE" in cobol_upper:
            return self._generate_present_value_java(cobol_stmt, ctx, stmt)

        # No special handling needed
        return None

    def _generate_numval_java(
        self,
        cobol_stmt: str,
        ctx: TranslationContext,
        stmt: CobolStatement,
    ) -> str:
        """Generate Java for FUNCTION NUMVAL.

        FUNCTION NUMVAL converts a string to numeric - in Java this is a pass-through
        since we treat all variables as BigDecimal.

        Supports:
        - Simple: COMPUTE TARGET = FUNCTION NUMVAL(SOURCE).
        - Array subscript: COMPUTE TARGET (INDEX) = FUNCTION NUMVAL(SOURCE).
        """
        # Pattern with optional array subscript for target
        # COMPUTE TARGET [(INDEX)] = FUNCTION NUMVAL(SOURCE).
        match = re.search(
            r"COMPUTE\s+([A-Z][A-Z0-9-]*)"
            r"(?:\s*\(\s*([A-Z][A-Z0-9-]*)\s*\))?"  # Optional (INDEX)
            r"\s*=\s*FUNCTION\s+NUMVAL\s*\(\s*([A-Z][A-Z0-9-]*)\s*\)",
            cobol_stmt.upper(),
        )
        if not match:
            return None  # Can't parse, let LLM handle it

        target_cobol = match.group(1)
        index_cobol = match.group(2)  # May be None
        source_cobol = match.group(3)

        target_java = ctx.name_mapper.to_java(target_cobol)
        source_java = ctx.name_mapper.to_java(source_cobol)

        # Get scale from target variable PIC clause
        from verify_cbl.utils.pic_utils import extract_scale_from_pic
        scale = 2  # Default
        for var in ctx.scan_result.variables:
            if var.name.upper() == target_cobol and var.pic:
                scale = extract_scale_from_pic(var.pic)
                break

        if index_cobol:
            # Array subscript - generate array access (COBOL is 1-based, Java is 0-based)
            index_java = ctx.name_mapper.to_java(index_cobol)
            return (
                f"{target_java}[{index_java}.intValue() - 1] = "
                f"functionNumval({source_java}).setScale({scale}, RoundingMode.DOWN);"
            )
        else:
            return f"BigDecimal {target_java} = functionNumval({source_java}).setScale({scale}, RoundingMode.DOWN);"

    def _generate_annuity_java(
        self,
        cobol_stmt: str,
        ctx: TranslationContext,
        stmt: CobolStatement,
    ) -> str:
        """Generate Java for FUNCTION ANNUITY.

        COMPUTE PAYMENT = PRINCIPAL * FUNCTION ANNUITY((RATE / divisor) PERIODS).
        """
        # Parse: COMPUTE TARGET = BASE * FUNCTION ANNUITY((RATE / divisor) PERIODS).
        match = re.search(
            r"COMPUTE\s+([A-Z][A-Z0-9-]*)\s*=\s*([A-Z][A-Z0-9-]*)\s*\*\s*FUNCTION\s+ANNUITY\s*\(\s*\(\s*([A-Z][A-Z0-9-]*)\s*/\s*(\d+)\s*\)\s+([A-Z][A-Z0-9-]*)\s*\)",
            cobol_stmt.upper(),
        )
        if not match:
            return None  # Can't parse, let LLM handle it

        target_cobol = match.group(1)
        base_cobol = match.group(2)
        rate_cobol = match.group(3)
        divisor = match.group(4)
        periods_cobol = match.group(5)

        target_java = ctx.name_mapper.to_java(target_cobol)
        base_java = ctx.name_mapper.to_java(base_cobol)
        rate_java = ctx.name_mapper.to_java(rate_cobol)
        periods_java = ctx.name_mapper.to_java(periods_cobol)

        # Get scale from target variable PIC clause
        from verify_cbl.utils.pic_utils import extract_scale_from_pic
        scale = 2  # Default
        for var in ctx.scan_result.variables:
            if var.name.upper() == target_cobol and var.pic:
                scale = extract_scale_from_pic(var.pic)
                break

        # Generate using the annuityFactor helper method
        return (
            f"BigDecimal {target_java} = {base_java}.multiply("
            f"annuityFactor({rate_java}.divide(new BigDecimal(\"{divisor}\"), 20, RoundingMode.HALF_UP), "
            f"{periods_java}.intValue())).setScale({scale}, RoundingMode.DOWN);"
        )

    def _generate_present_value_java(
        self,
        cobol_stmt: str,
        ctx: TranslationContext,
        stmt: CobolStatement,
    ) -> str:
        """Generate Java for FUNCTION PRESENT-VALUE.

        COMPUTE TARGET = FUNCTION PRESENT-VALUE(RATE ARRAY(ALL)).
        The ARRAY(ALL) means all elements of the array should be summed.
        """
        # Parse: COMPUTE TARGET = FUNCTION PRESENT-VALUE(RATE ARRAY(ALL)).
        match = re.search(
            r"COMPUTE\s+([A-Z][A-Z0-9-]*)\s*=\s*"
            r"FUNCTION\s+PRESENT-VALUE\s*\(\s*"
            r"([A-Z][A-Z0-9-]*)\s+"  # Rate variable
            r"([A-Z][A-Z0-9-]*)\s*"  # Array name
            r"\(\s*ALL\s*\)\s*\)",   # (ALL) subscript
            cobol_stmt.upper(),
        )
        if not match:
            return None  # Can't parse, let LLM handle it

        target_cobol = match.group(1)
        rate_cobol = match.group(2)
        array_cobol = match.group(3)

        target_java = ctx.name_mapper.to_java(target_cobol)
        rate_java = ctx.name_mapper.to_java(rate_cobol)
        array_java = ctx.name_mapper.to_java(array_cobol)

        # Get scale from target variable PIC clause
        from verify_cbl.utils.pic_utils import extract_scale_from_pic
        scale = 2  # Default
        for var in ctx.scan_result.variables:
            if var.name.upper() == target_cobol and var.pic:
                scale = extract_scale_from_pic(var.pic)
                break

        # Generate using the presentValue helper method
        return (
            f"BigDecimal {target_java} = presentValue({rate_java}, {array_java})"
            f".setScale({scale}, RoundingMode.DOWN);"
        )

    def _translate_math_llm(self, stmt: CobolStatement, ctx: TranslationContext) -> str:
        """Fallback LLM translation for math that couldn't be verified."""
        prompt = self.MATH_PROMPT.format(
            variable_context=ctx.variable_mapping_prompt,
            cobol_stmt=stmt.text,
        )

        response = self.llm.generate(prompt)
        java_code = self._clean_llm_response(response)
        return self._apply_context_to_java(java_code, ctx)

    def _verify_with_fuzzing(
        self,
        stmt: CobolStatement,
        java_code: str,
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> bool:
        """Re-verify LLM-generated code with fuzzing (P0.2 industrial fix).

        This provides a safety net for LLM-generated code that couldn't
        be formally verified. Fuzzing tests 10k random inputs to detect
        divergences.

        Args:
            stmt: The original COBOL statement.
            java_code: The LLM-generated Java code.
            ctx: Translation context with variable mappings.
            result: Translation result for recording warnings.

        Returns:
            True if fuzzing passes (no divergence found), False otherwise.
        """
        try:
            # Build symbol table from context
            cobol_symbols = SymbolTable()
            for var in ctx.scan_result.variables:
                if var.pic:
                    cobol_symbols.define(var.name, var.pic)

            # Parse COBOL expression
            cobol_parser = CobolComputeParser(cobol_symbols, auto_declare=True)
            cobol_result = cobol_parser.parse(self._normalize_to_compute(stmt))
            cobol_expr = cobol_result.expression

            # Build shared inputs - all_variables() already returns Variable objects
            shared_inputs = cobol_symbols.all_variables()

            # Parse Java expression
            java_symbols = JavaSymbolTable()
            for name in (var.name for var in shared_inputs):
                java_symbols._variables[ctx.name_mapper.to_java(name)] = JavaVariableInfo(
                    name=name,
                    type_=NumericType.DECIMAL,
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                )

            java_parser = JavaMathParser(java_symbols, auto_declare=False)
            reading = read_java(java_code, rounding=None)
            java_expr = java_parser.parse(reading.code).expression
            if reading.rounding is not None:
                java_expr = RoundingOp(
                    operand=java_expr, scale=reading.scale, mode=reading.rounding
                )

            # Run fuzzing verification
            fuzzing_result = self.fuzzing_engine.verify_equivalence(
                cobol_expr, java_expr, shared_inputs
            )

            if not fuzzing_result.is_equivalent:
                # Fuzzing found divergence
                ce = fuzzing_result.counter_example
                if ce:
                    result.verification_failures.append(
                        f"Line {stmt.line_number}: LLM fuzzing failed - "
                        f"drift {ce.difference:.4f} at inputs {ce.inputs}"
                    )
                return False

            return True

        except Exception as e:
            # If parsing fails, we can't verify - report as unverified
            if self.verbose:
                print(f"      [Fuzzing parse error: {e}]")
            return False

    def _translate_if_with_compute(
        self,
        stmt: CobolStatement,
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> str:
        """Translate an IF-ELSE-END-IF block that contains COMPUTE statements.

        Handles nested IF-ELSE-IF structures by extracting all branches
        and verifying each COMPUTE statement individually.

        Supports:
        - Simple: IF cond COMPUTE x ELSE COMPUTE y END-IF
        - Nested: IF cond1 COMPUTE x ELSE IF cond2 COMPUTE y ELSE COMPUTE z END-IF END-IF

        Args:
            stmt: The IF statement containing the full IF-ELSE-END-IF block.
            ctx: Translation context.
            result: Translation result for tracking.

        Returns:
            Java if-else code with verified COMPUTE statements.
        """
        text = stmt.text
        text_upper = text.upper()

        # Try to extract all branches from the IF structure
        branches = self._extract_if_branches(text)

        if not branches:
            # Can't parse, fall back to generic LLM
            return self._translate_generic_llm([stmt], ctx, result)

        # Translate each branch
        java_parts = []
        for i, (condition, compute_text) in enumerate(branches):
            # Extract just the COMPUTE statement (stop at ELSE or END-IF)
            compute_clean = self._extract_single_compute(compute_text)
            if not compute_clean:
                continue

            # Create statement object for the COMPUTE
            compute_stmt = CobolStatement(
                type=StatementType.COMPUTE,
                text=compute_clean,
                line_number=stmt.line_number,
                is_mathematical=True,
                variables_used=self.classifier._extract_variables(compute_clean),
                target_variable=self.classifier._extract_target(compute_clean),
            )

            # Translate with Z3 verification
            java_code = self._translate_math_statement(compute_stmt, ctx, result)
            java_code = self._embed(java_code, "    ").lstrip()

            if condition:
                # IF or ELSE IF branch
                java_condition = self._translate_condition(condition, ctx)
                if i == 0:
                    java_parts.append(f"if ({java_condition}) {{\n    {java_code}\n}}")
                else:
                    java_parts.append(f" else if ({java_condition}) {{\n    {java_code}\n}}")
            else:
                # Final ELSE branch (no condition)
                java_parts.append(f" else {{\n    {java_code}\n}}")

        if not java_parts:
            return self._translate_generic_llm([stmt], ctx, result)

        # Combine all parts
        combined = "".join(java_parts)
        return f"// IF-ELSE block with Z3 verification\n// COBOL: {stmt.text[:80]}{'...' if len(stmt.text) > 80 else ''}\n{combined}"

    def _extract_if_branches(self, text: str) -> list[tuple[str | None, str]]:
        """Extract condition-action pairs from nested IF-ELSE structure.

        Returns list of (condition, compute_text) tuples.
        The last tuple may have condition=None for final ELSE.
        """
        branches = []
        text_upper = text.upper()

        # Find all IF conditions and their COMPUTE statements
        # Pattern: IF condition COMPUTE ... (ELSE IF condition COMPUTE ...)* (ELSE COMPUTE ...)? END-IF
        remaining = text

        # First IF
        first_if = re.match(
            r"IF\s+(.+?)\s+COMPUTE\s+",
            remaining,
            re.IGNORECASE | re.DOTALL
        )
        if not first_if:
            return []

        condition = first_if.group(1).strip()
        remaining = remaining[first_if.end():]

        # Find where this branch ends (at ELSE or END-IF)
        remaining_upper = remaining.upper()
        else_pos = self._find_else_position(remaining_upper)
        end_if_pos = remaining_upper.find("END-IF")

        if else_pos > 0 and (end_if_pos < 0 or else_pos < end_if_pos):
            # Has ELSE - extract COMPUTE before ELSE (add COMPUTE prefix back)
            compute_text = "COMPUTE " + remaining[:else_pos]
            branches.append((condition, compute_text))
            remaining = remaining[else_pos + 5:]  # Skip " ELSE"
        elif end_if_pos >= 0:
            # No ELSE - just IF...END-IF (add COMPUTE prefix back)
            compute_text = "COMPUTE " + remaining[:end_if_pos]
            branches.append((condition, compute_text))
            return branches
        else:
            # No END-IF found (add COMPUTE prefix back)
            branches.append((condition, "COMPUTE " + remaining))
            return branches

        # Process remaining ELSE IF / ELSE branches
        while remaining.strip():
            remaining = remaining.strip()
            remaining_upper = remaining.upper()

            # Check for ELSE IF
            else_if_match = re.match(
                r"IF\s+(.+?)\s+COMPUTE\s+",
                remaining,
                re.IGNORECASE | re.DOTALL
            )
            if else_if_match:
                condition = else_if_match.group(1).strip()
                remaining = remaining[else_if_match.end():]
                remaining_upper = remaining.upper()

                else_pos = self._find_else_position(remaining_upper)
                end_if_pos = remaining_upper.find("END-IF")

                if else_pos > 0 and (end_if_pos < 0 or else_pos < end_if_pos):
                    compute_text = "COMPUTE " + remaining[:else_pos]
                    branches.append((condition, compute_text))
                    remaining = remaining[else_pos + 5:]
                elif end_if_pos >= 0:
                    compute_text = "COMPUTE " + remaining[:end_if_pos]
                    branches.append((condition, compute_text))
                    break
                else:
                    branches.append((condition, "COMPUTE " + remaining))
                    break
            # Check for final ELSE (no IF)
            elif remaining_upper.startswith("COMPUTE"):
                end_if_pos = remaining_upper.find("END-IF")
                if end_if_pos >= 0:
                    compute_text = remaining[:end_if_pos]
                else:
                    compute_text = remaining
                branches.append((None, compute_text))  # None condition = final else
                break
            else:
                break

        return branches

    def _find_else_position(self, text_upper: str) -> int:
        """Find position of ELSE that's not part of ELSE IF at nesting level 0."""
        # Simple approach: find " ELSE " that's not followed immediately by "IF"
        pos = 0
        while True:
            else_pos = text_upper.find(" ELSE ", pos)
            if else_pos < 0:
                return -1
            # Check if it's ELSE IF
            after_else = text_upper[else_pos + 6:].lstrip()
            if after_else.startswith("IF "):
                # It's ELSE IF - this is still part of the chain, not a separate else
                return else_pos
            else:
                # It's a plain ELSE
                return else_pos
            pos = else_pos + 1

    def _extract_single_compute(self, text: str) -> str | None:
        """Extract a single COMPUTE statement, stopping at ELSE/END-IF/IF."""
        text = text.strip()
        text_upper = text.upper()

        # Check if it starts with COMPUTE
        if text_upper.startswith("COMPUTE"):
            # Find where the COMPUTE ends
            # Stop at ELSE, END-IF, or another IF
            end_markers = [" ELSE ", " END-IF", " IF "]
            end_pos = len(text)

            for marker in end_markers:
                pos = text_upper.find(marker)
                if pos > 0 and pos < end_pos:
                    end_pos = pos

            compute = text[:end_pos].strip()
            if not compute.endswith("."):
                compute += "."
            return compute

        # Try to find COMPUTE in the text
        compute_match = re.search(
            r"COMPUTE\s+[A-Z][A-Z0-9-]*\s*=\s*[^.]+",
            text,
            re.IGNORECASE
        )
        if compute_match:
            compute = compute_match.group(0).strip()
            if not compute.endswith("."):
                compute += "."
            return compute

        return None

    def _translate_perform_varying(
        self,
        stmt: CobolStatement,
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> str:
        """Translate a PERFORM VARYING loop with embedded math statements.

        Handles COBOL loops like:
            PERFORM VARYING WS-COUNTER FROM 1 BY 1 UNTIL WS-COUNTER > WS-LIMIT
                COMPUTE WS-X = WS-X * WS-FACTOR
                ADD WS-Y TO WS-Z ROUNDED
            END-PERFORM.

        Args:
            stmt: The PERFORM statement.
            ctx: Translation context.
            result: Translation result for tracking.

        Returns:
            Java for-loop with verified math statements.
        """
        text = stmt.text
        text_upper = text.upper()

        # Extract loop parameters: PERFORM VARYING <counter> FROM <start> BY <step> UNTIL <condition>
        loop_match = re.match(
            r"PERFORM\s+VARYING\s+(\S+)\s+FROM\s+(\S+)\s+BY\s+(\S+)\s+UNTIL\s+(.+?)\s+(?="
            rf"(?:{BODY_VERBS})(?![\w-]))",
            text,
            re.IGNORECASE | re.DOTALL
        )

        if not loop_match:
            # Can't parse, fall back to generic LLM (avoid recursion)
            return self._translate_generic_llm([stmt], ctx, result)

        counter_var = loop_match.group(1).strip()
        start_val = loop_match.group(2).strip()
        step_val = loop_match.group(3).strip()
        until_condition = loop_match.group(4).strip()

        # Convert COBOL names to Java
        counter_java = ctx.name_mapper.to_java(counter_var)
        start_java = self._translate_value(start_val, ctx)
        step_java = self._translate_value(step_val, ctx)

        # Parse the UNTIL condition (e.g., "WS-COUNTER > WS-LIMIT")
        # Convert ">" to "<=" for the for-loop condition
        cond_match = re.fullmatch(r"(\S+)\s*>\s*([^\s=]\S*)", until_condition)
        if cond_match:
            limit_var = cond_match.group(2).strip()
            limit_java = self._translate_value(limit_var, ctx)
            loop_condition = f"this.{counter_java}.compareTo({limit_java}) <= 0"
        else:
            # Try other condition patterns
            cond_match = re.fullmatch(r"(\S+)\s*>=\s*(\S+)", until_condition)
            if cond_match:
                limit_var = cond_match.group(2).strip()
                limit_java = self._translate_value(limit_var, ctx)
                loop_condition = f"this.{counter_java}.compareTo({limit_java}) < 0"
            else:
                # Can't parse condition, fall back to generic LLM (avoid recursion)
                return self._translate_generic_llm([stmt], ctx, result)

        # Extract the loop body - everything between UNTIL condition and END-PERFORM
        end_perform_pos = text_upper.find("END-PERFORM")
        if end_perform_pos < 0:
            return self._translate_generic_llm([stmt], ctx, result)

        # Find where the loop body starts (after UNTIL condition)
        loop_body = text[loop_match.end():end_perform_pos].strip()

        # Parse individual statements in the loop body
        body_statements = self._parse_loop_body(loop_body)

        # Translate each statement in the body
        translated_body_lines = []
        for body_stmt_text in body_statements:
            body_stmt_text = body_stmt_text.strip()
            if not body_stmt_text:
                continue

            # Classify the statement
            body_stmt = self.classifier.classify(body_stmt_text, stmt.line_number)

            if body_stmt.is_verified_math:
                # COMPUTE, ADD, SUBTRACT, etc.
                body_java = self._translate_math_statement(body_stmt, ctx, result)
                translated_body_lines.append(self._embed(body_java, "        "))
            elif body_stmt.type == StatementType.MOVE:
                body_java = self._translate_move(body_stmt, ctx, result)
                translated_body_lines.append(self._embed(body_java, "        "))
            else:
                result.statements_llm += 1
                result.verification_failures.append(
                    f"Line {stmt.line_number}: {body_stmt_text} - not translated inside the loop"
                )
                translated_body_lines.append(f"        // TODO, not translated: {body_stmt_text}")

        translated_body = "\n".join(translated_body_lines)

        # Generate the for-loop
        java_code = f"""// PERFORM VARYING loop translated with Z3 verification
// COBOL: {stmt.text[:80]}{'...' if len(stmt.text) > 80 else ''}
for (this.{counter_java} = {start_java}; {loop_condition}; this.{counter_java} = this.{counter_java}.add({step_java})) {{
{translated_body}
}}"""
        return java_code

    @staticmethod
    def _embed(java: str, indent: str) -> str:
        """Indent a translated statement. Only a warning keeps its comment."""
        java = re.sub(r"^// (?:VERIFIED|FUZZING VERIFIED):.*\n", "", java)
        return "\n".join(indent + line for line in java.splitlines())

    def _parse_loop_body(self, body: str) -> list[str]:
        """Parse the body of a PERFORM loop into individual statements.

        Args:
            body: The loop body text.

        Returns:
            List of statement texts.
        """
        statements = []

        # Split at the verbs that start a statement, not at a name such as WS-ADD
        positions = [
            match.start()
            for match in re.finditer(rf"(?<![\w-])(?:{BODY_VERBS})(?![\w-])", body, re.IGNORECASE)
        ]

        if not positions:
            return [body] if body.strip() else []

        # Extract statements based on positions
        for i, pos in enumerate(positions):
            end_pos = positions[i + 1] if i + 1 < len(positions) else len(body)
            stmt_text = body[pos:end_pos].strip()
            if stmt_text:
                # Add period if missing
                if not stmt_text.endswith("."):
                    stmt_text += "."
                statements.append(stmt_text)

        return statements

    def _translate_value(self, value: str, ctx: TranslationContext) -> str:
        """Translate a COBOL value to Java.

        Handles:
        - Variable names (WS-X -> this.x)
        - Numeric literals (1, 0.05)
        """
        value = value.strip()

        upper = value.upper()
        if upper in ("ZERO", "ZEROS", "ZEROES"):
            return "BigDecimal.ZERO"
        if upper in ("SPACE", "SPACES"):
            return '""'
        if value[0] in "\"'":
            return '"' + value[1:-1] + '"'
        if re.fullmatch(r"[A-Z][\w-]*", value, re.IGNORECASE):
            return f"this.{ctx.name_mapper.to_java(value)}"
        return f'new BigDecimal("{value}")'

    def _translate_condition(self, condition: str, ctx: TranslationContext) -> str:
        """Translate a COBOL condition to Java.

        Args:
            condition: COBOL condition expression.
            ctx: Translation context.

        Returns:
            Java condition expression.
        """
        # Replace variable names with Java equivalents
        result = condition

        # Common COBOL comparison operators
        operators = [
            (r"\bGREATER\s+THAN\b", ">"),
            (r"\bLESS\s+THAN\b", "<"),
            (r"\bEQUAL\s+TO\b", "=="),
            (r"\bNOT\s+EQUAL\s+TO\b", "!="),
            (r"\bNOT\s+EQUAL\b", "!="),
            (r"\bGREATER\s+OR\s+EQUAL\b", ">="),
            (r"\bLESS\s+OR\s+EQUAL\b", "<="),
            (r"\bNOT\s*>\b", "<="),
            (r"\bNOT\s*<\b", ">="),
            (r"\s*>\s*=\s*", " >= "),
            (r"\s*<\s*=\s*", " <= "),
        ]

        for pattern, replacement in operators:
            result = re.sub(pattern, replacement, result, flags=re.IGNORECASE)

        # Replace COBOL variable names with Java names
        for java_name in ctx.name_mapper.get_all_java_names():
            cobol_name = ctx.name_mapper.to_cobol(java_name)
            if cobol_name:
                result = re.sub(
                    rf"\b{re.escape(cobol_name)}\b",
                    f"this.{java_name}",
                    result,
                    flags=re.IGNORECASE
                )

        # For BigDecimal comparisons, convert simple operators to compareTo
        # Pattern: this.var > value or this.var > this.other
        result = re.sub(
            r"(this\.\w+)\s*>\s*([^\s]+)",
            r"\1.compareTo(\2) > 0",
            result
        )
        result = re.sub(
            r"(this\.\w+)\s*<\s*([^\s]+)",
            r"\1.compareTo(\2) < 0",
            result
        )
        result = re.sub(
            r"(this\.\w+)\s*>=\s*([^\s]+)",
            r"\1.compareTo(\2) >= 0",
            result
        )
        result = re.sub(
            r"(this\.\w+)\s*<=\s*([^\s]+)",
            r"\1.compareTo(\2) <= 0",
            result
        )
        result = re.sub(
            r"(this\.\w+)\s*==\s*([^\s]+)",
            r"\1.compareTo(\2) == 0",
            result
        )
        result = re.sub(
            r"(this\.\w+)\s*!=\s*([^\s]+)",
            r"\1.compareTo(\2) != 0",
            result
        )

        return result

    def _translate_batch_llm(
        self,
        statements: list[CobolStatement],
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> str:
        """Translate a batch of non-math statements.

        Processes each statement individually to handle special cases like
        IF-ELSE with COMPUTE, PERFORM VARYING, and MOVE statements.
        """
        if not statements:
            return ""

        java_lines = []
        remaining_statements = []

        for stmt in statements:
            stmt_upper = stmt.text.upper()

            # Check for IF statements that contain COMPUTE
            if stmt.type == StatementType.IF and "COMPUTE" in stmt_upper:
                if remaining_statements:
                    java_lines.append(self._translate_generic_llm(remaining_statements, ctx, result))
                    remaining_statements = []
                java_lines.append(self._translate_if_with_compute(stmt, ctx, result))

            # Check for PERFORM VARYING with math statements
            elif stmt.type == StatementType.PERFORM and "VARYING" in stmt_upper:
                if any(kw in stmt_upper for kw in ["COMPUTE", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE"]):
                    if remaining_statements:
                        java_lines.append(self._translate_generic_llm(remaining_statements, ctx, result))
                        remaining_statements = []
                    java_lines.append(self._translate_perform_varying(stmt, ctx, result))
                else:
                    remaining_statements.append(stmt)

            # Check for MOVE statements - translate directly
            elif stmt.type == StatementType.MOVE:
                if remaining_statements:
                    java_lines.append(self._translate_generic_llm(remaining_statements, ctx, result))
                    remaining_statements = []
                java_lines.append(self._translate_move(stmt, ctx, result))

            else:
                remaining_statements.append(stmt)

        # Handle any remaining statements
        if remaining_statements:
            java_lines.append(self._translate_generic_llm(remaining_statements, ctx, result))

        return "\n".join(java_lines)

    def _translate_move(
        self,
        stmt: CobolStatement,
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> str:
        """Translate a COBOL MOVE statement to Java.

        MOVE source TO target becomes: this.target = this.source;
        """
        text = stmt.text.strip().rstrip(".")
        java_code = ""
        passed = True

        # Parse MOVE pattern: MOVE source TO target
        match = re.match(r"MOVE\s+(\S+)\s+TO\s+(\S+)", text, re.IGNORECASE)
        if match:
            source = match.group(1).strip()
            target = match.group(2).strip()

            source_java = self._translate_value(source, ctx)
            target_java = ctx.name_mapper.to_java(target)

            java_code = f"this.{target_java} = {source_java};"
        else:
            # Fallback to comment
            result.statements_llm += 1
            java_code = "// TODO: Manual translation needed"
            passed = False

        # Track this statement
        block = TranslatedBlock(
            java_code=java_code,
            original_cobol=stmt.text,
            verification_method="llm_only",
            verification_level=VerificationLevel.LLM_UNVERIFIED,
            was_verified=False,
            verification_passed=passed,
            line_number=stmt.line_number,
        )
        result.blocks.append(block)

        return f"// {text}.\n{java_code}"

    def _translate_generic_llm(
        self,
        statements: list[CobolStatement],
        ctx: TranslationContext,
        result: TranslationResult,
    ) -> str:
        """Translate remaining non-special statements using LLM."""
        if not statements:
            return ""

        result.statements_llm += len(statements)

        cobol_code = "\n".join(s.text for s in statements)

        # Determine best prompt based on statement types
        has_control = any(
            s.type in (StatementType.IF, StatementType.ELSE, StatementType.END_IF,
                      StatementType.EVALUATE, StatementType.WHEN, StatementType.END_EVALUATE)
            for s in statements
        )

        if has_control:
            prompt = self.CONTROL_FLOW_PROMPT.format(
                variable_context=ctx.variable_mapping_prompt,
                cobol_code=cobol_code,
            )
        else:
            prompt = self.STRUCTURE_PROMPT.format(
                variable_context=ctx.variable_mapping_prompt,
                cobol_code=cobol_code,
            )

        response = self.llm.generate(prompt)

        # Clean up response
        java_code = self._clean_llm_response(response)

        # Apply context (ensure this. prefix)
        java_code = self._apply_context_to_java(java_code, ctx)

        # Add comment showing original
        comment = "// " + cobol_code.replace("\n", "\n// ")
        final_code = f"{comment}\n{java_code}"

        # Add blocks for each statement (LLM_UNVERIFIED - no Z3 proof needed)
        for stmt in statements:
            block = TranslatedBlock(
                java_code=java_code,
                original_cobol=stmt.text,
                verification_method="llm_only",
                verification_level=VerificationLevel.LLM_UNVERIFIED,
                was_verified=False,
                verification_passed=True,  # LLM translation accepted
                line_number=stmt.line_number,
            )
            result.blocks.append(block)

        return final_code

    def _clean_llm_response(self, response: str) -> str:
        """Clean up LLM response, removing markdown etc."""
        # Remove markdown code blocks
        response = re.sub(r"```java\s*", "", response)
        response = re.sub(r"```\s*", "", response)
        return response.strip()

    def _derive_class_name(self, output_path: Path) -> str:
        """Derive Java class name from output file path."""
        stem = output_path.stem
        # Capitalize first letter, keep rest as-is
        if stem:
            return stem[0].upper() + stem[1:]
        return "TranslatedProgram"

    def _normalize_to_compute(self, stmt: CobolStatement) -> str:
        """Convert ADD/SUBTRACT/MULTIPLY/DIVIDE to COMPUTE format.

        The agent's COBOL parser only supports COMPUTE format, so we convert
        other arithmetic statements.

        Examples:
            ADD A TO B ROUNDED.        -> COMPUTE B ROUNDED = B + A.
            SUBTRACT A FROM B.         -> COMPUTE B = B - A.
            MULTIPLY A BY B ROUNDED.   -> COMPUTE B ROUNDED = A * B.
            DIVIDE A INTO B.           -> COMPUTE B = B / A.
            DIVIDE A BY B GIVING C.    -> COMPUTE C = A / B.
        """
        text = stmt.text.strip()
        if text.endswith("."):
            text = text[:-1].strip()

        text_upper = text.upper()

        # Check if already COMPUTE
        if text_upper.startswith("COMPUTE"):
            return stmt.text

        # Check for ROUNDED keyword
        has_rounded = "ROUNDED" in text_upper

        # Remove ROUNDED for easier parsing, add back later
        text_clean = re.sub(r"\s+ROUNDED\b", "", text, flags=re.IGNORECASE).strip()

        # Parse ADD: ADD A TO B or ADD A B GIVING C
        # IMPORTANT: Check GIVING patterns FIRST (more specific)
        if text_upper.startswith("ADD"):
            # Pattern 1: ADD A TO B GIVING C (C = B + A) - most specific
            match_to_giving = re.match(
                r"ADD\s+(\S+)\s+TO\s+(\S+)\s+GIVING\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match_to_giving:
                a, b, target = match_to_giving.group(1), match_to_giving.group(2), match_to_giving.group(3)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {b} + {a}."

            # Pattern 2: ADD A B GIVING C (C = A + B)
            match_giving = re.match(
                r"ADD\s+(\S+)\s+(\S+)\s+GIVING\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match_giving:
                a, b, target = match_giving.group(1), match_giving.group(2), match_giving.group(3)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {a} + {b}."

            # Pattern 3: ADD A TO B (B = B + A) - simplest, last
            match = re.match(
                r"ADD\s+(\S+)\s+TO\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match:
                source, target = match.group(1), match.group(2)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {target} + {source}."

        # Parse SUBTRACT: SUBTRACT A FROM B or SUBTRACT A FROM B GIVING C
        # IMPORTANT: Check GIVING pattern FIRST (more specific)
        if text_upper.startswith("SUBTRACT"):
            # Pattern 1: SUBTRACT A FROM B GIVING C (C = B - A) - more specific
            match_giving = re.match(
                r"SUBTRACT\s+(\S+)\s+FROM\s+(\S+)\s+GIVING\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match_giving:
                a, b, target = match_giving.group(1), match_giving.group(2), match_giving.group(3)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {b} - {a}."

            # Pattern 2: SUBTRACT A FROM B (B = B - A) - simpler, last
            match = re.match(
                r"SUBTRACT\s+(\S+)\s+FROM\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match:
                source, target = match.group(1), match.group(2)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {target} - {source}."

        # Parse MULTIPLY: MULTIPLY A BY B (or GIVING C)
        if text_upper.startswith("MULTIPLY"):
            match = re.match(
                r"MULTIPLY\s+(\S+)\s+BY\s+(\S+)(?:\s+GIVING\s+(\S+))?",
                text_clean,
                re.IGNORECASE
            )
            if match:
                a, b = match.group(1), match.group(2)
                target = match.group(3) if match.group(3) else b
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {a} * {b}."

        # Parse DIVIDE: DIVIDE A INTO B (or BY ... GIVING)
        if text_upper.startswith("DIVIDE"):
            # DIVIDE A INTO B (B = B / A)
            match_into = re.match(
                r"DIVIDE\s+(\S+)\s+INTO\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match_into:
                divisor, target = match_into.group(1), match_into.group(2)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {target} / {divisor}."

            # DIVIDE A BY B GIVING C
            match_by = re.match(
                r"DIVIDE\s+(\S+)\s+BY\s+(\S+)\s+GIVING\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match_by:
                dividend, divisor, target = match_by.group(1), match_by.group(2), match_by.group(3)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {dividend} / {divisor}."

        # Generic fallback: try to extract operands and build a COMPUTE
        # This handles patterns like ADD A B C GIVING D, ADD A B C TO D, etc.
        return self._generic_math_to_compute(stmt, has_rounded)

    def _generic_math_to_compute(self, stmt: CobolStatement, has_rounded: bool) -> str:
        """Generic fallback to convert any math statement to COMPUTE format.

        Extracts operands and tries to build a sensible COMPUTE statement.
        This handles patterns not covered by specific regex patterns.
        """
        text = stmt.text.strip().rstrip(".")
        text_upper = text.upper()
        rounded = " ROUNDED" if has_rounded else ""

        # Remove ROUNDED for parsing
        text_clean = re.sub(r"\s+ROUNDED\b", "", text, flags=re.IGNORECASE).strip()

        # Extract all potential operands (words that look like variables or numbers)
        operands = re.findall(r"\b([A-Z][A-Z0-9\-]*|\d+(?:\.\d+)?)\b", text_clean, re.IGNORECASE)

        # Filter out keywords
        keywords = {
            "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE",
            "TO", "FROM", "BY", "INTO", "GIVING", "ROUNDED",
        }
        operands = [op for op in operands if op.upper() not in keywords]

        if not operands:
            return stmt.text  # Can't parse, return original

        # Determine operation
        if text_upper.startswith("ADD"):
            op = "+"
        elif text_upper.startswith("SUBTRACT"):
            op = "-"
        elif text_upper.startswith("MULTIPLY"):
            op = "*"
        elif text_upper.startswith("DIVIDE"):
            op = "/"
        else:
            return stmt.text  # Unknown operation

        # Check for GIVING - target is after GIVING
        giving_match = re.search(r"\bGIVING\s+(\S+)", text_clean, re.IGNORECASE)
        if giving_match:
            target = giving_match.group(1)
            # Remove target from operands
            operands = [op for op in operands if op.upper() != target.upper()]
        else:
            # Target is usually the last operand for ADD...TO, SUBTRACT...FROM
            target = operands[-1] if operands else None
            if target and len(operands) > 1:
                operands = operands[:-1]

        if not target or not operands:
            return stmt.text  # Can't determine target or operands

        # Build expression
        expr = f" {op} ".join(operands)

        return f"COMPUTE {target}{rounded} = {expr}."
