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

from verify_cbl.agent.errors import ErrorCategory
from verify_cbl.agent.diagnostics import ErrorDiagnoser
from verify_cbl.agent.providers import LLMProvider, RuleWriter
from verify_cbl.agent.results import TranslationAttempt, TranslationResult
from verify_cbl.agent.state import AgentState
from verify_cbl.exact import GNUCOBOL, UNREAD, Limits, check_statement, fields_from
from verify_cbl.exact.cobol import names_of, read_statement
from verify_cbl.parsers import BigDecimalSimplifier
from verify_cbl.reporting import VerificationMethod, VerificationResult
from verify_cbl.utils.naming import cobol_to_java_name as _cobol_to_java
from verify_cbl.utils.pic_utils import get_target_scale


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


def _listed(inputs: dict[str, Decimal]) -> str:
    return ", ".join(f"{name} = {value:f}" for name, value in inputs.items())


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
        fuzzing_iterations: int = 10_000,
        verbose: bool = True,
        dialect: str = GNUCOBOL,
    ) -> None:
        """Initialize the migration agent.

        Args:
            llm: LLM provider for code generation. If None, a fixed rule writes the line.
            max_attempts: Maximum self-correction attempts before giving up.
            z3_timeout_ms: Z3 timeout for formal verification.
            fuzzing_iterations: How many inputs to try before looking for a proof.
            verbose: If True, print progress messages.
            dialect: The rules for a COBOL result in the middle, as in `check_statement`.
        """
        self.llm = llm or RuleWriter()
        self.max_attempts = max_attempts
        self.z3_timeout_ms = z3_timeout_ms
        self.fuzzing_iterations = fuzzing_iterations
        self.verbose = verbose

        self.dialect = dialect
        self._limits = Limits(tries=fuzzing_iterations, solver_seconds=z3_timeout_ms / 1000)
        self._simplifier = BigDecimalSimplifier()
        self._diagnoser = ErrorDiagnoser()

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
        try:
            expected_vars = sorted(names_of(read_statement(cobol_statement)))
            fields_from(cobol_vars)
        except UNREAD as e:
            return TranslationResult(
                success=False,
                java_code=None,
                attempts=[],
                total_attempts=0,
                error_message=f"Failed to parse COBOL: {e}",
            )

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

            overflow_warning: str | None = None
            try:
                check = check_statement(
                    cobol_statement, java_code, cobol_vars, dialect=self.dialect, limits=self._limits
                )
                verification_result = check.result(assume_fits=True)
                if check.only_tried:
                    verification_result = VerificationResult.equivalent(
                        time_ms=verification_result.verification_time_ms,
                        stats=verification_result.z3_statistics,
                        method=VerificationMethod.FUZZING,
                        fuzzing_iterations=check.verdict.tried,
                    )
                attempt.verification_result = verification_result
                example = verification_result.counter_example
                if example is not None and example.output_b is None:
                    parse_error = f"Java throws an ArithmeticException for {_listed(example.inputs)}"
                if check.overflow is not None and check.overflow.inputs is not None:
                    too_long = check.result().counter_example
                    assert too_long is not None
                    overflow_warning = (
                        f"OVERFLOW RISK: the result can be too long for {check.target}. "
                        f"For {_listed(too_long.inputs)} COBOL drops the first digits and keeps "
                        f"{too_long.output_a:f}, Java gives {too_long.output_b}"
                    )
            except UNREAD as e:
                parse_error = str(e)
                self._notify("error", {"attempt": attempt_num, "error": str(e)})

            # =================================================================
            # SUCCESS CHECK
            # =================================================================
            if verification_result and verification_result.is_equivalent:
                if overflow_warning:
                    self._notify("overflow_warning", {"warning": overflow_warning})

                self._state = AgentState.SUCCESS
                self._notify(
                    "success",
                    {
                        "attempt": attempt_num,
                        "code": java_code,
                        "method": verification_result.method.value,
                    },
                )
                attempts.append(attempt)

                return TranslationResult(
                    success=True,
                    java_code=java_code,
                    attempts=attempts,
                    total_attempts=attempt_num,
                    final_method=verification_result.method,
                    overflow_warning=overflow_warning,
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
        that have already been rounded. It only shapes the advice given to the model: a
        difference in such a line is a difference.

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

    def _clean_llm_output(self, output: str) -> str:
        """Clean up LLM output to extract only the Java code.

        Delegates to BigDecimalSimplifier.

        LLMs sometimes include:
        - COBOL statements echoed back
        - Arrow symbols (→) separating COBOL from Java
        - Markdown code blocks
        - Explanatory text

        This function extracts just the Java BigDecimal statement.
        """
        return self._simplifier.clean_llm_output(output)

    def _fix_pow_with_variable(self, java_code: str, cobol_vars: str) -> str:
        """Fix .pow(variable) patterns - BigDecimal.pow() only takes int.

        Delegates to BigDecimalSimplifier.

        For integer COBOL variables (PIC 9(n) without V), converts:
        - .pow(years) → .pow(years.intValue())
        - .pow(wsYears) → .pow(wsYears.intValue())

        This is a common LLM mistake when translating COBOL exponentiation.
        """
        # Note: cobol_vars is kept for API compatibility but not used
        return self._simplifier.fix_pow_with_variable(java_code)

    def _cobol_to_java_name(self, cobol_name: str) -> str:
        """Convert COBOL name to Java camelCase.

        Delegates to the centralized utility function.
        """
        return _cobol_to_java(cobol_name)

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
        if setscale_matches and not re.search(r'ROUNDED\s+MODE', cobol_statement, re.IGNORECASE):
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

        Delegates to ErrorDiagnoser with Strategy pattern.

        IMPORTANT: First checks for SEMANTIC errors (missing operands, wrong variables)
        before assuming rounding issues.

        Returns: (category, message, suggestions)
        """
        # Check for chained calculation scenario
        is_chained, chained_vars = self._is_chained_calculation(cobol_statement)

        return self._diagnoser.diagnose_tuple(
            java_code=java_code,
            cobol_statement=cobol_statement,
            parse_error=parse_error,
            verification_result=verification_result,
            is_chained=is_chained,
            chained_vars=chained_vars,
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
4. Round once, at the end: a difference of one cent is still a difference.""",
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
