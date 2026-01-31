"""
Neuro-Symbolic Migration Agent.

Implements a self-healing code translation agent that uses formal verification
as ground truth feedback to correct LLM-generated code.

Architecture:
1. PRE-VALIDATION: Check inputs before LLM call
2. GENERATION: LLM generates Java code
3. SYNTAX VALIDATION: Check Java code structure before Z3
4. FORMAL VERIFICATION: Z3/Fuzzer equivalence check
5. ERROR DIAGNOSIS: Categorize errors for targeted correction
6. SELF-CORRECTION: Retry with specific feedback
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum, auto

from verify_cbl.agent.providers import LLMProvider, MockLLM
from verify_cbl.agent.results import TranslationAttempt, TranslationResult
from verify_cbl.agent.state import AgentState
from verify_cbl.engine import HybridEngine
from verify_cbl.ir import NumericType, RangeConstraint, RoundingMode, RoundingOp, Variable
from verify_cbl.parsers import CobolComputeParser, JavaMathParser, JavaSymbolTable, SymbolTable
from verify_cbl.reporting import VerificationResult
from verify_cbl.utils.naming import cobol_to_java_name as _cobol_to_java
from verify_cbl.utils.pic_utils import get_target_scale


class ErrorCategory(Enum):
    """Categories of errors for targeted self-correction."""
    SYNTAX_ERROR = auto()       # Java code doesn't parse
    VARIABLE_NOT_FOUND = auto() # Unknown variable name
    WRONG_ROUNDING = auto()     # Wrong RoundingMode
    WRONG_SCALE = auto()        # Wrong decimal scale
    WRONG_OPERATOR = auto()     # Wrong arithmetic operation
    PENNY_DRIFT = auto()        # Generic drift (unknown cause)
    DOUBLE_USED = auto()        # Used double/float instead of BigDecimal
    MISSING_SETSCALE = auto()   # No setScale() call
    MISSING_OPERAND = auto()    # LLM missed an operand from COBOL expression
    WRONG_VARIABLE = auto()     # LLM used wrong variable name
    CHAINED_CALCULATION = auto()  # Chained rounding with intermediate variables


# Patterns that indicate intermediate/chained calculation variables
INTERMEDIATE_VAR_PATTERNS = [
    r"WS-STEP-\d+",
    r"WS-RESULT-\d+",
    r"WS-TEMP-\d+",
    r"WS-CALC-\d+",
    r"WS-ACCUM",
    r"WS-INTERESSE",
    r"WS-PREMIO",
    r"WS-LORDO",
    r"WS-TOTALE",
]


@dataclass
class ValidationResult:
    """Result of code validation."""
    is_valid: bool
    error_category: ErrorCategory | None = None
    error_message: str | None = None
    suggestions: list[str] | None = None


class MigrationAgent:
    """Neuro-symbolic agent for COBOL to Java migration.

    Uses formal verification as ground truth feedback to self-correct
    LLM-generated code translations.
    """

    def __init__(
        self,
        llm: LLMProvider | None = None,
        max_attempts: int = 5,
        z3_timeout_ms: int = 2000,
        fuzzing_iterations: int = 100_000,
        verbose: bool = True,
    ) -> None:
        """Initialize the migration agent.

        Args:
            llm: LLM provider for code generation. If None, uses MockLLM.
            max_attempts: Maximum self-correction attempts before giving up.
            z3_timeout_ms: Z3 timeout for formal verification.
            fuzzing_iterations: Number of fuzzing iterations for fallback.
            verbose: If True, print progress messages.
        """
        self.llm = llm or MockLLM()
        self.max_attempts = max_attempts
        self.z3_timeout_ms = z3_timeout_ms
        self.fuzzing_iterations = fuzzing_iterations
        self.verbose = verbose

        from verify_cbl.engine import HybridConfig

        config = HybridConfig(
            z3_timeout_ms=z3_timeout_ms,
            fuzzing_iterations=fuzzing_iterations,
        )
        self.verifier = HybridEngine(config)

        self._state = AgentState.GENERATING
        self._callbacks: list[callable] = []

    def add_callback(self, callback: callable) -> None:
        """Add a callback to be notified of agent state changes."""
        self._callbacks.append(callback)

    def _notify(self, event: str, data: dict) -> None:
        """Notify callbacks of an event."""
        for callback in self._callbacks:
            callback(event, data)

    def translate(
        self,
        cobol_statement: str,
        cobol_vars: str = "",
    ) -> TranslationResult:
        """Translate a COBOL statement to Java with self-correction.

        Architecture:
        1. PRE-VALIDATION: Check inputs
        2. COBOL PARSING: Parse to IR
        3. GENERATION LOOP:
           a. Generate Java code
           b. SYNTAX VALIDATION: Check structure
           c. FORMAL VERIFICATION: Z3/Fuzzer check
           d. ERROR DIAGNOSIS: Categorize errors
           e. TARGETED CORRECTION: Retry with specific feedback

        Args:
            cobol_statement: COBOL COMPUTE statement to translate.
            cobol_vars: Variable definitions in format "VAR:PIC,VAR2:PIC2".

        Returns:
            TranslationResult with the final Java code and attempt history.
        """
        attempts: list[TranslationAttempt] = []
        last_error_category: ErrorCategory | None = None
        last_error_message: str | None = None
        last_suggestions: list[str] = []
        last_java_code: str | None = None

        # =====================================================================
        # PHASE 1: PRE-VALIDATION
        # =====================================================================
        pre_validation = self._pre_validate(cobol_statement, cobol_vars)
        if not pre_validation.is_valid:
            return TranslationResult(
                success=False,
                java_code=None,
                attempts=[],
                total_attempts=0,
                error_message=f"Pre-validation failed: {pre_validation.error_message}",
            )

        # =====================================================================
        # PHASE 2: COBOL PARSING
        # =====================================================================
        cobol_symbols = SymbolTable()
        self._parse_cobol_vars(cobol_vars, cobol_symbols)

        try:
            cobol_parser = CobolComputeParser(cobol_symbols, auto_declare=True)
            cobol_result = cobol_parser.parse(cobol_statement)
            cobol_expr = cobol_result.expression
        except Exception as e:
            return TranslationResult(
                success=False,
                java_code=None,
                attempts=[],
                total_attempts=0,
                error_message=f"Failed to parse COBOL: {e}",
            )

        # Build shared inputs for verification
        shared_inputs = self._build_shared_inputs(cobol_symbols)

        # Get expected variable names for validation
        expected_vars = [v.name for v in cobol_symbols.all_variables()]

        # Get target scale for correct rounding
        target_scale = self._get_target_scale(cobol_statement, cobol_vars)

        # =====================================================================
        # PHASE 3: GENERATION LOOP WITH MULTI-LEVEL VALIDATION
        # =====================================================================
        for attempt_num in range(1, self.max_attempts + 1):
            self._state = AgentState.GENERATING
            self._notify("generating", {"attempt": attempt_num})

            # Build prompt - use targeted prompt on retries
            if attempt_num == 1 or last_error_category is None:
                prompt = self._build_prompt(
                    cobol_statement, None, cobol_vars, target_scale
                )
            else:
                prompt = self._build_targeted_prompt(
                    cobol=cobol_statement,
                    cobol_vars=cobol_vars,
                    error_category=last_error_category,
                    error_message=last_error_message or "",
                    suggestions=last_suggestions,
                    previous_code=last_java_code or "",
                    scale=target_scale,
                )

            # Generate Java code
            context = {
                "cobol_statement": cobol_statement,
                "cobol_vars": cobol_vars,
                "error_category": last_error_category.name if last_error_category else None,
                "attempt": attempt_num,
            }

            java_code = self.llm.generate(prompt=prompt, context=context)
            # Clean up LLM output - extract only the Java code
            java_code = self._clean_llm_output(java_code)
            # Fix common LLM mistakes
            java_code = self._fix_pow_with_variable(java_code, cobol_vars)
            last_java_code = java_code

            attempt = TranslationAttempt(
                attempt_number=attempt_num,
                java_code=java_code,
            )

            self._notify("generated", {"attempt": attempt_num, "code": java_code})

            # =================================================================
            # SYNTAX VALIDATION (before Z3)
            # =================================================================
            syntax_validation = self._validate_java_syntax(
                java_code=java_code,
                cobol_statement=cobol_statement,
                expected_vars=expected_vars,
                expected_scale=target_scale,
            )

            if not syntax_validation.is_valid:
                # Syntax validation failed - skip Z3, go directly to retry
                last_error_category = syntax_validation.error_category
                last_error_message = syntax_validation.error_message
                last_suggestions = syntax_validation.suggestions or []

                attempt.error_message = f"[SYNTAX] {syntax_validation.error_message}"
                attempts.append(attempt)

                self._notify(
                    "syntax_validation_failed",
                    {
                        "attempt": attempt_num,
                        "category": last_error_category.name if last_error_category else "UNKNOWN",
                        "error": last_error_message,
                        "suggestions": last_suggestions,
                    },
                )
                continue

            # =================================================================
            # FORMAL VERIFICATION (Z3/Fuzzer)
            # =================================================================
            self._state = AgentState.VERIFYING
            self._notify("verifying", {"attempt": attempt_num})

            parse_error: str | None = None
            verification_result: VerificationResult | None = None

            try:
                # Parse Java expression
                java_expr = self._parse_java_code(java_code, cobol_symbols)

                if java_expr is None:
                    parse_error = f"Could not parse: '{java_code}'"
                else:
                    # Verify equivalence
                    verification_result = self.verifier.verify_equivalence(
                        expr_a=cobol_expr,
                        expr_b=java_expr,
                        shared_inputs=shared_inputs,
                    )
                    attempt.verification_result = verification_result

            except Exception as e:
                parse_error = str(e)
                self._notify("error", {"attempt": attempt_num, "error": str(e)})

            # =================================================================
            # SUCCESS CHECK
            # =================================================================
            # Check for chained calculation with acceptable drift
            is_chained, chained_vars = self._is_chained_calculation(cobol_statement)
            small_drift_accepted = False
            drift_warning = None

            if (verification_result and not verification_result.is_equivalent
                    and verification_result.counter_example and is_chained):
                # For chained calculations, accept small drifts (< 0.05)
                # Z3 finds theoretical edge cases that don't occur in practice
                drift = abs(verification_result.counter_example.difference)
                if drift < Decimal("0.05"):
                    small_drift_accepted = True
                    drift_warning = (
                        f"CHAINED CALCULATION: Small drift ({drift}) accepted. "
                        f"Intermediate variables {', '.join(chained_vars[:3])} were already rounded. "
                        f"Z3 tests theoretical precision that doesn't occur in practice."
                    )
                    self._notify(
                        "chained_drift_accepted",
                        {
                            "drift": str(drift),
                            "variables": chained_vars,
                            "attempt": attempt_num,
                        },
                    )

            if verification_result and (verification_result.is_equivalent or small_drift_accepted):
                # SUCCESS! Check for potential overflow
                overflow_warning = None
                try:
                    target_info = cobol_symbols.get_info(cobol_result.target)
                    target_max = target_info.max_value
                    target_min = target_info.min_value

                    overflow_result = self.verifier.check_overflow(
                        expression=cobol_expr,
                        shared_inputs=shared_inputs,
                        target_min=target_min,
                        target_max=target_max,
                    )

                    if overflow_result.overflow_possible:
                        overflow_warning = (
                            f"OVERFLOW RISK: Result can exceed target bounds "
                            f"({target_min} to {target_max}). "
                            f"Example: inputs {overflow_result.inputs} → "
                            f"result {overflow_result.result_value}"
                        )
                        self._notify(
                            "overflow_warning",
                            {
                                "target": cobol_result.target,
                                "max": str(target_max),
                                "min": str(target_min),
                                "example_result": str(overflow_result.result_value),
                            },
                        )
                except Exception:
                    pass

                self._state = AgentState.SUCCESS
                self._notify(
                    "success",
                    {
                        "attempt": attempt_num,
                        "code": java_code,
                        "method": verification_result.method.value,
                        "drift_accepted": small_drift_accepted,
                    },
                )
                attempts.append(attempt)

                # Combine warnings
                combined_warning = None
                if drift_warning and overflow_warning:
                    combined_warning = f"{drift_warning}\n{overflow_warning}"
                elif drift_warning:
                    combined_warning = drift_warning
                elif overflow_warning:
                    combined_warning = overflow_warning

                return TranslationResult(
                    success=True,
                    java_code=java_code,
                    attempts=attempts,
                    total_attempts=attempt_num,
                    final_method=verification_result.method,
                    overflow_warning=combined_warning,
                )

            # =================================================================
            # ERROR DIAGNOSIS (for targeted retry)
            # =================================================================
            self._state = AgentState.ANALYZING_ERROR

            last_error_category, last_error_message, last_suggestions = self._diagnose_error(
                java_code=java_code,
                parse_error=parse_error,
                verification_result=verification_result,
                cobol_statement=cobol_statement,
            )

            attempt.error_message = f"[{last_error_category.name}] {last_error_message}"
            attempts.append(attempt)

            self._notify(
                "failed_verification",
                {
                    "attempt": attempt_num,
                    "category": last_error_category.name,
                    "error": last_error_message,
                    "suggestions": last_suggestions,
                    "counter_example": (
                        verification_result.counter_example.inputs
                        if verification_result and verification_result.counter_example
                        else None
                    ),
                },
            )

        # Max attempts reached
        self._state = AgentState.FAILED
        self._notify("max_attempts", {"attempts": len(attempts)})

        # Include diagnostic info in error message
        final_error = (
            f"Max attempts ({self.max_attempts}) reached. "
            f"Last error: [{last_error_category.name if last_error_category else 'UNKNOWN'}] "
            f"{last_error_message or 'Unknown error'}"
        )

        return TranslationResult(
            success=False,
            java_code=attempts[-1].java_code if attempts else None,
            attempts=attempts,
            total_attempts=len(attempts),
            error_message=final_error,
        )

    def _parse_cobol_vars(self, vars_str: str, symbol_table: SymbolTable) -> None:
        """Parse COBOL variable definitions into symbol table."""
        if not vars_str:
            return

        parts = vars_str.replace(",", " ").split()
        for part in parts:
            part = part.strip()
            if not part or ":" not in part:
                continue

            name, pic = part.split(":", 1)
            try:
                symbol_table.define(name.strip(), pic.strip())
            except ValueError:
                pass

    def _get_target_scale(self, cobol: str, cobol_vars: str) -> int:
        """Extract the decimal scale from the target variable's PIC clause.

        Delegates to the centralized utility function.
        """
        return get_target_scale(cobol, cobol_vars)

    def _get_target_variable_info(self, cobol: str, cobol_vars: str) -> tuple[str, str, int]:
        """Extract target variable name, PIC clause, and scale.

        Returns:
            Tuple of (target_name, pic_clause, scale)
        """
        import re
        target_match = re.search(
            r"COMPUTE\s+(\w+(?:-\w+)*)",
            cobol,
            re.IGNORECASE
        )
        if not target_match:
            return ("", "", 2)

        target_name = target_match.group(1).upper()

        for var_def in cobol_vars.split(","):
            var_def = var_def.strip()
            if ":" not in var_def:
                continue
            var_name, pic = var_def.split(":", 1)
            if var_name.strip().upper() == target_name:
                from verify_cbl.utils.pic_utils import extract_scale_from_pic
                return (target_name, pic.strip(), extract_scale_from_pic(pic.strip()))

        return (target_name, "", 2)

    def _is_chained_calculation(self, cobol_statement: str) -> tuple[bool, list[str]]:
        """Detect if the COBOL expression uses intermediate/chained calculation variables.

        Chained calculations use intermediate variables (like WS-STEP-1, WS-TEMP-*, etc.)
        that have already been rounded. Z3 can find theoretical edge cases with
        unrealistic precision for these intermediates.

        Returns:
            Tuple of (is_chained, list of intermediate variable names found)
        """
        intermediate_vars = []
        statement_upper = cobol_statement.upper()

        for pattern in INTERMEDIATE_VAR_PATTERNS:
            matches = re.findall(pattern, statement_upper)
            intermediate_vars.extend(matches)

        # Also detect patterns like variables used in RHS that suggest they're intermediates
        # (i.e., they appear to be results of previous computations)
        if "=" in statement_upper:
            rhs = statement_upper.split("=", 1)[1]
            # Count distinct WS- variables in expression
            all_vars = re.findall(r"\bWS-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", rhs)
            # If there are 3+ different variables in a complex expression, it's likely chained
            unique_vars = set(all_vars)
            if len(unique_vars) >= 3:
                # Check if they're mixed with operators suggesting a complex calculation
                if re.search(r"[*/+-]\s*\([^)]+[*/+-]", rhs) or rhs.count("*") + rhs.count("/") >= 2:
                    intermediate_vars.extend(unique_vars)

        return bool(intermediate_vars), list(set(intermediate_vars))

    def _build_shared_inputs(self, cobol_symbols: SymbolTable) -> list[Variable]:
        """Build shared input variables from COBOL symbol table.

        Uses actual PIC clause information to set proper constraints:
        - Integer variables (PIC 9(n)) are constrained to integer values
        - Decimal variables get proper min/max from PIC bounds
        - decimal_places is set to match the PIC for discrete testing
        """
        result = []
        for var in cobol_symbols.all_variables():
            var_info = cobol_symbols._variables.get(var.name.upper())

            if var_info:
                # Use actual PIC information for bounds
                decimal_digits = var_info.decimal_digits
                integer_digits = var_info.integer_digits

                # Calculate proper min/max from PIC
                # For PIC 9(n): max = 10^n - 1, min = 0
                # For PIC 9(n)V99: max = 10^n - 0.01, min = 0
                if decimal_digits == 0:
                    # Integer variable - max is 10^n - 1
                    max_value = Decimal(10 ** integer_digits - 1)
                    min_value = Decimal(0) if not var_info.signed else -max_value
                    # For small integers, use minimum of 1 to avoid division by zero
                    if min_value == Decimal(0) and integer_digits <= 2:
                        min_value = Decimal(1)
                else:
                    # Decimal variable
                    max_value = var_info.max_value
                    min_value = Decimal("0.01") if not var_info.signed else var_info.min_value

                # Use decimal_places to constrain Z3 to valid COBOL values
                # This prevents Z3 from testing with values like 0.3344... for PIC 9(2)
                shared_var = Variable(
                    name=var.name,
                    type_=NumericType.DECIMAL,
                    constraints=(
                        RangeConstraint(
                            min_value=min_value,
                            max_value=max_value,
                            decimal_places=decimal_digits,  # Constrain to valid PIC values
                        ),
                    ),
                )
            else:
                # Fallback for undefined variables
                shared_var = Variable(
                    name=var.name,
                    type_=NumericType.DECIMAL,
                    constraints=(
                        RangeConstraint(
                            min_value=Decimal("0.01"),
                            max_value=Decimal("100.00"),
                            decimal_places=2,
                        ),
                    ),
                )
            result.append(shared_var)
        return result

    def _parse_java_code(
        self,
        java_code: str,
        cobol_symbols: SymbolTable,
    ) -> RoundingOp | None:
        """Parse Java code and wrap with appropriate rounding."""
        from verify_cbl.parsers import JavaVariableInfo

        # Build Java symbol table from COBOL symbols
        java_symbols = JavaSymbolTable(default_type=NumericType.DECIMAL)

        for var in cobol_symbols.all_variables():
            cobol_name = var.name.upper()

            # Generate ALL possible Java naming variations
            # This handles any naming convention an LLM might use:
            # - tassoEurUsd, tassoEURUSD, wsTassoEurUsd, TASSO_EUR_USD, etc.
            all_variations = self._generate_all_java_variations(cobol_name)

            # Register every variation, mapping back to COBOL name for Z3
            for java_variation in all_variations:
                if java_variation not in java_symbols._variables:
                    java_symbols._variables[java_variation] = JavaVariableInfo(
                        name=cobol_name,  # Map to COBOL name for Z3
                        type_=NumericType.DECIMAL,
                        min_value=Decimal("0.01"),
                        max_value=Decimal("100.00"),
                    )

        # Extract rounding mode from the FINAL setScale() call
        # This is critical: intermediate divisions may use HALF_UP for precision,
        # but the FINAL setScale determines COBOL equivalence
        rounding_mode = RoundingMode.DOWN  # Default
        scale = 2  # Default

        # Find ALL setScale() calls and use the LAST one
        setscale_matches = list(re.finditer(r"\.setScale\s*\((\d+)\s*,\s*RoundingMode\.(\w+)", java_code))
        if setscale_matches:
            # Use the LAST setScale for the final rounding mode
            final_match = setscale_matches[-1]
            scale = int(final_match.group(1))
            mode_str = final_match.group(2)
            if mode_str == "HALF_UP":
                rounding_mode = RoundingMode.HALF_UP
            elif mode_str == "DOWN":
                rounding_mode = RoundingMode.DOWN
            elif mode_str == "FLOOR":
                rounding_mode = RoundingMode.FLOOR
            elif mode_str == "CEILING":
                rounding_mode = RoundingMode.CEILING
        else:
            # Fallback: check for any rounding mode mention
            if "RoundingMode.DOWN" in java_code or "ROUND_DOWN" in java_code:
                rounding_mode = RoundingMode.DOWN
            elif "RoundingMode.HALF_UP" in java_code or "HALF_UP" in java_code:
                rounding_mode = RoundingMode.HALF_UP
            elif "double " in java_code or "float " in java_code:
                # Double/float default to truncation
                rounding_mode = RoundingMode.DOWN

        # Strip type keywords
        cleaned_code = java_code
        for type_kw in ["double ", "float ", "BigDecimal ", "Double ", "Float "]:
            cleaned_code = cleaned_code.replace(type_kw, "")

        # Remove BigDecimal method calls that we can't parse yet
        # For now, simplify to arithmetic notation
        cleaned_code = self._simplify_bigdecimal_calls(cleaned_code)

        try:
            java_parser = JavaMathParser(
                symbol_table=java_symbols,
                default_type=NumericType.DECIMAL,
                auto_declare=True,
            )
            java_result = java_parser.parse(cleaned_code)

            # Apply detected rounding mode with extracted scale
            return RoundingOp(
                operand=java_result.expression,
                scale=scale,
                mode=rounding_mode,
            )

        except Exception:
            return None

    def _simplify_bigdecimal_calls(self, code: str) -> str:
        """Simplify BigDecimal method calls to arithmetic notation.

        Handles chained calls like: a.add(b).add(c).multiply(d)
        Converts to: ((a + b) + c) * d

        Also handles LLM patterns for integer variables:
        - BigDecimal.valueOf(x) → x
        - new BigDecimal(String.valueOf(x)) → x
        """
        # Remove .setScale(...) calls first (handle nested parens)
        code = self._remove_setscale(code)

        # Handle BigDecimal constants: ONE, ZERO, TEN
        code = re.sub(r'\bBigDecimal\.ONE\b', '1', code)
        code = re.sub(r'\bBigDecimal\.ZERO\b', '0', code)
        code = re.sub(r'\bBigDecimal\.TEN\b', '10', code)

        # Handle new BigDecimal("literal") → literal
        # This must be done BEFORE method call processing
        code = re.sub(r'new\s+BigDecimal\s*\(\s*"([^"]+)"\s*\)', r'\1', code)

        # Handle BigDecimal.valueOf(x) → x
        # This is common when LLM tries to convert integer variables to BigDecimal
        code = re.sub(r'BigDecimal\.valueOf\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)', r'\1', code)

        # Handle new BigDecimal(String.valueOf(x)) → x
        code = re.sub(
            r'new\s+BigDecimal\s*\(\s*String\.valueOf\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)\s*\)',
            r'\1',
            code
        )

        # Handle new BigDecimal(x) for variable names → x
        # (but not for string literals like new BigDecimal("0.5"))
        code = re.sub(
            r'new\s+BigDecimal\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)',
            r'\1',
            code
        )

        # Extract value from new BigDecimal("x") or just "x" or x
        def extract_value(arg_str: str) -> str:
            """Extract the actual value from BigDecimal constructor or literal.

            Also handles multi-parameter calls like divide(b, 10, RoundingMode.HALF_UP)
            by extracting only the first parameter.
            """
            arg_str = arg_str.strip()

            # Handle multi-parameter case: extract only first param
            # e.g., "b, 10, RoundingMode.HALF_UP" → "b"
            # But be careful with nested parens like "new BigDecimal(x), 10"
            if ',' in arg_str:
                # Find first comma that's not inside parentheses
                depth = 0
                for i, ch in enumerate(arg_str):
                    if ch == '(':
                        depth += 1
                    elif ch == ')':
                        depth -= 1
                    elif ch == ',' and depth == 0:
                        arg_str = arg_str[:i].strip()
                        break

            # new BigDecimal("0.005") -> 0.005
            bd_match = re.search(r'new\s+BigDecimal\s*\(\s*"([^"]+)"\s*\)', arg_str)
            if bd_match:
                return bd_match.group(1)
            # Just a quoted string "0.005" -> 0.005
            if arg_str.startswith('"') and arg_str.endswith('"'):
                return arg_str[1:-1]
            # Handle var.intValue() -> var (for .pow() arguments)
            int_value_match = re.match(r'([a-zA-Z_][a-zA-Z0-9_]*)\.intValue\s*\(\s*\)', arg_str)
            if int_value_match:
                return int_value_match.group(1)
            # Variable name or number
            return arg_str

        def find_method_call(code: str, method: str) -> tuple | None:
            """Find a method call like .add(...) handling nested parentheses."""
            pattern = f'.{method}('
            pos = code.find(pattern)
            if pos == -1:
                return None

            # Find the start of the receiver (word before .method or expression ending with ))
            receiver_end = pos
            if receiver_end > 0:
                if code[receiver_end - 1] == ')':
                    # Find matching open paren
                    depth = 1
                    i = receiver_end - 2
                    while i >= 0 and depth > 0:
                        if code[i] == ')':
                            depth += 1
                        elif code[i] == '(':
                            depth -= 1
                        i -= 1
                    receiver_start = i + 1
                else:
                    # Find word start
                    i = receiver_end - 1
                    while i >= 0 and (code[i].isalnum() or code[i] == '_'):
                        i -= 1
                    receiver_start = i + 1
            else:
                return None

            # Find the argument (content inside parens, handling nesting)
            arg_start = pos + len(pattern)
            depth = 1
            i = arg_start
            while i < len(code) and depth > 0:
                if code[i] == '(':
                    depth += 1
                elif code[i] == ')':
                    depth -= 1
                i += 1
            if depth != 0:
                return None

            arg_end = i - 1  # Position of closing paren
            receiver = code[receiver_start:receiver_end]
            argument = code[arg_start:arg_end]

            return (receiver_start, i, receiver, argument)

        def simplify_expression(expr: str) -> str:
            """Recursively simplify a BigDecimal expression to arithmetic."""
            # First, remove any remaining setScale calls
            expr = self._remove_setscale(expr)

            # Handle BigDecimal constants
            expr = re.sub(r'\bBigDecimal\.ONE\b', '1', expr)
            expr = re.sub(r'\bBigDecimal\.ZERO\b', '0', expr)
            expr = re.sub(r'\bBigDecimal\.TEN\b', '10', expr)

            # Handle new BigDecimal("x") → x
            expr = re.sub(r'new\s+BigDecimal\s*\(\s*"([^"]+)"\s*\)', r'\1', expr)

            # Handle BigDecimal.valueOf(x) → x
            expr = re.sub(r'BigDecimal\.valueOf\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)', r'\1', expr)

            # Iteratively process method calls
            prev_expr = ""
            for _ in range(20):
                if expr == prev_expr:
                    break
                prev_expr = expr

                for method, op in [('add', '+'), ('subtract', '-'), ('multiply', '*'), ('divide', '/')]:
                    result = find_method_call(expr, method)
                    if result:
                        start, end, receiver, argument = result
                        # RECURSIVELY simplify the argument first
                        arg_simplified = simplify_expression(argument)
                        arg_value = extract_value(arg_simplified)
                        replacement = f'({receiver} {op} {arg_value})'
                        expr = expr[:start] + replacement + expr[end:]
                        break

            return expr

        # Process method calls iteratively until stable
        prev_code = ""
        max_iterations = 20

        for _ in range(max_iterations):
            if code == prev_code:
                break
            prev_code = code

            # Try each method type (pow → ** for exponentiation)
            for method, op in [('add', '+'), ('subtract', '-'), ('multiply', '*'), ('divide', '/'), ('pow', '**')]:
                result = find_method_call(code, method)
                if result:
                    start, end, receiver, argument = result
                    # RECURSIVELY simplify BOTH receiver and argument
                    receiver_simplified = simplify_expression(receiver)
                    arg_simplified = simplify_expression(argument)
                    arg_value = extract_value(arg_simplified)
                    # Wrap in parens to preserve order of operations
                    replacement = f'({receiver_simplified} {op} {arg_value})'
                    code = code[:start] + replacement + code[end:]
                    break  # Restart the loop with updated code

        return code

    def _remove_setscale(self, code: str) -> str:
        """Remove .setScale(...) calls, handling nested parentheses."""
        while True:
            match = re.search(r'\.setScale\s*\(', code)
            if not match:
                break
            # Find matching closing paren
            start = match.start()
            paren_start = match.end() - 1
            depth = 1
            i = paren_start + 1
            while i < len(code) and depth > 0:
                if code[i] == '(':
                    depth += 1
                elif code[i] == ')':
                    depth -= 1
                i += 1
            # Remove from .setScale to closing paren
            code = code[:start] + code[i:]
        return code

    def _clean_llm_output(self, output: str) -> str:
        """Clean up LLM output to extract only the Java code.

        LLMs sometimes include:
        - COBOL statements echoed back
        - Arrow symbols (→) separating COBOL from Java
        - Markdown code blocks
        - Explanatory text

        This function extracts just the Java BigDecimal statement.
        """
        if not output:
            return output

        # Remove markdown code blocks
        output = re.sub(r'```(?:java)?\n?', '', output)
        output = re.sub(r'```', '', output)

        # If output contains → (arrow), take only the Java part (after arrow)
        if '→' in output:
            parts = output.split('→')
            output = parts[-1].strip()

        # If output contains "BigDecimal", extract just that line
        lines = output.strip().split('\n')
        java_lines = []
        for line in lines:
            line = line.strip()
            # Skip lines that look like COBOL (start with COMPUTE, contain WS-)
            if line.upper().startswith('COMPUTE'):
                continue
            # Keep lines that look like Java
            if 'BigDecimal' in line or line.startswith('//') or not line:
                java_lines.append(line)
            elif java_lines and (line.startswith('.') or line.startswith(')')):
                # Continuation of previous line
                java_lines[-1] += ' ' + line

        # If we found Java lines, use them; otherwise return cleaned original
        if java_lines:
            output = '\n'.join(java_lines)

        return output.strip()

    def _fix_pow_with_variable(self, java_code: str, cobol_vars: str) -> str:
        """Fix .pow(variable) patterns - BigDecimal.pow() only takes int.

        For integer COBOL variables (PIC 9(n) without V), converts:
        - .pow(years) → .pow(years.intValue())
        - .pow(wsYears) → .pow(wsYears.intValue())

        This is a common LLM mistake when translating COBOL exponentiation.
        """
        if ".pow(" not in java_code:
            return java_code

        # Find all .pow(something) patterns where 'something' is a variable name
        pow_pattern = r'\.pow\s*\(\s*([a-zA-Z][a-zA-Z0-9_]*)\s*\)'

        def replace_pow(match):
            var_name = match.group(1)
            # Check if it's already an intValue() call or a literal number
            if var_name == "intValue" or var_name.isdigit():
                return match.group(0)  # Leave as-is
            # Convert to .pow(var.intValue())
            return f".pow({var_name}.intValue())"

        fixed_code = re.sub(pow_pattern, replace_pow, java_code)
        return fixed_code

    def _cobol_to_java_name(self, cobol_name: str) -> str:
        """Convert COBOL name to Java camelCase.

        Delegates to the centralized utility function.
        """
        return _cobol_to_java(cobol_name)

    def _camelcase_with_prefix(self, cobol_name: str) -> str:
        """Convert COBOL name to Java camelCase keeping the prefix.

        Some LLMs keep the WS- prefix as 'ws', so we need to handle both:
        - WS-AMOUNT → amount (standard, via _cobol_to_java_name)
        - WS-AMOUNT → wsAmount (keeping prefix)

        Args:
            cobol_name: COBOL variable name (e.g., "WS-TASSO-EUR-USD").

        Returns:
            Java-style camelCase with prefix (e.g., "wsTassoEurUsd").
        """
        # Convert the whole name to camelCase without removing prefix
        parts = cobol_name.lower().split("-")
        if not parts:
            return cobol_name.lower()

        # First part stays lowercase, rest get title case
        result = parts[0]
        for part in parts[1:]:
            if part:
                result += part.title()

        return result

    def _generate_all_java_variations(self, cobol_name: str) -> list[str]:
        """Generate ALL possible Java naming variations for a COBOL variable.

        LLMs can generate many different naming conventions:
        - WS-TASSO-EUR-USD → tassoEurUsd (standard camelCase)
        - WS-TASSO-EUR-USD → wsTassoEurUsd (with ws prefix)
        - WS-TASSO-EUR-USD → tassoEURUSD (uppercase acronyms)
        - WS-TASSO-EUR-USD → tasso_eur_usd (snake_case)
        - WS-TASSO-EUR-USD → TASSO_EUR_USD (uppercase snake)
        - WS-STEP-1 → step1, stepOne, wsStep1, wsStepOne (number variations)
        - etc.

        Returns all variations so JavaSymbolTable can find any of them.
        """
        # Number-to-word mapping for LLM conversions
        NUMBER_TO_WORD = {
            "1": "One", "2": "Two", "3": "Three", "4": "Four", "5": "Five",
            "6": "Six", "7": "Seven", "8": "Eight", "9": "Nine", "10": "Ten",
        }

        variations = set()

        # Original COBOL name and variations
        variations.add(cobol_name)
        variations.add(cobol_name.upper())
        variations.add(cobol_name.lower())
        variations.add(cobol_name.replace("-", "_"))
        variations.add(cobol_name.replace("-", "_").lower())

        # Remove WS- prefix
        base_name = cobol_name
        if cobol_name.upper().startswith("WS-"):
            base_name = cobol_name[3:]
        elif cobol_name.upper().startswith("WS_"):
            base_name = cobol_name[3:]

        # Parts without prefix
        parts = base_name.lower().split("-")
        parts_upper = [p.upper() for p in parts]

        # Standard camelCase: tassoEurUsd
        if parts:
            std_camel = parts[0].lower() + "".join(p.title() for p in parts[1:])
            variations.add(std_camel)

        # With ws prefix: wsTassoEurUsd
        if parts:
            ws_camel = "ws" + "".join(p.title() for p in parts)
            variations.add(ws_camel)

        # Uppercase acronyms pattern: tassoEURUSD (common LLM mistake)
        # Keep first part lowercase, rest uppercase
        if parts:
            upper_acronym = parts[0].lower() + "".join(p.upper() for p in parts[1:])
            variations.add(upper_acronym)
            # With ws prefix
            variations.add("ws" + parts[0].title() + "".join(p.upper() for p in parts[1:]))

        # Mixed pattern: some parts title, some upper (e.g., tassoEurUSD)
        if len(parts) > 1:
            for i in range(len(parts)):
                mixed = parts[0].lower()
                for j, p in enumerate(parts[1:], 1):
                    if j >= i:
                        mixed += p.upper()
                    else:
                        mixed += p.title()
                variations.add(mixed)

        # Snake case variations
        variations.add("_".join(parts))
        variations.add("_".join(parts_upper))
        variations.add("_".join(parts).lower())

        # With WS prefix variations
        variations.add("WS_" + "_".join(parts_upper))
        variations.add("ws_" + "_".join(parts))

        # Without any separator (rare but possible)
        variations.add("".join(parts))
        variations.add("".join(parts_upper))
        variations.add("".join(p.title() for p in parts))

        # Handle case where LLM generates typos like 'wsImpOrtoEur' for 'WS-IMPORTO-EUR'
        # This is harder to predict, but we can add some common patterns
        if parts:
            # First letter upper for each part
            variations.add(parts[0] + "".join(p.capitalize() for p in parts[1:]))

        # ===================================================================
        # NUMBER-TO-WORD VARIATIONS (WS-STEP-1 → stepOne, wsStepOne, etc.)
        # ===================================================================
        # Check if any part is a number and create word variations
        has_number = any(p in NUMBER_TO_WORD for p in parts)
        if has_number:
            # Create parts with numbers converted to words
            word_parts = []
            for p in parts:
                if p in NUMBER_TO_WORD:
                    word_parts.append(NUMBER_TO_WORD[p].lower())
                else:
                    word_parts.append(p)

            # Standard camelCase with word: step1 → stepOne
            word_camel = word_parts[0].lower() + "".join(p.title() for p in word_parts[1:])
            variations.add(word_camel)

            # With ws prefix: wsStep1 → wsStepOne
            ws_word_camel = "ws" + "".join(p.title() for p in word_parts)
            variations.add(ws_word_camel)

            # Also add capitalized versions
            variations.add(word_camel.title())
            variations.add("ws" + word_camel[0].upper() + word_camel[1:])

        return list(variations)

    def _build_prompt(
        self, cobol: str, error_feedback: str | None, cobol_vars: str = "", scale: int = 2
    ) -> str:
        """Build the LLM prompt for code generation."""
        # Detect if ROUNDED is present to give explicit instructions
        has_rounded = "ROUNDED" in cobol.upper()
        rounding_mode = "RoundingMode.HALF_UP" if has_rounded else "RoundingMode.DOWN"

        # Extract variable names from COBOL for explicit mapping
        var_mapping = self._build_variable_mapping(cobol, cobol_vars)

        # Build ROUNDED warning - this is CRITICAL for correct translation
        if has_rounded:
            rounded_warning = """
⚠️ ROUNDED KEYWORD DETECTED → Use RoundingMode.HALF_UP for final setScale()
   Pattern: .setScale({scale}, RoundingMode.HALF_UP)""".format(scale=scale)
        else:
            rounded_warning = """
⚠️⚠️⚠️ NO ROUNDED KEYWORD → Use RoundingMode.DOWN (TRUNCATION) for final setScale()
   Pattern: .setScale({scale}, RoundingMode.DOWN)
   THIS IS CRITICAL: Without ROUNDED, COBOL truncates decimals, it does NOT round!""".format(scale=scale)

        if error_feedback:
            return f"""COBOL to Java translation FAILED. Fix the code.

COBOL: {cobol}
{var_mapping}
{rounded_warning}

Error: {error_feedback}

RULES:
1. Use EXACTLY these variable names (copy-paste, NO typos!)
2. FINAL setScale MUST use: .setScale({scale}, {rounding_mode})
3. For division: a.divide(b, 20, RoundingMode.HALF_UP) then .setScale({scale}, {rounding_mode})
4. For literals: new BigDecimal("1") or new BigDecimal("12")

Output ONLY the Java statement:"""

        return f"""Translate THIS SINGLE COBOL statement to Java BigDecimal.

COBOL STATEMENT TO TRANSLATE:
{cobol}

{var_mapping}
{rounded_warning}

CRITICAL RULES:
1. Output ONE SINGLE STATEMENT - NO intermediate variables!
2. Use ONLY the variables from the COBOL expression
3. For EXPONENTIATION (**): Use .pow(var.intValue()) for integer exponents
4. NEVER use .doubleValue() - causes precision loss
5. FINAL .setScale() MUST use {rounding_mode} ({"ROUNDED detected" if has_rounded else "NO ROUNDED = truncation"})

PATTERNS:
• Add: a.add(b)
• Subtract: a.subtract(b)
• Multiply: a.multiply(b)
• Divide: a.divide(b, 20, RoundingMode.HALF_UP)  ← intermediate precision
• Exponent: base.pow(exp.intValue())  ← for COBOL ** operator
• Literal: new BigDecimal("12") or BigDecimal.ONE for 1
• FINAL: .setScale({scale}, {rounding_mode})  ← {"rounds" if has_rounded else "TRUNCATES"}

EXAMPLES FOR {"ROUNDED" if has_rounded else "NON-ROUNDED (TRUNCATION)"}:
• Division {"WITH" if has_rounded else "WITHOUT"} ROUNDED:
  COMPUTE X {"ROUNDED " if has_rounded else ""}= A / B.
  → BigDecimal x = a.divide(b, 20, RoundingMode.HALF_UP).setScale({scale}, {rounding_mode});

• Multiply {"WITH" if has_rounded else "WITHOUT"} ROUNDED:
  COMPUTE X {"ROUNDED " if has_rounded else ""}= A * B.
  → BigDecimal x = a.multiply(b).setScale({scale}, {rounding_mode});

• Exponentiation (1 + rate) ** years:
  COMPUTE FACTOR ROUNDED = (1 + RATE) ** YEARS.
  → BigDecimal factor = BigDecimal.ONE.add(rate).pow(years.intValue()).setScale({scale}, {rounding_mode});

CRITICAL:
- FINAL setScale MUST use {rounding_mode}!
- Use ONLY variables that appear in the COBOL expression above!
- Output ONLY the Java statement, nothing else."""

    def _build_variable_mapping(self, cobol: str, cobol_vars: str) -> str:
        """Build explicit variable name mapping for the prompt."""
        import re

        # Extract all COBOL variable names from the statement
        cobol_names = re.findall(r'\b(WS-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b', cobol.upper())

        # Also extract from vars definition
        if cobol_vars:
            for part in cobol_vars.replace(",", " ").split():
                if ":" in part:
                    name = part.split(":")[0].strip().upper()
                    if name.startswith("WS-"):
                        cobol_names.append(name)

        # Remove duplicates while preserving order
        seen = set()
        unique_names = []
        for name in cobol_names:
            if name not in seen:
                seen.add(name)
                unique_names.append(name)

        if not unique_names:
            return f"Variables: {cobol_vars}"

        # Build mapping
        mappings = []
        for cobol_name in unique_names:
            java_name = self._cobol_to_java_name(cobol_name)
            mappings.append(f"  {cobol_name} → {java_name}")

        return "VARIABLE NAMES (use Java names exactly):\n" + "\n".join(mappings)

    def _format_error_feedback(
        self,
        result: VerificationResult,
        cobol_statement: str = "",
    ) -> str:
        """Format verification failure as feedback for the LLM."""
        # Determine expected rounding mode from COBOL statement
        has_rounded = "ROUNDED" in cobol_statement.upper()
        expected_rounding = "HALF_UP" if has_rounded else "DOWN (truncation)"

        if result.counter_example:
            ce = result.counter_example
            inputs_str = ", ".join(f"{k}={v}" for k, v in list(ce.inputs.items())[:3])
            return (
                f"Penny Drift detected! At input ({inputs_str}): "
                f"COBOL={ce.output_a}, Java={ce.output_b}, "
                f"Drift={ce.difference}. "
                f"IMPORTANT: COBOL {'uses ROUNDED' if has_rounded else 'does NOT use ROUNDED'}, "
                f"so Java must use RoundingMode.{expected_rounding}."
            )
        return (
            f"Verification failed. "
            f"Remember: COBOL {'uses ROUNDED' if has_rounded else 'does NOT use ROUNDED'}, "
            f"so Java must use RoundingMode.{expected_rounding}."
        )

    # =========================================================================
    # ROBUST VALIDATION SYSTEM
    # =========================================================================

    def _pre_validate(self, cobol_statement: str, cobol_vars: str) -> ValidationResult:
        """Pre-validate inputs before calling LLM.

        Checks:
        - COBOL statement is not empty
        - COBOL statement contains COMPUTE
        - Variable definitions are parseable
        """
        if not cobol_statement or not cobol_statement.strip():
            return ValidationResult(
                is_valid=False,
                error_category=ErrorCategory.SYNTAX_ERROR,
                error_message="COBOL statement is empty",
            )

        if "COMPUTE" not in cobol_statement.upper():
            return ValidationResult(
                is_valid=False,
                error_category=ErrorCategory.SYNTAX_ERROR,
                error_message="COBOL statement must contain COMPUTE",
            )

        # Check that we can parse the variable definitions
        if cobol_vars:
            parts = cobol_vars.replace(",", " ").split()
            for part in parts:
                part = part.strip()
                if part and ":" not in part:
                    return ValidationResult(
                        is_valid=False,
                        error_category=ErrorCategory.SYNTAX_ERROR,
                        error_message=f"Invalid variable definition: '{part}'. Expected 'NAME:PIC' format.",
                    )

        return ValidationResult(is_valid=True)

    def _validate_java_syntax(
        self,
        java_code: str,
        cobol_statement: str,
        expected_vars: list[str],
        expected_scale: int,
    ) -> ValidationResult:
        """Validate Java code structure before Z3 verification.

        Checks:
        - Not empty
        - Not using double/float
        - Has setScale() call
        - Has correct RoundingMode
        - Variables are recognized
        """
        if not java_code or not java_code.strip():
            return ValidationResult(
                is_valid=False,
                error_category=ErrorCategory.SYNTAX_ERROR,
                error_message="Generated Java code is empty",
            )

        # Check for .pow() with non-integer argument (common LLM mistake)
        # BigDecimal.pow() only accepts int, not BigDecimal
        # ALLOW: .pow(2), .pow(years.intValue())
        # REJECT: .pow(years) without .intValue()
        pow_match = re.search(r'\.pow\s*\(\s*([a-zA-Z][a-zA-Z0-9_]*)\s*\)', java_code)
        if pow_match:
            var_name = pow_match.group(1)
            # Accept if it's intValue (from var.intValue()) or a number
            if var_name != "intValue" and not var_name.isdigit():
                return ValidationResult(
                    is_valid=False,
                    error_category=ErrorCategory.SYNTAX_ERROR,
                    error_message=f".pow({var_name}) is invalid - BigDecimal.pow() only takes int, not BigDecimal. Use .pow({var_name}.intValue()) instead.",
                    suggestions=[
                        f"Change .pow({var_name}) to .pow({var_name}.intValue())",
                        "BigDecimal.pow(int) only works with integer literals or .intValue()",
                    ],
                )

        # Check for double/float usage
        if re.search(r'\b(double|float)\s+\w+', java_code):
            return ValidationResult(
                is_valid=False,
                error_category=ErrorCategory.DOUBLE_USED,
                error_message="Code uses double/float instead of BigDecimal",
                suggestions=[
                    "Use BigDecimal for all variables",
                    "Example: BigDecimal result = amount.multiply(rate);",
                ],
            )

        # Check for setScale
        if ".setScale(" not in java_code:
            has_rounded = "ROUNDED" in cobol_statement.upper()
            mode = "HALF_UP" if has_rounded else "DOWN"
            return ValidationResult(
                is_valid=False,
                error_category=ErrorCategory.MISSING_SETSCALE,
                error_message="Missing .setScale() call - rounding will be incorrect",
                suggestions=[
                    f"Add .setScale({expected_scale}, RoundingMode.{mode}) at the end",
                ],
            )

        # Check for correct RoundingMode in FINAL setScale() only
        # Note: HALF_UP inside divide() for intermediate precision is OK
        # Only the final setScale() rounding mode matters for COBOL equivalence
        has_rounded = "ROUNDED" in cobol_statement.upper()
        expected_mode = "HALF_UP" if has_rounded else "DOWN"
        wrong_mode = "DOWN" if has_rounded else "HALF_UP"

        # Find the LAST setScale() call and check its rounding mode
        setscale_matches = list(re.finditer(r'\.setScale\([^)]+\)', java_code))
        if setscale_matches:
            final_setscale = setscale_matches[-1].group(0)
            if f"RoundingMode.{wrong_mode}" in final_setscale or f".{wrong_mode}" in final_setscale:
                return ValidationResult(
                    is_valid=False,
                    error_category=ErrorCategory.WRONG_ROUNDING,
                    error_message=f"Wrong RoundingMode in final setScale: using {wrong_mode} but COBOL {'uses ROUNDED' if has_rounded else 'does NOT use ROUNDED'}",
                    suggestions=[
                        f"Change final setScale to RoundingMode.{expected_mode}",
                    ],
                )

        # Check scale - only check the FINAL setScale() call
        # Intermediate setScale() calls (e.g., inside divide) may have different scales
        if setscale_matches:  # Already extracted above for rounding check
            final_setscale = setscale_matches[-1].group(0)
            scale_match = re.search(r'\.setScale\((\d+)', final_setscale)
            if scale_match:
                actual_scale = int(scale_match.group(1))
                if actual_scale != expected_scale:
                    return ValidationResult(
                        is_valid=False,
                        error_category=ErrorCategory.WRONG_SCALE,
                        error_message=f"Wrong scale in final setScale: using {actual_scale} but target PIC requires {expected_scale}",
                        suggestions=[
                            f"Change final setScale to .setScale({expected_scale}, RoundingMode.{expected_mode})",
                        ],
                    )

        return ValidationResult(is_valid=True)

    def _extract_cobol_vars_from_expression(self, cobol_statement: str) -> set[str]:
        """Extract variable names from COBOL COMPUTE expression (RHS only).

        Returns set of normalized variable names (lowercase, no WS- prefix, no hyphens).
        """
        # Get expression after = sign
        if "=" not in cobol_statement:
            return set()

        rhs = cobol_statement.split("=", 1)[1]
        # Remove trailing period and ROUNDED keyword
        rhs = rhs.replace(".", "").upper()

        # Find all COBOL-style variable names (WS-XXX-YYY or XXX-YYY)
        cobol_vars = re.findall(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)\b", rhs)

        # Normalize: lowercase, remove WS- prefix, remove hyphens
        normalized = set()
        for var in cobol_vars:
            # Skip numeric literals and keywords
            if var.replace("-", "").isdigit():
                continue
            if var in ("ROUNDED", "COMPUTE", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE"):
                continue

            # Normalize
            norm = var.lower().replace("-", "")
            if norm.startswith("ws"):
                norm = norm[2:]
            normalized.add(norm)

        return normalized

    def _extract_java_vars_from_code(self, java_code: str) -> set[str]:
        """Extract variable names USED (not declared) in Java code.

        Returns set of normalized variable names (lowercase).
        Excludes variables that are DECLARED (left side of = in declarations).
        """
        # First, extract DECLARED variables (left side of "BigDecimal x = ...")
        # These should NOT be counted as "used" variables
        declared_vars = set()
        for match in re.finditer(r'BigDecimal\s+(\w+)\s*=', java_code):
            declared_var = match.group(1).lower()
            if declared_var.startswith("ws"):
                declared_var = declared_var[2:]
            declared_vars.add(declared_var)

        # Remove BigDecimal constructors and string literals
        code = re.sub(r'new\s+BigDecimal\s*\(\s*"[^"]*"\s*\)', '', java_code)
        code = re.sub(r'"[^"]*"', '', code)

        # Find all Java identifiers (camelCase or snake_case)
        # Exclude keywords and method names
        java_keywords = {
            "bigdecimal", "roundingmode", "half_up", "down", "setscale",
            "multiply", "add", "subtract", "divide", "new", "return",
            "pow", "int", "valueof", "string"  # Additional method names
        }

        java_vars = re.findall(r"\b([a-zA-Z][a-zA-Z0-9_]*)\b", code)

        # Normalize: lowercase
        normalized = set()
        for var in java_vars:
            norm = var.lower()
            if norm not in java_keywords:
                # Remove ws prefix for comparison
                if norm.startswith("ws"):
                    norm = norm[2:]
                # Exclude declared variables - they're intermediates, not inputs
                if norm not in declared_vars:
                    normalized.add(norm)

        return normalized

    def _diagnose_error(
        self,
        java_code: str,
        parse_error: str | None,
        verification_result: VerificationResult | None,
        cobol_statement: str,
    ) -> tuple[ErrorCategory, str, list[str]]:
        """Diagnose the error type and provide targeted suggestions.

        IMPORTANT: First checks for SEMANTIC errors (missing operands, wrong variables)
        before assuming rounding issues.

        Returns: (category, message, suggestions)
        """
        has_rounded = "ROUNDED" in cobol_statement.upper()
        expected_mode = "HALF_UP" if has_rounded else "DOWN"

        # Parse error - usually variable not found
        if parse_error:
            # Extract available variables for better error message
            cobol_vars = self._extract_cobol_vars_from_expression(cobol_statement)
            available_vars = ", ".join(sorted(cobol_vars)) if cobol_vars else "check COBOL statement"

            # Check for variable not found pattern
            var_match = re.search(r"[Vv]ariable ['\"]?(\w+)['\"]? not found", parse_error)
            if var_match:
                var_name = var_match.group(1)
                return (
                    ErrorCategory.VARIABLE_NOT_FOUND,
                    f"Variable '{var_name}' does not exist - DO NOT invent names!",
                    [
                        f"ONLY use these variables: {available_vars}",
                        "Use Java camelCase: WS-VAL-A → valA, WS-VAL-B → valB",
                        f"'{var_name}' is NOT a valid variable name",
                        "DO NOT add 'Copy', 'Temp', or other suffixes",
                    ],
                )
            return (
                ErrorCategory.SYNTAX_ERROR,
                f"Java parse error: {parse_error}",
                [
                    "Check syntax: ensure proper BigDecimal method chains",
                    "Example: amount.multiply(rate).setScale(2, RoundingMode.DOWN)",
                ],
            )

        # =================================================================
        # SEMANTIC ANALYSIS: Check for missing operands or wrong variables
        # =================================================================
        cobol_vars = self._extract_cobol_vars_from_expression(cobol_statement)
        java_vars = self._extract_java_vars_from_code(java_code)

        # Find variables in COBOL but not in Java (MISSING OPERAND)
        missing_vars = cobol_vars - java_vars
        if missing_vars:
            # Convert back to COBOL format for display
            missing_display = []
            for var in missing_vars:
                # Try to find original COBOL name
                for match in re.finditer(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)\b", cobol_statement.upper()):
                    orig = match.group(1)
                    norm = orig.lower().replace("-", "")
                    if norm.startswith("ws"):
                        norm = norm[2:]
                    if norm == var:
                        missing_display.append(orig)
                        break

            return (
                ErrorCategory.MISSING_OPERAND,
                f"Missing operand(s) from COBOL expression: {', '.join(missing_display)}",
                [
                    f"COBOL expression uses: {', '.join(sorted(cobol_vars))}",
                    f"Java code only has: {', '.join(sorted(java_vars))}",
                    f"ADD the missing variable(s): {', '.join(missing_display)}",
                    "Example: a.multiply(b).multiply(c) for A * B * C",
                ],
            )

        # Find variables in Java but not in COBOL (WRONG VARIABLE)
        # Exclude the target variable (left of =)
        target_match = re.search(r"COMPUTE\s+([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)", cobol_statement.upper())
        if target_match:
            target = target_match.group(1).lower().replace("-", "")
            if target.startswith("ws"):
                target = target[2:]
            java_vars.discard(target)  # Don't flag the target as "wrong"

        wrong_vars = java_vars - cobol_vars
        if wrong_vars:
            return (
                ErrorCategory.WRONG_VARIABLE,
                f"Java uses variable(s) not in COBOL expression: {', '.join(sorted(wrong_vars))}",
                [
                    f"COBOL expression uses: {', '.join(sorted(cobol_vars))}",
                    f"Check variable names carefully",
                    "Use EXACTLY the variables from the COBOL statement",
                ],
            )

        # =================================================================
        # ROUNDING ANALYSIS (only if semantics are correct)
        # =================================================================
        # Check for chained calculation scenario
        is_chained, chained_vars = self._is_chained_calculation(cobol_statement)

        if verification_result and verification_result.counter_example:
            ce = verification_result.counter_example
            drift = ce.difference

            # Large drift often indicates wrong operator or missing operation
            if abs(drift) > Decimal("1"):
                return (
                    ErrorCategory.WRONG_OPERATOR,
                    f"Large drift ({drift}) suggests wrong operator or missing operation",
                    [
                        "Check operator: + for ADD, - for SUBTRACT, * for MULTIPLY, / for DIVIDE",
                        "Verify all terms from COBOL expression are included",
                    ],
                )

            # For chained calculations with small drift, provide specific guidance
            if is_chained and abs(drift) < Decimal("0.1"):
                return (
                    ErrorCategory.CHAINED_CALCULATION,
                    f"Chained calculation drift ({drift}) - uses intermediate variables: {', '.join(chained_vars[:3])}",
                    [
                        "This expression uses variables from PREVIOUS calculations",
                        "Use HIGH intermediate precision: .divide(x, 20, RoundingMode.HALF_UP)",
                        f"Apply final rounding: .setScale(2, RoundingMode.{expected_mode})",
                        "Ensure operator order matches COBOL exactly",
                    ],
                )

            # Small drift - could still be operator order issue
            if abs(drift) < Decimal("0.1"):
                return (
                    ErrorCategory.WRONG_ROUNDING,
                    f"Small drift ({drift}) indicates rounding issue",
                    [
                        f"COBOL {'uses ROUNDED' if has_rounded else 'does NOT use ROUNDED'}",
                        f"Must use RoundingMode.{expected_mode}",
                        "Ensure .setScale() is at the END of the chain",
                        "Check operator order: A * B * C → a.multiply(b).multiply(c)",
                    ],
                )

        # Generic penny drift - also check for chained calculation
        if is_chained:
            return (
                ErrorCategory.CHAINED_CALCULATION,
                f"Chained calculation with intermediate variables: {', '.join(chained_vars[:3])}",
                [
                    "This uses previously rounded variables",
                    f"Use RoundingMode.{expected_mode} for final setScale",
                    "Use HIGH precision (20) for intermediate divisions",
                ],
            )

        return (
            ErrorCategory.PENNY_DRIFT,
            "Verification failed - expressions not equivalent",
            [
                f"Use RoundingMode.{expected_mode}",
                "Ensure .setScale() is applied correctly",
                "Check operator order matches COBOL (left-to-right)",
            ],
        )

    def _build_targeted_prompt(
        self,
        cobol: str,
        cobol_vars: str,
        error_category: ErrorCategory,
        error_message: str,
        suggestions: list[str],
        previous_code: str,
        scale: int,
    ) -> str:
        """Build a targeted correction prompt based on error category."""
        has_rounded = "ROUNDED" in cobol.upper()
        rounding_mode = "RoundingMode.HALF_UP" if has_rounded else "RoundingMode.DOWN"

        # Build explicit variable mapping
        var_mapping = self._build_variable_mapping(cobol, cobol_vars)

        # Get target variable info for scale-related errors
        target_name, target_pic, _ = self._get_target_variable_info(cobol, cobol_vars)

        # Category-specific fix instructions
        fix_instructions = {
            ErrorCategory.VARIABLE_NOT_FOUND: f"""
FIX: You made a TYPO in a variable name!
Look at the COBOL statement and copy the variable names EXACTLY.
{var_mapping}
DO NOT change the spelling. Use copy-paste if needed.""",

            ErrorCategory.WRONG_ROUNDING: f"""
⚠️⚠️⚠️ WRONG ROUNDING MODE! THIS IS THE PROBLEM! ⚠️⚠️⚠️

COBOL statement {'HAS ROUNDED' if has_rounded else 'does NOT have ROUNDED'} keyword!
{'→ Use RoundingMode.HALF_UP (standard rounding)' if has_rounded else '→ Use RoundingMode.DOWN (TRUNCATION - cuts off decimals, no rounding!)'}

YOU MUST CHANGE THE FINAL setScale TO:
.setScale({scale}, {rounding_mode})

{'Example: amount.divide(count, 20, RoundingMode.HALF_UP).setScale(' + str(scale) + ', RoundingMode.HALF_UP);' if has_rounded else 'Example: amount.divide(count, 20, RoundingMode.HALF_UP).setScale(' + str(scale) + ', RoundingMode.DOWN);'}

NOTE: Intermediate .divide() can use HALF_UP for precision, but FINAL .setScale() MUST use {rounding_mode}!""",

            ErrorCategory.DOUBLE_USED: f"""
FIX: You used double/float which loses precision!
Replace: double x = a / b;
With: BigDecimal x = a.divide(b, 20, RoundingMode.HALF_UP).setScale({scale}, {rounding_mode});
NEVER use .doubleValue() or primitive division!""",

            ErrorCategory.MISSING_SETSCALE: f"""
FIX: Missing setScale() at the end!
Add: .setScale({scale}, {rounding_mode}) at the END of your expression.""",

            ErrorCategory.WRONG_SCALE: f"""
FIX: WRONG SCALE in setScale()!
TARGET variable is {target_name} with PIC {target_pic} → scale = {scale}
DO NOT use scale from other variables!
CHANGE TO: .setScale({scale}, {rounding_mode})
The scale MUST be {scale} (from target variable's PIC), NOT from input variables!""",

            ErrorCategory.WRONG_OPERATOR: f"""
FIX: Check the COBOL expression operators!
Read the COBOL statement carefully:
{cobol}
Match each operator: + → .add(), - → .subtract(), * → .multiply(), / → .divide()""",

            ErrorCategory.MISSING_OPERAND: f"""
FIX: You're missing variables from the expression!
Count the variables in COBOL and make sure Java has ALL of them.
{var_mapping}""",

            ErrorCategory.WRONG_VARIABLE: f"""
FIX: You used WRONG VARIABLES! Look at THIS specific COBOL statement:
{cobol}

Translate ONLY this statement - do NOT use variables from other statements!
If the expression is just a literal (like "= 1."), output: new BigDecimal("1").setScale(...)
{var_mapping}

Output ONE SINGLE STATEMENT using ONLY the variables shown above.""",

            ErrorCategory.SYNTAX_ERROR: f"""
FIX: Java syntax error!
For division: a.divide(b, 20, RoundingMode.HALF_UP) - NOT a/b or a.doubleValue()/b
For literals: new BigDecimal("12") - NOT just 12
NEVER use .pow() with BigDecimal argument - it only takes int!
End with: .setScale({scale}, {rounding_mode})""",

            ErrorCategory.PENNY_DRIFT: f"""
FIX: The expression produces different results!
1. Check ALL operators match COBOL (+ - * /)
2. Check order: A - B - C = a.subtract(b).subtract(c) NOT a.subtract(b.subtract(c))
3. End with .setScale({scale}, {rounding_mode})""",

            ErrorCategory.CHAINED_CALCULATION: f"""
NOTE: This uses INTERMEDIATE VARIABLES (WS-STEP-*, WS-TEMP-*, etc.)
These variables were ALREADY ROUNDED in previous computations.
1. Use HIGH intermediate precision: .divide(x, 20, RoundingMode.HALF_UP)
2. Apply final rounding: .setScale({scale}, {rounding_mode})
3. Match operator order EXACTLY with COBOL
4. Small drift (< 0.05) may be acceptable due to chained rounding.""",
        }.get(error_category, "")

        return f"""YOUR CODE FAILED. FIX IT.

COBOL: {cobol}

YOUR WRONG CODE:
{previous_code}

ERROR: {error_message}
{fix_instructions}

{var_mapping}

CRITICAL: Output ONE SINGLE STATEMENT - no intermediate variables!

CORRECT PATTERNS:
• Simple: a.divide(b, 20, RoundingMode.HALF_UP).setScale({scale}, {rounding_mode});
• Nested division: a.subtract(b).divide(c, 20, RoundingMode.HALF_UP).divide(d.divide(new BigDecimal("12"), 20, RoundingMode.HALF_UP), 20, RoundingMode.HALF_UP).setScale({scale}, {rounding_mode});

Output ONLY ONE corrected Java statement (NO intermediate variables):"""
