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
    >>> translator = FileTranslator(llm=OllamaLLM())
    >>> result = translator.translate_file("legacy.cbl", "Modern.java")
    >>> print(f"Translated {result.statements_total} statements")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum, auto
from pathlib import Path
from typing import Protocol

from verify_cbl.agent import MigrationAgent, MockLLM
from verify_cbl.engine import FuzzingEngine
from verify_cbl.parsers import CobolComputeParser, JavaMathParser, JavaSymbolTable, SymbolTable
from verify_cbl.reporting import AuditRecord, StatementAudit
from verify_cbl.scanners import DataDivisionScanner, ScanResult, CobolVariable


class StatementType(Enum):
    """Classification of COBOL statement types."""

    # Mathematical - requires Z3 verification
    COMPUTE = auto()
    ADD = auto()
    SUBTRACT = auto()
    MULTIPLY = auto()
    DIVIDE = auto()

    # Control flow - LLM translation
    IF = auto()
    ELSE = auto()
    END_IF = auto()
    EVALUATE = auto()
    WHEN = auto()
    END_EVALUATE = auto()
    PERFORM = auto()
    GO_TO = auto()

    # I/O operations - LLM translation
    READ = auto()
    WRITE = auto()
    DISPLAY = auto()
    ACCEPT = auto()
    OPEN = auto()
    CLOSE = auto()

    # Data manipulation - LLM translation
    MOVE = auto()
    INITIALIZE = auto()
    STRING = auto()
    UNSTRING = auto()
    INSPECT = auto()

    # Procedure markers
    SECTION = auto()
    PARAGRAPH = auto()
    STOP_RUN = auto()

    # Unknown/other
    UNKNOWN = auto()


@dataclass
class CobolStatement:
    """A parsed COBOL statement with classification."""

    type: StatementType
    text: str
    line_number: int
    variables_used: list[str] = field(default_factory=list)
    target_variable: str | None = None
    is_mathematical: bool = False

    @property
    def is_verified_math(self) -> bool:
        """Returns True if this statement needs Z3 verification."""
        return self.type in (
            StatementType.COMPUTE,
            StatementType.ADD,
            StatementType.SUBTRACT,
            StatementType.MULTIPLY,
            StatementType.DIVIDE,
        )


@dataclass
class CobolParagraph:
    """A logical paragraph/section of COBOL code."""

    name: str
    statements: list[CobolStatement] = field(default_factory=list)
    line_start: int = 0
    line_end: int = 0

    @property
    def has_math(self) -> bool:
        """Returns True if this paragraph contains mathematical statements."""
        return any(s.is_verified_math for s in self.statements)


class VerificationLevel(str, Enum):
    """Verification confidence level for translated statements.

    Provides clear indication of how much trust to place in each statement.
    """

    # Highest confidence - Z3 mathematical proof
    PROVEN = "proven"

    # High confidence - Z3 proof with hybrid fallback
    PROVEN_HYBRID = "proven_hybrid"

    # Medium confidence - Passed fuzzing (10k+ iterations)
    STATISTICAL = "statistical"

    # Low confidence - LLM translation, not verified
    LLM_UNVERIFIED = "llm_unverified"

    # No verification possible - continue with warning
    UNVERIFIED = "unverified"

    # Verification attempted but failed - requires manual review
    FAILED = "failed"

    @property
    def emoji(self) -> str:
        """Get emoji indicator for this level."""
        return {
            VerificationLevel.PROVEN: "✅",
            VerificationLevel.PROVEN_HYBRID: "✅",
            VerificationLevel.STATISTICAL: "📊",
            VerificationLevel.LLM_UNVERIFIED: "🤖",
            VerificationLevel.UNVERIFIED: "⚠️",
            VerificationLevel.FAILED: "❌",
        }.get(self, "❓")

    @property
    def description(self) -> str:
        """Human-readable description of this level."""
        return {
            VerificationLevel.PROVEN: "Z3 formal proof - mathematical certainty",
            VerificationLevel.PROVEN_HYBRID: "Z3 proof with hybrid verification",
            VerificationLevel.STATISTICAL: "Fuzzing (10k+ tests) - statistical confidence",
            VerificationLevel.LLM_UNVERIFIED: "LLM translation - not formally verified",
            VerificationLevel.UNVERIFIED: "Could not verify - proceed with caution",
            VerificationLevel.FAILED: "Verification failed - manual review required",
        }.get(self, "Unknown verification status")


@dataclass
class TranslatedBlock:
    """A translated Java code block with verification status."""

    java_code: str
    original_cobol: str
    verification_method: str  # "formal", "llm", "hybrid", etc.
    verification_level: VerificationLevel = VerificationLevel.UNVERIFIED
    was_verified: bool = False
    verification_passed: bool = False
    line_number: int = 0
    overflow_risk: bool = False
    error_message: str = ""  # Explanation of why verification failed

    @property
    def is_trusted(self) -> bool:
        """Returns True if this block has sufficient verification."""
        return self.verification_level in (
            VerificationLevel.PROVEN,
            VerificationLevel.PROVEN_HYBRID,
            VerificationLevel.STATISTICAL,
        )


@dataclass
class TranslationResult:
    """Result of translating a COBOL file."""

    success: bool
    java_code: str
    class_name: str
    source_file: str
    output_file: str
    blocks: list[TranslatedBlock] = field(default_factory=list)
    statements_total: int = 0
    statements_verified: int = 0
    statements_llm: int = 0
    verification_failures: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    audit_record: AuditRecord | None = None


class LLMProvider(Protocol):
    """Protocol for LLM providers."""

    def generate(self, prompt: str, context: dict | None = None) -> str: ...
    def reset(self) -> None: ...


# =============================================================================
# NAME MAPPER - Deterministic COBOL to Java name mapping
# =============================================================================

class NameMapper:
    """Deterministic COBOL to Java name mapping.

    Creates a fixed mapping from COBOL variable names to Java field names.
    This ensures consistent naming across all LLM calls.

    Example:
        >>> mapper = NameMapper()
        >>> mapper.add_variable("WS-GROSS-PAY")
        >>> print(mapper.to_java("WS-GROSS-PAY"))
        'grossPay'
        >>> print(mapper.to_java_field("WS-GROSS-PAY"))
        'this.grossPay'
    """

    def __init__(self) -> None:
        self._cobol_to_java: dict[str, str] = {}
        self._java_to_cobol: dict[str, str] = {}

    def add_variable(self, cobol_name: str) -> str:
        """Add a COBOL variable and return its Java name."""
        cobol_upper = cobol_name.upper()
        if cobol_upper in self._cobol_to_java:
            return self._cobol_to_java[cobol_upper]

        java_name = self._convert_to_java_name(cobol_upper)
        self._cobol_to_java[cobol_upper] = java_name
        self._java_to_cobol[java_name] = cobol_upper
        return java_name

    def add_variables(self, variables: list[CobolVariable]) -> None:
        """Add multiple COBOL variables."""
        for var in variables:
            self.add_variable(var.name)

    def to_java(self, cobol_name: str) -> str:
        """Get Java variable name for a COBOL name."""
        return self._cobol_to_java.get(cobol_name.upper(), self._convert_to_java_name(cobol_name))

    def to_java_field(self, cobol_name: str) -> str:
        """Get Java field reference (this.varName) for a COBOL name."""
        return f"this.{self.to_java(cobol_name)}"

    def to_cobol(self, java_name: str) -> str | None:
        """Get COBOL variable name for a Java name."""
        return self._java_to_cobol.get(java_name)

    def get_mapping_context(self) -> str:
        """Generate the variable mapping context for LLM prompts.

        Returns a formatted string listing all COBOL->Java mappings.
        """
        if not self._cobol_to_java:
            return "No variables defined."

        lines = []
        for cobol, java in sorted(self._cobol_to_java.items()):
            lines.append(f"- {cobol} -> this.{java}")
        return "\n".join(lines)

    def get_all_java_names(self) -> list[str]:
        """Get all Java variable names."""
        return list(self._cobol_to_java.values())

    def _convert_to_java_name(self, cobol_name: str) -> str:
        """Convert COBOL name to Java camelCase.

        Rules:
        - Remove common prefixes (WS-, WK-, W-)
        - Convert to camelCase
        - Handle hyphens by capitalizing next letter

        Examples:
            WS-GROSS-PAY -> grossPay
            WS-TAX-RATE -> taxRate
            AMOUNT -> amount
        """
        name = cobol_name.upper()

        # Remove common COBOL prefixes
        for prefix in ["WS-", "WK-", "W-"]:
            if name.startswith(prefix):
                name = name[len(prefix):]
                break

        # Split on hyphens and convert to camelCase
        parts = name.lower().split("-")
        if not parts:
            return cobol_name.lower()

        # First part lowercase, rest title case
        result = parts[0]
        for part in parts[1:]:
            result += part.title()

        return result


# =============================================================================
# TRANSLATION CONTEXT - Holds all context for translation
# =============================================================================

@dataclass
class TranslationContext:
    """Context for translation, passed to all components.

    This ensures consistent naming and structure across the entire translation.
    """

    class_name: str
    source_file: str
    name_mapper: NameMapper
    scan_result: ScanResult
    paragraphs: list[CobolParagraph] = field(default_factory=list)

    @property
    def variable_mapping_prompt(self) -> str:
        """Generate the variable mapping context for LLM prompts."""
        return f"""**VARIABLE MAPPING CONTEXT (MUST USE EXACTLY):**
You MUST use these exact Java variable names. Do NOT declare local variables for these.
Use the class fields directly with 'this.' prefix:

{self.name_mapper.get_mapping_context()}

IMPORTANT:
- Do NOT use 'BigDecimal varName = ...' for these variables
- Use 'this.varName = ...' for assignments
- Use 'this.varName' when reading values"""

    @property
    def variable_list_str(self) -> str:
        """Get comma-separated list of Java variable names."""
        return ", ".join(f"this.{name}" for name in self.name_mapper.get_all_java_names())


# =============================================================================
# STATEMENT CLASSIFIER
# =============================================================================

class StatementClassifier:
    """Classifies COBOL statements by type."""

    # Keywords that identify mathematical statements
    MATH_KEYWORDS = {
        "COMPUTE": StatementType.COMPUTE,
        "ADD": StatementType.ADD,
        "SUBTRACT": StatementType.SUBTRACT,
        "MULTIPLY": StatementType.MULTIPLY,
        "DIVIDE": StatementType.DIVIDE,
    }

    # Keywords for control flow
    CONTROL_KEYWORDS = {
        "IF": StatementType.IF,
        "ELSE": StatementType.ELSE,
        "END-IF": StatementType.END_IF,
        "EVALUATE": StatementType.EVALUATE,
        "WHEN": StatementType.WHEN,
        "END-EVALUATE": StatementType.END_EVALUATE,
        "PERFORM": StatementType.PERFORM,
        "GO": StatementType.GO_TO,
    }

    # Keywords for I/O
    IO_KEYWORDS = {
        "READ": StatementType.READ,
        "WRITE": StatementType.WRITE,
        "DISPLAY": StatementType.DISPLAY,
        "ACCEPT": StatementType.ACCEPT,
        "OPEN": StatementType.OPEN,
        "CLOSE": StatementType.CLOSE,
    }

    # Keywords for data manipulation
    DATA_KEYWORDS = {
        "MOVE": StatementType.MOVE,
        "INITIALIZE": StatementType.INITIALIZE,
        "STRING": StatementType.STRING,
        "UNSTRING": StatementType.UNSTRING,
        "INSPECT": StatementType.INSPECT,
    }

    # Patterns for extracting variables
    VARIABLE_PATTERN = re.compile(r"\b([A-Z][A-Z0-9\-]*)\b", re.IGNORECASE)
    TARGET_PATTERN = re.compile(
        r"(?:COMPUTE|ADD|SUBTRACT|MULTIPLY|DIVIDE)\s+([A-Z][A-Z0-9\-]*)",
        re.IGNORECASE,
    )

    def classify(self, statement: str, line_number: int = 0) -> CobolStatement:
        """Classify a COBOL statement and extract metadata."""
        statement_upper = statement.upper().strip()

        # Remove leading/trailing periods
        if statement_upper.endswith("."):
            statement_upper = statement_upper[:-1].strip()

        # Get first word
        words = statement_upper.split()
        if not words:
            return CobolStatement(
                type=StatementType.UNKNOWN,
                text=statement,
                line_number=line_number,
            )

        first_word = words[0]

        # Check for section/paragraph markers
        if statement_upper.endswith("SECTION"):
            return CobolStatement(
                type=StatementType.SECTION,
                text=statement,
                line_number=line_number,
            )

        if "STOP RUN" in statement_upper:
            return CobolStatement(
                type=StatementType.STOP_RUN,
                text=statement,
                line_number=line_number,
            )

        # Check math keywords
        if first_word in self.MATH_KEYWORDS:
            stmt = CobolStatement(
                type=self.MATH_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                is_mathematical=True,
            )
            stmt.variables_used = self._extract_variables(statement)
            stmt.target_variable = self._extract_target(statement)
            return stmt

        # Check control keywords
        if first_word in self.CONTROL_KEYWORDS:
            return CobolStatement(
                type=self.CONTROL_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                variables_used=self._extract_variables(statement),
            )

        # Check I/O keywords
        if first_word in self.IO_KEYWORDS:
            return CobolStatement(
                type=self.IO_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                variables_used=self._extract_variables(statement),
            )

        # Check data keywords
        if first_word in self.DATA_KEYWORDS:
            return CobolStatement(
                type=self.DATA_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                variables_used=self._extract_variables(statement),
            )

        # Check if it looks like a paragraph name (word followed by period or nothing)
        if len(words) == 1 or (len(words) == 2 and words[1] == "."):
            return CobolStatement(
                type=StatementType.PARAGRAPH,
                text=statement,
                line_number=line_number,
            )

        return CobolStatement(
            type=StatementType.UNKNOWN,
            text=statement,
            line_number=line_number,
            variables_used=self._extract_variables(statement),
        )

    def _extract_variables(self, statement: str) -> list[str]:
        """Extract variable names from a statement."""
        # Exclude COBOL keywords
        keywords = {
            "COMPUTE", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE",
            "TO", "FROM", "BY", "GIVING", "ROUNDED",
            "IF", "ELSE", "END-IF", "THEN",
            "PERFORM", "UNTIL", "VARYING", "TIMES",
            "MOVE", "DISPLAY", "ACCEPT", "READ", "WRITE", "INTO",
            "EVALUATE", "WHEN", "OTHER", "END-EVALUATE",
            "TRUE", "FALSE", "NOT", "AND", "OR", "SECTION",
        }

        matches = self.VARIABLE_PATTERN.findall(statement)
        return [m.upper() for m in matches if m.upper() not in keywords]

    def _extract_target(self, statement: str) -> str | None:
        """Extract target variable from a math statement."""
        match = self.TARGET_PATTERN.search(statement)
        return match.group(1).upper() if match else None


# =============================================================================
# PROCEDURE DIVISION PARSER
# =============================================================================

class ProcedureDivisionParser:
    """Parses the PROCEDURE DIVISION into paragraphs and statements."""

    PROCEDURE_DIV_PATTERN = re.compile(
        r"PROCEDURE\s+DIVISION", re.IGNORECASE
    )

    PARAGRAPH_PATTERN = re.compile(
        r"^\s*([A-Z][A-Z0-9\-]*)\s*(?:SECTION)?\.?\s*$", re.IGNORECASE
    )

    def __init__(self) -> None:
        self.classifier = StatementClassifier()

    def parse_file(self, content: str) -> list[CobolParagraph]:
        """Parse PROCEDURE DIVISION into paragraphs."""
        # Find PROCEDURE DIVISION
        match = self.PROCEDURE_DIV_PATTERN.search(content)
        if not match:
            return []

        proc_content = content[match.end():]
        return self._parse_paragraphs(proc_content)

    def _parse_paragraphs(self, content: str) -> list[CobolParagraph]:
        """Parse content into paragraphs."""
        paragraphs: list[CobolParagraph] = []
        lines = content.split("\n")

        current_paragraph: CobolParagraph | None = None
        current_statement_lines: list[str] = []
        statement_start_line = 0

        for i, line in enumerate(lines):
            line_number = i + 1

            # Handle COBOL fixed format
            if len(line) > 6:
                # Skip comment lines (column 7 is *)
                if line[6] == "*":
                    continue
                # Extract code area (columns 7-80 in COBOL terms, indices 6-79)
                # Note: Don't truncate at column 72 - many files have statement
                # terminators (periods) at column 73. The identification area
                # (columns 73-80) typically contains only sequence numbers which
                # will be stripped anyway.
                code_part = line[6:80] if len(line) > 80 else line[6:]
            else:
                code_part = line

            stripped = code_part.strip()
            if not stripped:
                continue

            # Check for paragraph/section header
            para_match = self.PARAGRAPH_PATTERN.match(stripped)
            # Exclude COBOL keywords that might look like paragraph names
            # Check for keyword followed by space (not just prefix, to allow DISPLAY-RESULTS, etc.)
            # Also check for standalone keywords like ELSE and END-IF that end with period
            statement_keywords = [
                "IF ", "PERFORM ", "MOVE ", "COMPUTE ",
                "ADD ", "SUBTRACT ", "MULTIPLY ", "DIVIDE ", "DISPLAY ",
                "ACCEPT ", "READ ", "WRITE ", "EVALUATE ", "WHEN ", "GO ", "STOP "
            ]
            # Keywords that can appear alone (with just a period)
            standalone_keywords = ["ELSE", "END-IF", "END-EVALUATE", "END-PERFORM"]
            stripped_upper = stripped.upper().rstrip(".")
            is_keyword_statement = (
                any(stripped.upper().startswith(kw) for kw in statement_keywords) or
                any(stripped.upper().startswith("END-") for _ in [1]) or  # All END-* are control flow
                stripped_upper in standalone_keywords
            )
            if para_match and not is_keyword_statement:
                # Save any pending statement
                if current_statement_lines and current_paragraph:
                    stmt_text = " ".join(current_statement_lines)
                    stmt = self.classifier.classify(stmt_text, statement_start_line)
                    current_paragraph.statements.append(stmt)
                    current_statement_lines = []

                # Start new paragraph
                if current_paragraph:
                    current_paragraph.line_end = line_number - 1
                    paragraphs.append(current_paragraph)

                current_paragraph = CobolParagraph(
                    name=para_match.group(1).upper(),
                    line_start=line_number,
                )
                continue

            # Initialize default paragraph if none exists
            if current_paragraph is None:
                current_paragraph = CobolParagraph(
                    name="MAIN",
                    line_start=line_number,
                )

            # Accumulate statement lines
            if not current_statement_lines:
                statement_start_line = line_number

            current_statement_lines.append(stripped)

            # Check if statement is complete (ends with period)
            if stripped.endswith("."):
                stmt_text = " ".join(current_statement_lines)
                # Skip trivial statements (just "." or empty)
                if stmt_text.strip() not in (".", ""):
                    stmt = self.classifier.classify(stmt_text, statement_start_line)
                    current_paragraph.statements.append(stmt)
                current_statement_lines = []

        # Handle last paragraph
        if current_statement_lines and current_paragraph:
            stmt_text = " ".join(current_statement_lines)
            stmt = self.classifier.classify(stmt_text, statement_start_line)
            current_paragraph.statements.append(stmt)

        if current_paragraph:
            current_paragraph.line_end = len(lines)
            paragraphs.append(current_paragraph)

        return paragraphs


# =============================================================================
# JAVA CODE GENERATOR (with Context Injection)
# =============================================================================

class JavaCodeGenerator:
    """Generates Java class structure from translated blocks.

    Uses TranslationContext for consistent naming.
    """

    JAVA_CLASS_TEMPLATE = '''import java.math.BigDecimal;
import java.math.RoundingMode;

/**
 * Auto-generated from COBOL source: {source_file}
 * Generated by verify-cbl with formal verification.
 *
 * Mathematical calculations are formally verified using Z3 SMT solver.
 * Verified: {verified_count} statements
 * LLM-translated: {llm_count} statements
 */
public class {class_name} {{

    // =========================================================================
    // WORKING STORAGE - All variables from COBOL DATA DIVISION
    // =========================================================================
{variables}

    // =========================================================================
    // MAIN ENTRY POINT
    // =========================================================================
    public static void main(String[] args) {{
        {class_name} program = new {class_name}();
        program.run();
    }}

    /**
     * Main execution method - calls paragraph methods in order.
     */
    public void run() {{
{run_body}
    }}

{paragraph_methods}
}}
'''

    VARIABLE_TEMPLATE = "    private BigDecimal {name} = BigDecimal.ZERO;"
    VARIABLE_WITH_VALUE_TEMPLATE = "    private BigDecimal {name} = new BigDecimal(\"{value}\");"

    def __init__(self) -> None:
        pass

    # Main paragraph names that get inlined in run() - don't generate separate methods
    MAIN_PARAGRAPH_NAMES = {"MAIN", "MAIN-PARA", "MAIN-PARAGRAPH"}

    def generate(
        self,
        ctx: TranslationContext,
        paragraphs: list[tuple[str, str]],  # (name, java_code)
        verified_count: int,
        llm_count: int,
    ) -> str:
        """Generate complete Java class using context."""
        # Generate variable declarations
        var_decls = self._generate_variable_declarations(ctx)

        # Generate run() body - call paragraph methods
        run_body = self._generate_run_body(ctx, paragraphs)

        # Generate paragraph methods (excluding main paragraphs and deduplicating)
        seen_method_names: set[str] = set()
        para_methods_list = []
        for name, code in paragraphs:
            # Skip main paragraphs - their code is inlined in run()
            if name in self.MAIN_PARAGRAPH_NAMES:
                continue
            # Skip duplicates (same method name)
            method_name = self._to_method_name(name)
            if method_name in seen_method_names:
                continue
            seen_method_names.add(method_name)
            para_methods_list.append(self._generate_method(name, code))

        para_methods = "\n\n".join(para_methods_list)

        return self.JAVA_CLASS_TEMPLATE.format(
            source_file=ctx.source_file,
            class_name=ctx.class_name,
            variables=var_decls,
            run_body=run_body,
            paragraph_methods=para_methods,
            verified_count=verified_count,
            llm_count=llm_count,
        )

    def _generate_variable_declarations(self, ctx: TranslationContext) -> str:
        """Generate variable declarations from context."""
        lines = []
        for var in ctx.scan_result.variables:
            java_name = ctx.name_mapper.to_java(var.name)
            if var.value and var.value not in ("0", "ZERO", "ZEROS", "ZEROES"):
                # Has initial value
                lines.append(
                    self.VARIABLE_WITH_VALUE_TEMPLATE.format(
                        name=java_name,
                        value=var.value
                    )
                )
            else:
                lines.append(self.VARIABLE_TEMPLATE.format(name=java_name))

        return "\n".join(lines)

    def _generate_run_body(
        self,
        ctx: TranslationContext,
        paragraphs: list[tuple[str, str]]
    ) -> str:
        """Generate the run() method body."""
        lines = []

        # Find the main paragraph and inline its logic
        # Skip paragraphs with trivial content (just comments/empty)
        main_code = None
        for name, code in paragraphs:
            if name in self.MAIN_PARAGRAPH_NAMES:
                # Check if this paragraph has substantial code (not just comments)
                substantial_lines = [
                    line for line in code.split("\n")
                    if line.strip() and not line.strip().startswith("//")
                ]
                if substantial_lines:
                    main_code = code
                    break

        if main_code:
            # Indent and add main code
            for line in main_code.split("\n"):
                if line.strip():
                    lines.append(f"        {line}")

        # Add calls to other paragraphs (if not called via PERFORM)
        # The main paragraph usually calls others via PERFORM
        # So we don't auto-call them here

        return "\n".join(lines) if lines else "        // No main logic"

    def _generate_method(self, name: str, code: str) -> str:
        """Generate a Java method from a paragraph."""
        method_name = self._to_method_name(name)
        # Indent code
        indented_lines = []
        for line in code.split("\n"):
            if line.strip():
                indented_lines.append(f"        {line}")
        indented = "\n".join(indented_lines)

        return f"""    // =========================================================================
    // {name}
    // =========================================================================
    /**
     * Translated from COBOL paragraph: {name}
     */
    private void {method_name}() {{
{indented}
    }}"""

    def _to_method_name(self, para_name: str) -> str:
        """Convert paragraph name to Java method name."""
        name = para_name.upper()

        # Remove common suffixes
        for suffix in ["-SECTION", "-PARA", "-PARAGRAPH"]:
            if name.endswith(suffix):
                name = name[:-len(suffix)]
                break

        # Convert to camelCase
        parts = name.lower().split("-")
        result = parts[0]
        for part in parts[1:]:
            result += part.title()

        return result


# =============================================================================
# FILE TRANSLATOR (Main Orchestrator)
# =============================================================================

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
    ) -> TranslationResult:
        """Translate a COBOL file to Java.

        Args:
            input_path: Path to COBOL source file.
            output_path: Path for output Java file.
            audit_path: Optional path for audit JSON file (for compliance).
            class_name: Optional class name override. If not provided, derived from output_path.

        Returns:
            TranslationResult with translated code and statistics.
        """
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
        if self.verbose:
            print(f"[1/5] Scanning DATA DIVISION...")

        scan_result = self.scanner.scan_content(content, str(input_path))
        if scan_result.errors:
            result.errors.extend(scan_result.errors)

        if self.verbose:
            print(f"      Found {len(scan_result.variables)} variables")

        # Step 2: Create Name Mapper (deterministic mapping)
        if self.verbose:
            print(f"[2/5] Creating variable name mapping...")

        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        if self.verbose:
            print(f"      Mapped {len(name_mapper.get_all_java_names())} variables")

        # Step 3: Parse PROCEDURE DIVISION
        if self.verbose:
            print(f"[3/5] Parsing PROCEDURE DIVISION...")

        paragraphs = self.parser.parse_file(content)
        if self.verbose:
            total_stmts = sum(len(p.statements) for p in paragraphs)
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
        if self.verbose:
            print(f"[4/5] Translating paragraphs...")

        translated_paragraphs: list[tuple[str, str]] = []
        for para in paragraphs:
            java_code = self._translate_paragraph(para, ctx, result)
            translated_paragraphs.append((para.name, java_code))

        # Count total statements from translated blocks (not from source statements)
        # This properly counts nested COMPUTEs inside IF-ELSE and PERFORM VARYING
        result.statements_total = len(result.blocks)

        # Step 5: Generate Java class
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
        if self.verbose:
            print(f"\n{'='*60}")
            print(f"Translation complete!")
            print(f"  Statements total:    {result.statements_total}")
            print(f"  Verified (Z3):       {result.statements_verified}")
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
    ) -> str:
        """Translate a single paragraph to Java."""
        java_lines: list[str] = []

        # Group consecutive non-math statements for batch LLM translation
        current_batch: list[CobolStatement] = []

        for stmt in paragraph.statements:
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
                if agent_result.final_method and agent_result.final_method.value == "formal":
                    level = VerificationLevel.PROVEN
                else:
                    level = VerificationLevel.PROVEN_HYBRID

                block = TranslatedBlock(
                    java_code=java_code,
                    original_cobol=stmt.text,
                    verification_method="formal" if agent_result.final_method else "hybrid",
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

                fallback = self._translate_math_llm(stmt, ctx)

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
            cobol_result = cobol_parser.parse(stmt.text)
            cobol_expr = cobol_result.expression

            # Build shared inputs
            shared_inputs = [
                cobol_symbols.get_info(name).to_variable()
                for name in cobol_symbols.all_variables()
            ]

            # Parse Java expression
            # Strip the "this." prefix for parsing
            clean_java = java_code.replace("this.", "")
            # Extract just the assignment expression (e.g., "result = a.multiply(b);")
            java_symbols = JavaSymbolTable()
            for var in ctx.scan_result.variables:
                java_name = ctx.name_mapper.to_java(var.name)
                java_symbols.define(java_name)

            java_parser = JavaMathParser(java_symbols, auto_declare=True)
            java_expr = java_parser.parse(clean_java)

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

        Extracts the COMPUTE statements and Z3 verifies them individually,
        then wraps them in proper Java if-else structure.

        Args:
            stmt: The IF statement containing the full IF-ELSE-END-IF block.
            ctx: Translation context.
            result: Translation result for tracking.

        Returns:
            Java if-else code with verified COMPUTE statements.
        """
        text = stmt.text
        text_upper = text.upper()

        # Pattern to extract: IF condition COMPUTE ... [ELSE COMPUTE ...] END-IF
        # First, extract the condition
        if_match = re.match(
            r"IF\s+(.+?)\s+COMPUTE\s+",
            text,
            re.IGNORECASE | re.DOTALL
        )
        if not if_match:
            # Can't parse, fall back to LLM
            return self._translate_batch_llm([stmt], ctx, result)

        condition = if_match.group(1).strip()

        # Find if there's an ELSE clause
        else_pos = text_upper.find(" ELSE ")
        end_if_pos = text_upper.find("END-IF")

        if else_pos > 0:
            # Has ELSE clause - split into then_part and else_part
            then_part = text[if_match.end()-8:else_pos]  # -8 for "COMPUTE "
            else_part = text[else_pos+6:end_if_pos] if end_if_pos > 0 else text[else_pos+6:]

            # Extract COMPUTE from then_part
            then_compute_match = re.search(
                r"COMPUTE\s+(.+)",
                then_part,
                re.IGNORECASE | re.DOTALL
            )

            # Extract COMPUTE from else_part
            else_compute_match = re.search(
                r"COMPUTE\s+(.+)",
                else_part,
                re.IGNORECASE | re.DOTALL
            )

            if then_compute_match and else_compute_match:
                then_compute = "COMPUTE " + then_compute_match.group(1).strip().rstrip(".")
                else_compute = "COMPUTE " + else_compute_match.group(1).strip().rstrip(".")

                # Add periods if missing
                if not then_compute.endswith("."):
                    then_compute += "."
                if not else_compute.endswith("."):
                    else_compute += "."

                # Create statement objects for the COMPUTEs
                then_stmt = CobolStatement(
                    type=StatementType.COMPUTE,
                    text=then_compute,
                    line_number=stmt.line_number,
                    is_mathematical=True,
                    variables_used=self.classifier._extract_variables(then_compute),
                    target_variable=self.classifier._extract_target(then_compute),
                )

                else_stmt = CobolStatement(
                    type=StatementType.COMPUTE,
                    text=else_compute,
                    line_number=stmt.line_number,
                    is_mathematical=True,
                    variables_used=self.classifier._extract_variables(else_compute),
                    target_variable=self.classifier._extract_target(else_compute),
                )

                # Translate both COMPUTEs with Z3 verification
                then_java = self._translate_math_statement(then_stmt, ctx, result)
                else_java = self._translate_math_statement(else_stmt, ctx, result)

                # Generate Java condition
                java_condition = self._translate_condition(condition, ctx)

                # Build the if-else block
                # Remove the "// VERIFIED:" comment from the java code for embedding
                then_code = re.sub(r"^//.*\n", "", then_java)
                else_code = re.sub(r"^//.*\n", "", else_java)

                java_code = f"""// IF-ELSE block translated with Z3 verification
// COBOL: {stmt.text[:80]}{'...' if len(stmt.text) > 80 else ''}
if ({java_condition}) {{
    {then_code}
}} else {{
    {else_code}
}}"""
                return java_code

        # No ELSE clause - just IF...END-IF with COMPUTE
        else:
            then_part = text[if_match.end()-8:end_if_pos] if end_if_pos > 0 else text[if_match.end()-8:]

            then_compute_match = re.search(
                r"COMPUTE\s+(.+)",
                then_part,
                re.IGNORECASE | re.DOTALL
            )

            if then_compute_match:
                then_compute = "COMPUTE " + then_compute_match.group(1).strip().rstrip(".")
                if not then_compute.endswith("."):
                    then_compute += "."

                then_stmt = CobolStatement(
                    type=StatementType.COMPUTE,
                    text=then_compute,
                    line_number=stmt.line_number,
                    is_mathematical=True,
                    variables_used=self.classifier._extract_variables(then_compute),
                    target_variable=self.classifier._extract_target(then_compute),
                )

                then_java = self._translate_math_statement(then_stmt, ctx, result)
                java_condition = self._translate_condition(condition, ctx)

                then_code = re.sub(r"^//.*\n", "", then_java)

                java_code = f"""// IF block translated with Z3 verification
// COBOL: {stmt.text[:80]}{'...' if len(stmt.text) > 80 else ''}
if ({java_condition}) {{
    {then_code}
}}"""
                return java_code

        # Fall back to LLM
        return self._translate_batch_llm([stmt], ctx, result)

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
            r"PERFORM\s+VARYING\s+(\S+)\s+FROM\s+(\S+)\s+BY\s+(\S+)\s+UNTIL\s+(.+?)(?:COMPUTE|ADD|SUBTRACT|MULTIPLY|DIVIDE)",
            text,
            re.IGNORECASE | re.DOTALL
        )

        if not loop_match:
            # Can't parse, fall back to LLM
            return self._translate_batch_llm([stmt], ctx, result)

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
        cond_match = re.match(r"(\S+)\s*>\s*(\S+)", until_condition, re.IGNORECASE)
        if cond_match:
            limit_var = cond_match.group(2).strip()
            limit_java = self._translate_value(limit_var, ctx)
            loop_condition = f"this.{counter_java}.compareTo({limit_java}) <= 0"
        else:
            # Try other condition patterns
            cond_match = re.match(r"(\S+)\s*>=\s*(\S+)", until_condition, re.IGNORECASE)
            if cond_match:
                limit_var = cond_match.group(2).strip()
                limit_java = self._translate_value(limit_var, ctx)
                loop_condition = f"this.{counter_java}.compareTo({limit_java}) < 0"
            else:
                # Can't parse condition, fall back to LLM
                return self._translate_batch_llm([stmt], ctx, result)

        # Extract the loop body - everything between UNTIL condition and END-PERFORM
        end_perform_pos = text_upper.find("END-PERFORM")
        if end_perform_pos < 0:
            return self._translate_batch_llm([stmt], ctx, result)

        # Find where the loop body starts (after UNTIL condition)
        body_start = loop_match.end() - 7  # -7 for "COMPUTE" etc that was captured
        loop_body = text[body_start:end_perform_pos].strip()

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
                # Remove the "// VERIFIED:" comment for embedding in loop
                body_java = re.sub(r"^//.*\n", "", body_java)
                translated_body_lines.append(f"        {body_java}")
            else:
                # Other statements (MOVE, etc.)
                result.statements_llm += 1
                translated_body_lines.append(f"        // {body_stmt_text}")

        translated_body = "\n".join(translated_body_lines)

        # Generate the for-loop
        java_code = f"""// PERFORM VARYING loop translated with Z3 verification
// COBOL: {stmt.text[:80]}{'...' if len(stmt.text) > 80 else ''}
for (this.{counter_java} = {start_java}; {loop_condition}; this.{counter_java} = this.{counter_java}.add({step_java})) {{
{translated_body}
}}"""
        return java_code

    def _parse_loop_body(self, body: str) -> list[str]:
        """Parse the body of a PERFORM loop into individual statements.

        Args:
            body: The loop body text.

        Returns:
            List of statement texts.
        """
        statements = []
        current_stmt = []

        # Split by keywords that start new statements
        keywords = ["COMPUTE", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE", "MOVE"]

        body_upper = body.upper()
        positions = []

        for kw in keywords:
            idx = 0
            while True:
                pos = body_upper.find(kw, idx)
                if pos < 0:
                    break
                # Make sure it's a word boundary
                if pos == 0 or not body_upper[pos-1].isalpha():
                    positions.append(pos)
                idx = pos + 1

        positions.sort()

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

        # Check if it's a variable
        java_name = ctx.name_mapper.to_java(value)
        if java_name != value.lower().replace("-", ""):
            # It was found in the mapper
            return f"this.{java_name}"

        # Check if it looks like a COBOL variable (starts with letter, has hyphens)
        if re.match(r"^[A-Z][A-Z0-9\-]*$", value, re.IGNORECASE) and "-" in value:
            java_name = ctx.name_mapper.to_java(value)
            return f"this.{java_name}"

        # Otherwise, treat as a literal
        if "." in value:
            return f'new BigDecimal("{value}")'
        else:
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

        # Parse MOVE pattern: MOVE source TO target
        match = re.match(r"MOVE\s+(\S+)\s+TO\s+(\S+)", text, re.IGNORECASE)
        if match:
            source = match.group(1).strip()
            target = match.group(2).strip()

            source_java = self._translate_value(source, ctx)
            target_java = ctx.name_mapper.to_java(target)

            java_code = f"this.{target_java} = {source_java};"
            return f"// {text}.\n{java_code}"

        # Fallback to comment
        result.statements_llm += 1
        return f"// {text}. // TODO: Manual translation needed"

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
        return f"{comment}\n{java_code}"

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

        # Parse ADD: ADD A TO B
        if text_upper.startswith("ADD"):
            match = re.match(
                r"ADD\s+(\S+)\s+TO\s+(\S+)",
                text_clean,
                re.IGNORECASE
            )
            if match:
                source, target = match.group(1), match.group(2)
                rounded = " ROUNDED" if has_rounded else ""
                return f"COMPUTE {target}{rounded} = {target} + {source}."

        # Parse SUBTRACT: SUBTRACT A FROM B
        if text_upper.startswith("SUBTRACT"):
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

        # Fallback: return original
        return stmt.text
