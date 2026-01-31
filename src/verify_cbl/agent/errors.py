"""Error categories for the migration agent.

This module defines the error categories used for targeted self-correction
during COBOL to Java translation.
"""

from enum import Enum, auto


class ErrorCategory(Enum):
    """Categories of errors for targeted self-correction."""

    SYNTAX_ERROR = auto()
    """Java code doesn't parse."""

    VARIABLE_NOT_FOUND = auto()
    """Unknown variable name."""

    WRONG_ROUNDING = auto()
    """Wrong RoundingMode."""

    WRONG_SCALE = auto()
    """Wrong decimal scale."""

    WRONG_OPERATOR = auto()
    """Wrong arithmetic operation."""

    PENNY_DRIFT = auto()
    """Generic drift (unknown cause)."""

    DOUBLE_USED = auto()
    """Used double/float instead of BigDecimal."""

    MISSING_SETSCALE = auto()
    """No setScale() call."""

    MISSING_OPERAND = auto()
    """LLM missed an operand from COBOL expression."""

    WRONG_VARIABLE = auto()
    """LLM used wrong variable name."""

    CHAINED_CALCULATION = auto()
    """Chained rounding with intermediate variables (drift < 0.05 accepted)."""
