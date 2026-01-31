"""Error diagnoser that orchestrates diagnostic strategies.

The ErrorDiagnoser uses the Strategy pattern to diagnose translation
errors. Each strategy handles a specific type of error, and the
diagnoser tries them in order until one matches.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from verify_cbl.agent.diagnostics.base import (
    DiagnosticContext,
    DiagnosticResult,
    DiagnosticStrategy,
    extract_cobol_vars_from_expression,
    extract_java_vars_from_code,
)
from verify_cbl.agent.diagnostics.strategies import (
    ChainedCalculationDiagnoser,
    LargeDriftDiagnoser,
    MissingOperandDiagnoser,
    ParseErrorDiagnoser,
    PennyDriftDiagnoser,
    SmallDriftDiagnoser,
    WrongVariableDiagnoser,
)

if TYPE_CHECKING:
    from verify_cbl.agent.errors import ErrorCategory
    from verify_cbl.reporting import VerificationResult


class ErrorDiagnoser:
    """Orchestrates error diagnosis using strategy pattern.

    Strategies are tried in order:
    1. ParseErrorDiagnoser - Handles syntax/variable errors
    2. MissingOperandDiagnoser - Variables in COBOL but not Java
    3. WrongVariableDiagnoser - Variables in Java but not COBOL
    4. LargeDriftDiagnoser - Large drift (wrong operator)
    5. ChainedCalculationDiagnoser - Chained calculation issues
    6. SmallDriftDiagnoser - Small drift (rounding issues)
    7. PennyDriftDiagnoser - Fallback for any other drift

    This order ensures semantic errors (missing operands, wrong variables)
    are caught before assuming rounding issues.
    """

    def __init__(self, strategies: list[DiagnosticStrategy] | None = None) -> None:
        """Initialize the diagnoser with strategies.

        Args:
            strategies: Custom strategies to use. If None, uses default order.
        """
        self.strategies = strategies or self._default_strategies()

    def _default_strategies(self) -> list[DiagnosticStrategy]:
        """Return the default strategy order."""
        return [
            ParseErrorDiagnoser(),
            MissingOperandDiagnoser(),
            WrongVariableDiagnoser(),
            LargeDriftDiagnoser(),
            ChainedCalculationDiagnoser(),
            SmallDriftDiagnoser(),
            PennyDriftDiagnoser(),  # Fallback
        ]

    def diagnose(
        self,
        java_code: str,
        cobol_statement: str,
        parse_error: str | None = None,
        verification_result: "VerificationResult | None" = None,
        is_chained: bool = False,
        chained_vars: list[str] | None = None,
    ) -> DiagnosticResult:
        """Diagnose a translation error.

        Args:
            java_code: The generated Java code.
            cobol_statement: The original COBOL statement.
            parse_error: Parse error message, if any.
            verification_result: Verification result, if any.
            is_chained: Whether this is a chained calculation.
            chained_vars: Names of intermediate variables.

        Returns:
            DiagnosticResult with category, message, and suggestions.
        """
        # Build context
        ctx = self._build_context(
            java_code=java_code,
            cobol_statement=cobol_statement,
            parse_error=parse_error,
            verification_result=verification_result,
            is_chained=is_chained,
            chained_vars=chained_vars or [],
        )

        # Try each strategy in order
        for strategy in self.strategies:
            if strategy.can_diagnose(ctx):
                return strategy.diagnose(ctx)

        # Should never reach here (PennyDriftDiagnoser is fallback)
        return PennyDriftDiagnoser().diagnose(ctx)

    def diagnose_from_context(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose using a pre-built context.

        Args:
            ctx: The diagnostic context.

        Returns:
            DiagnosticResult with category, message, and suggestions.
        """
        for strategy in self.strategies:
            if strategy.can_diagnose(ctx):
                return strategy.diagnose(ctx)

        return PennyDriftDiagnoser().diagnose(ctx)

    def _build_context(
        self,
        java_code: str,
        cobol_statement: str,
        parse_error: str | None,
        verification_result: "VerificationResult | None",
        is_chained: bool,
        chained_vars: list[str],
    ) -> DiagnosticContext:
        """Build a DiagnosticContext from raw inputs.

        Args:
            java_code: The generated Java code.
            cobol_statement: The original COBOL statement.
            parse_error: Parse error message, if any.
            verification_result: Verification result, if any.
            is_chained: Whether this is a chained calculation.
            chained_vars: Names of intermediate variables.

        Returns:
            A fully populated DiagnosticContext.
        """
        cobol_vars = extract_cobol_vars_from_expression(cobol_statement)
        java_vars = extract_java_vars_from_code(java_code)
        has_rounded = "ROUNDED" in cobol_statement.upper()

        return DiagnosticContext(
            java_code=java_code,
            cobol_statement=cobol_statement,
            parse_error=parse_error,
            verification_result=verification_result,
            cobol_vars=cobol_vars,
            java_vars=java_vars,
            has_rounded=has_rounded,
            is_chained=is_chained,
            chained_vars=chained_vars,
        )

    def diagnose_tuple(
        self,
        java_code: str,
        cobol_statement: str,
        parse_error: str | None = None,
        verification_result: "VerificationResult | None" = None,
        is_chained: bool = False,
        chained_vars: list[str] | None = None,
    ) -> tuple["ErrorCategory", str, list[str]]:
        """Diagnose and return as tuple for backwards compatibility.

        Args:
            java_code: The generated Java code.
            cobol_statement: The original COBOL statement.
            parse_error: Parse error message, if any.
            verification_result: Verification result, if any.
            is_chained: Whether this is a chained calculation.
            chained_vars: Names of intermediate variables.

        Returns:
            Tuple of (category, message, suggestions).
        """
        result = self.diagnose(
            java_code=java_code,
            cobol_statement=cobol_statement,
            parse_error=parse_error,
            verification_result=verification_result,
            is_chained=is_chained,
            chained_vars=chained_vars,
        )
        return result.as_tuple()
