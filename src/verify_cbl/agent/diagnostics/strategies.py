"""Diagnostic strategy implementations.

Each strategy handles a specific type of translation error and provides
targeted suggestions for the LLM to correct the code.
"""

from __future__ import annotations

import re
from decimal import Decimal

from verify_cbl.agent.diagnostics.base import (
    DiagnosticContext,
    DiagnosticResult,
    find_original_cobol_name,
)
from verify_cbl.agent.errors import ErrorCategory


class ParseErrorDiagnoser:
    """Diagnoses parse errors (syntax errors, variable not found)."""

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if there's a parse error to diagnose."""
        return ctx.parse_error is not None

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose parse error and provide suggestions."""
        assert ctx.parse_error is not None

        # Check for "variable not found" pattern
        var_match = re.search(r"[Vv]ariable ['\"]?(\w+)['\"]? not found", ctx.parse_error)

        if var_match:
            var_name = var_match.group(1)
            available_vars = ", ".join(sorted(ctx.cobol_vars)) if ctx.cobol_vars else "check COBOL statement"

            return DiagnosticResult(
                category=ErrorCategory.VARIABLE_NOT_FOUND,
                message=f"Variable '{var_name}' does not exist - DO NOT invent names!",
                suggestions=[
                    f"ONLY use these variables: {available_vars}",
                    "Use Java camelCase: WS-VAL-A → valA, WS-VAL-B → valB",
                    f"'{var_name}' is NOT a valid variable name",
                    "DO NOT add 'Copy', 'Temp', or other suffixes",
                ],
            )

        # Generic syntax error
        return DiagnosticResult(
            category=ErrorCategory.SYNTAX_ERROR,
            message=f"Java parse error: {ctx.parse_error}",
            suggestions=[
                "Check syntax: ensure proper BigDecimal method chains",
                "Example: amount.multiply(rate).setScale(2, RoundingMode.DOWN)",
            ],
        )


class MissingOperandDiagnoser:
    """Diagnoses missing operands (variables in COBOL but not in Java)."""

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if there are missing operands."""
        return len(ctx.missing_vars) > 0 and ctx.parse_error is None

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose missing operands and provide suggestions."""
        # Find original COBOL names for display
        missing_display = []
        for var in ctx.missing_vars:
            orig = find_original_cobol_name(var, ctx.cobol_statement)
            if orig:
                missing_display.append(orig)
            else:
                missing_display.append(var.upper())

        return DiagnosticResult(
            category=ErrorCategory.MISSING_OPERAND,
            message=f"Missing operand(s) from COBOL expression: {', '.join(missing_display)}",
            suggestions=[
                f"COBOL expression uses: {', '.join(sorted(ctx.cobol_vars))}",
                f"Java code only has: {', '.join(sorted(ctx.java_vars))}",
                f"ADD the missing variable(s): {', '.join(missing_display)}",
                "Example: a.multiply(b).multiply(c) for A * B * C",
            ],
        )


class WrongVariableDiagnoser:
    """Diagnoses wrong variables (variables in Java but not in COBOL)."""

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if there are wrong variables (excluding target variable)."""
        if ctx.parse_error is not None:
            return False
        if len(ctx.missing_vars) > 0:
            return False  # Missing operand has higher priority

        # Get target variable to exclude
        extra = ctx.extra_vars.copy()
        target_match = re.search(r"COMPUTE\s+([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)", ctx.cobol_statement.upper())
        if target_match:
            target = target_match.group(1).lower().replace("-", "")
            if target.startswith("ws"):
                target = target[2:]
            extra.discard(target)

        return len(extra) > 0

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose wrong variables and provide suggestions."""
        # Get target variable to exclude
        extra = ctx.extra_vars.copy()
        target_match = re.search(r"COMPUTE\s+([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)", ctx.cobol_statement.upper())
        if target_match:
            target = target_match.group(1).lower().replace("-", "")
            if target.startswith("ws"):
                target = target[2:]
            extra.discard(target)

        return DiagnosticResult(
            category=ErrorCategory.WRONG_VARIABLE,
            message=f"Java uses variable(s) not in COBOL expression: {', '.join(sorted(extra))}",
            suggestions=[
                f"COBOL expression uses: {', '.join(sorted(ctx.cobol_vars))}",
                "Check variable names carefully",
                "Use EXACTLY the variables from the COBOL statement",
            ],
        )


class LargeDriftDiagnoser:
    """Diagnoses large drift (> 1.0), indicating wrong operator."""

    THRESHOLD = Decimal("1")

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if drift is large (> 1.0)."""
        if ctx.parse_error is not None:
            return False
        if ctx.drift is None:
            return False
        return abs(ctx.drift) > self.THRESHOLD

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose large drift and provide suggestions."""
        assert ctx.drift is not None

        return DiagnosticResult(
            category=ErrorCategory.WRONG_OPERATOR,
            message=f"Large drift ({ctx.drift}) suggests wrong operator or missing operation",
            suggestions=[
                "Check operator: + for ADD, - for SUBTRACT, * for MULTIPLY, / for DIVIDE",
                "Verify all terms from COBOL expression are included",
            ],
        )


class ChainedCalculationDiagnoser:
    """Diagnoses chained calculation issues with intermediate variables."""

    THRESHOLD = Decimal("0.1")

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if this is a chained calculation with small drift."""
        if ctx.parse_error is not None:
            return False
        if not ctx.is_chained:
            return False
        # Either no drift, or small drift
        if ctx.drift is None:
            return True
        return abs(ctx.drift) < self.THRESHOLD

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose chained calculation and provide suggestions."""
        chained_display = ", ".join(ctx.chained_vars[:3]) if ctx.chained_vars else "intermediate variables"

        if ctx.drift is not None:
            message = f"Chained calculation drift ({ctx.drift}) - uses intermediate variables: {chained_display}"
        else:
            message = f"Chained calculation with intermediate variables: {chained_display}"

        return DiagnosticResult(
            category=ErrorCategory.CHAINED_CALCULATION,
            message=message,
            suggestions=[
                "This expression uses variables from PREVIOUS calculations",
                "Use HIGH intermediate precision: .divide(x, 20, RoundingMode.HALF_UP)",
                f"Apply final rounding: .setScale(2, RoundingMode.{ctx.expected_rounding_mode})",
                "Ensure operator order matches COBOL exactly",
            ],
        )


class SmallDriftDiagnoser:
    """Diagnoses small drift (< 0.1), indicating rounding issues."""

    THRESHOLD = Decimal("0.1")

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if drift is small (< 0.1) and not a chained calculation."""
        if ctx.parse_error is not None:
            return False
        if ctx.is_chained:
            return False  # ChainedCalculationDiagnoser handles this
        if ctx.drift is None:
            return False
        return abs(ctx.drift) < self.THRESHOLD

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose small drift and provide suggestions."""
        assert ctx.drift is not None

        return DiagnosticResult(
            category=ErrorCategory.WRONG_ROUNDING,
            message=f"Small drift ({ctx.drift}) indicates rounding issue",
            suggestions=[
                f"COBOL {'uses ROUNDED' if ctx.has_rounded else 'does NOT use ROUNDED'}",
                f"Must use RoundingMode.{ctx.expected_rounding_mode}",
                "Ensure .setScale() is at the END of the chain",
                "Check operator order: A * B * C → a.multiply(b).multiply(c)",
            ],
        )


class PennyDriftDiagnoser:
    """Fallback diagnoser for generic drift issues."""

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Always returns True as fallback."""
        return ctx.parse_error is None

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Provide generic drift suggestions."""
        return DiagnosticResult(
            category=ErrorCategory.PENNY_DRIFT,
            message="Verification failed - expressions not equivalent",
            suggestions=[
                f"Use RoundingMode.{ctx.expected_rounding_mode}",
                "Ensure .setScale() is applied correctly",
                "Check operator order matches COBOL (left-to-right)",
            ],
        )
