"""
Core type definitions for the Intermediate Representation.

These enums define the fundamental building blocks for representing
arithmetic operations across different numeric type systems.
"""

from enum import Enum


class NumericType(str, Enum):
    """
    Numeric type system for representing values.

    DECIMAL: Exact rational arithmetic (COBOL COMP-3, Java BigDecimal)
    FLOAT64: IEEE 754 double precision (Java double)
    FLOAT32: IEEE 754 single precision (Java float)
    INTEGER: Arbitrary precision integer
    """

    DECIMAL = "decimal"
    FLOAT64 = "float64"
    FLOAT32 = "float32"
    INTEGER = "integer"


class BinaryOperator(str, Enum):
    """Binary arithmetic operators."""

    ADD = "+"
    SUB = "-"
    MUL = "*"
    DIV = "/"
    MOD = "%"
    POWER = "**"


class UnaryOperator(str, Enum):
    """Unary arithmetic operators."""

    NEG = "-"
    ABS = "abs"


class RoundingMode(str, Enum):
    """
    Rounding modes for precision control.

    HALF_UP: Round towards nearest, ties go away from zero (COBOL ROUNDED default)
    HALF_EVEN: Banker's rounding, ties go to nearest even
    HALF_CEILING: Ties go towards positive infinity (Java Math.round). Not a java.math.RoundingMode
    DOWN: Truncation towards zero (Java integer cast)
    UP: Round away from zero
    FLOOR: Round towards negative infinity
    CEILING: Round towards positive infinity
    """

    HALF_UP = "half_up"
    HALF_EVEN = "half_even"
    HALF_CEILING = "half_ceiling"
    DOWN = "down"
    UP = "up"
    FLOOR = "floor"
    CEILING = "ceiling"
