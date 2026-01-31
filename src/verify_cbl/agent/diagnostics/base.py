"""Base types for error diagnosis.

This module defines the core abstractions for the diagnostic system:
- DiagnosticContext: All information needed to diagnose an error
- DiagnosticResult: The diagnosis output
- DiagnosticStrategy: Protocol for strategy implementations
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol, runtime_checkable

if TYPE_CHECKING:
    from verify_cbl.agent.errors import ErrorCategory
    from verify_cbl.reporting import VerificationResult


@dataclass
class DiagnosticContext:
    """Context for error diagnosis.

    Contains all information needed to diagnose a translation error.
    """

    java_code: str
    """The generated Java code that failed verification."""

    cobol_statement: str
    """The original COBOL statement being translated."""

    parse_error: str | None = None
    """Parse error message, if parsing failed."""

    verification_result: "VerificationResult | None" = None
    """Verification result with counter-example, if verification ran."""

    cobol_vars: set[str] = field(default_factory=set)
    """Variable names extracted from COBOL expression (normalized)."""

    java_vars: set[str] = field(default_factory=set)
    """Variable names extracted from Java code (normalized)."""

    has_rounded: bool = False
    """Whether COBOL statement uses ROUNDED keyword."""

    is_chained: bool = False
    """Whether this is a chained calculation with intermediate variables."""

    chained_vars: list[str] = field(default_factory=list)
    """Names of intermediate variables in chained calculation."""

    @property
    def expected_rounding_mode(self) -> str:
        """Expected Java rounding mode based on COBOL ROUNDED keyword."""
        return "HALF_UP" if self.has_rounded else "DOWN"

    @property
    def drift(self) -> Decimal | None:
        """The numerical drift from verification, if available."""
        if self.verification_result and self.verification_result.counter_example:
            return self.verification_result.counter_example.difference
        return None

    @property
    def missing_vars(self) -> set[str]:
        """Variables in COBOL but not in Java (missing operands)."""
        return self.cobol_vars - self.java_vars

    @property
    def extra_vars(self) -> set[str]:
        """Variables in Java but not in COBOL (wrong variables)."""
        return self.java_vars - self.cobol_vars


@dataclass
class DiagnosticResult:
    """Result of error diagnosis.

    Contains the error category, human-readable message, and
    targeted suggestions for fixing the error.
    """

    category: "ErrorCategory"
    """The diagnosed error category."""

    message: str
    """Human-readable error message."""

    suggestions: list[str] = field(default_factory=list)
    """List of actionable suggestions for fixing the error."""

    def as_tuple(self) -> tuple["ErrorCategory", str, list[str]]:
        """Convert to tuple format for backwards compatibility."""
        return (self.category, self.message, self.suggestions)


@runtime_checkable
class DiagnosticStrategy(Protocol):
    """Protocol for error diagnosis strategies.

    Each strategy handles a specific type of error and provides
    targeted diagnosis and suggestions.
    """

    def can_diagnose(self, ctx: DiagnosticContext) -> bool:
        """Check if this strategy can diagnose the given context.

        Args:
            ctx: The diagnostic context.

        Returns:
            True if this strategy should handle the diagnosis.
        """
        ...

    def diagnose(self, ctx: DiagnosticContext) -> DiagnosticResult:
        """Diagnose the error and provide suggestions.

        Args:
            ctx: The diagnostic context.

        Returns:
            The diagnosis result with category, message, and suggestions.
        """
        ...


def extract_cobol_vars_from_expression(cobol_statement: str) -> set[str]:
    """Extract variable names from COBOL expression.

    Normalizes to lowercase without hyphens for comparison.
    Excludes the target variable (left of =).

    Args:
        cobol_statement: The COBOL COMPUTE statement.

    Returns:
        Set of normalized variable names.
    """
    # Get expression part (after = and before .)
    eq_pos = cobol_statement.find("=")
    if eq_pos == -1:
        return set()

    expression = cobol_statement[eq_pos + 1 :]

    # Find all COBOL variable patterns (WS-*, alphanumeric with hyphens)
    pattern = r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)\b"
    matches = re.findall(pattern, expression.upper())

    # Normalize: remove WS- prefix, convert to lowercase, remove hyphens
    normalized = set()

    # COBOL keywords and intrinsic functions to exclude
    cobol_keywords = {
        # Statement keywords
        "rounded", "compute", "to", "from", "by", "giving",
        # Control flow
        "if", "then", "else", "endif", "perform", "varying", "until",
        # Boolean operators
        "and", "or", "not", "greater", "less", "equal", "than",
        # FUNCTION keyword and intrinsic function names
        "function", "numval", "numvalc", "abs", "integer", "annuity",
        "presentvalue", "length", "mod", "sqrt", "max", "min",
        "sum", "mean", "median", "variance", "random", "current",
        "date", "time", "when", "compiled",
        # Array subscript keywords
        "all",
    }

    for var in matches:
        norm = var.lower().replace("-", "")
        if norm.startswith("ws"):
            norm = norm[2:]
        # Exclude COBOL keywords and function names
        if norm not in cobol_keywords:
            normalized.add(norm)

    return normalized


def extract_java_vars_from_code(java_code: str) -> set[str]:
    """Extract variable names from Java code.

    Args:
        java_code: The Java code.

    Returns:
        Set of variable names (camelCase).
    """
    # Match Java identifiers (camelCase or snake_case)
    pattern = r"\b([a-z][a-zA-Z0-9_]*)\b"
    matches = re.findall(pattern, java_code)

    # Exclude common Java keywords and BigDecimal methods
    keywords = {
        "new",
        "bigdecimal",
        "roundingmode",
        "setscale",
        "add",
        "subtract",
        "multiply",
        "divide",
        "pow",
        "intvalue",
        "valueof",
        "string",
        "int",
        "double",
        "float",
        "long",
        "one",
        "zero",
        "ten",
        "half",
        "up",
        "down",
    }

    return {m.lower() for m in matches if m.lower() not in keywords}


def find_original_cobol_name(normalized: str, cobol_statement: str) -> str | None:
    """Find the original COBOL variable name from a normalized form.

    Args:
        normalized: Normalized variable name (lowercase, no hyphens).
        cobol_statement: Original COBOL statement.

    Returns:
        Original COBOL name or None if not found.
    """
    for match in re.finditer(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)\b", cobol_statement.upper()):
        orig = match.group(1)
        norm = orig.lower().replace("-", "")
        if norm.startswith("ws"):
            norm = norm[2:]
        if norm == normalized:
            return orig
    return None
