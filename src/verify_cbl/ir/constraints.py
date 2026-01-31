"""
Constraint definitions for variable bounds and precision.

Constraints define the valid domain for symbolic variables,
corresponding to COBOL PIC clauses and business rules.
"""

from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict


class Constraint(BaseModel, ABC):
    """Base class for all constraints on symbolic variables."""

    model_config = ConfigDict(frozen=True)

    @abstractmethod
    def describe(self) -> str:
        """Human-readable description of the constraint."""
        ...


class RangeConstraint(Constraint):
    """
    Constrains a variable to a numeric range [min_value, max_value].

    Optionally constrains to discrete decimal steps via decimal_places.
    For COBOL PIC 9(5)V99, use decimal_places=2 to ensure values like
    0.01, 0.02, etc. (not 0.013636...).

    Example: RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("999999.99"), decimal_places=2)
    """

    min_value: Decimal
    max_value: Decimal
    decimal_places: int | None = None  # If set, constrain to discrete steps

    def describe(self) -> str:
        base = f"Range: [{self.min_value}, {self.max_value}]"
        if self.decimal_places is not None:
            base += f" (precision: {self.decimal_places} decimal places)"
        return base


class PrecisionConstraint(Constraint):
    """
    Constrains a variable to a specific decimal precision.

    Corresponds to COBOL PIC clause like PIC 9(5)V99 (5 integer, 2 decimal digits).

    Example: PrecisionConstraint(integer_digits=5, decimal_digits=2)
    """

    integer_digits: int
    decimal_digits: int

    def describe(self) -> str:
        return f"Precision: {self.integer_digits} integer, {self.decimal_digits} decimal digits"

    @property
    def max_value(self) -> Decimal:
        """Maximum value representable with this precision."""
        int_max = 10**self.integer_digits - 1
        dec_max = Decimal(10**self.decimal_digits - 1) / Decimal(10**self.decimal_digits)
        return Decimal(int_max) + dec_max

    @property
    def min_value(self) -> Decimal:
        """Minimum positive value representable with this precision."""
        return Decimal(1) / Decimal(10**self.decimal_digits)


class IntegralConstraint(Constraint):
    """
    Constrains a variable to integer values only.

    Useful for modeling "cents" where the value must be whole number.
    """

    def describe(self) -> str:
        return "Value must be integral"


class PositiveConstraint(Constraint):
    """Constrains a variable to positive values (> 0)."""

    def describe(self) -> str:
        return "Value must be positive (> 0)"


class NonNegativeConstraint(Constraint):
    """Constrains a variable to non-negative values (>= 0)."""

    def describe(self) -> str:
        return "Value must be non-negative (>= 0)"
