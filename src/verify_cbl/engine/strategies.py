"""
Type strategies for Z3 transpilation.

Each strategy knows how to convert IR expressions to Z3 constraints
for a specific numeric type system.
"""

from abc import ABC, abstractmethod
from decimal import Decimal
from fractions import Fraction
from typing import Any

import z3

from verify_cbl.ir.types import BinaryOperator, NumericType, RoundingMode, UnaryOperator


class TypeStrategy(ABC):
    """
    Abstract base for type-specific Z3 transpilation strategies.

    Each strategy handles the translation of arithmetic operations
    into the appropriate Z3 theory (Real, FP, etc.).
    """

    @property
    @abstractmethod
    def numeric_type(self) -> NumericType:
        """The numeric type this strategy handles."""
        ...

    @abstractmethod
    def create_variable(self, name: str) -> z3.ExprRef:
        """Create a Z3 symbolic variable of the appropriate type."""
        ...

    @abstractmethod
    def create_constant(self, value: Decimal) -> z3.ExprRef:
        """Create a Z3 constant from a Decimal value."""
        ...

    @abstractmethod
    def apply_binary_op(
        self,
        left: z3.ExprRef,
        right: z3.ExprRef,
        op: BinaryOperator,
    ) -> z3.ExprRef:
        """Apply a binary operation."""
        ...

    @abstractmethod
    def apply_unary_op(self, operand: z3.ExprRef, op: UnaryOperator) -> z3.ExprRef:
        """Apply a unary operation."""
        ...

    @abstractmethod
    def apply_rounding(
        self,
        expr: z3.ExprRef,
        scale: int,
        mode: RoundingMode,
    ) -> z3.ExprRef:
        """Apply rounding to the given scale."""
        ...

    @abstractmethod
    def to_real(self, expr: z3.ExprRef) -> z3.ArithRef:
        """Convert expression to Z3 Real for comparison."""
        ...

    @abstractmethod
    def extract_value(self, model: z3.ModelRef, var: z3.ExprRef) -> Decimal:
        """Extract a Decimal value from a Z3 model."""
        ...


class DecimalStrategy(TypeStrategy):
    """
    Strategy for exact rational arithmetic (COBOL COMP-3).

    Uses Z3's Real theory which supports arbitrary-precision rationals.
    This perfectly models COBOL's packed decimal arithmetic.
    """

    @property
    def numeric_type(self) -> NumericType:
        return NumericType.DECIMAL

    def create_variable(self, name: str) -> z3.ArithRef:
        return z3.Real(name)

    def create_constant(self, value: Decimal) -> z3.ArithRef:
        # Convert Decimal to exact fraction for Z3
        frac = Fraction(value)
        return z3.RealVal(f"{frac.numerator}/{frac.denominator}")

    def apply_binary_op(
        self,
        left: z3.ArithRef,
        right: z3.ArithRef,
        op: BinaryOperator,
    ) -> z3.ArithRef:
        match op:
            case BinaryOperator.ADD:
                return left + right
            case BinaryOperator.SUB:
                return left - right
            case BinaryOperator.MUL:
                return left * right
            case BinaryOperator.DIV:
                return left / right
            case BinaryOperator.MOD:
                # Z3 Real doesn't have mod, approximate with floor division
                quotient = left / right
                return left - right * z3.ToInt(quotient)
            case BinaryOperator.POWER:
                # Z3 supports power for integer exponents via **
                # For non-integer exponents, this is limited
                return left**right

    def apply_unary_op(self, operand: z3.ArithRef, op: UnaryOperator) -> z3.ArithRef:
        match op:
            case UnaryOperator.NEG:
                return -operand
            case UnaryOperator.ABS:
                return z3.If(operand >= 0, operand, -operand)

    def apply_rounding(
        self,
        expr: z3.ArithRef,
        scale: int,
        mode: RoundingMode,
    ) -> z3.ArithRef:
        """
        Apply rounding to the given scale (decimal places).

        scale=2 means round to cents (0.01 precision).
        """
        multiplier = z3.RealVal(10**scale)
        scaled = expr * multiplier

        match mode:
            case RoundingMode.DOWN:
                # Truncation towards zero
                # z3.ToInt() does floor, so for negative non-integers we need ceiling
                int_part = z3.ToInt(scaled)
                rounded = z3.If(
                    scaled >= 0,
                    z3.ToReal(int_part),
                    z3.If(
                        z3.ToReal(int_part) == scaled,
                        z3.ToReal(int_part),  # Already integer
                        z3.ToReal(int_part + 1),  # Ceiling for negative non-integers
                    ),
                )
            case RoundingMode.HALF_UP:
                # Round half away from zero
                # Positive: floor(x + 0.5)
                # Negative: ceiling(x - 0.5) = -floor(-(x - 0.5))
                neg_int_part = z3.ToInt(scaled - z3.RealVal("1/2"))
                rounded = z3.If(
                    scaled >= 0,
                    z3.ToReal(z3.ToInt(scaled + z3.RealVal("1/2"))),
                    z3.If(
                        z3.ToReal(neg_int_part) == scaled - z3.RealVal("1/2"),
                        z3.ToReal(neg_int_part),  # Exact, no adjustment
                        z3.ToReal(neg_int_part + 1),  # Ceiling
                    ),
                )
            case RoundingMode.HALF_EVEN:
                # Banker's rounding (approximation using HALF_UP for simplicity)
                # TODO: Implement true half-even when Z3 supports it better
                rounded = z3.If(
                    scaled >= 0,
                    z3.ToReal(z3.ToInt(scaled + z3.RealVal("1/2"))),
                    z3.ToReal(z3.ToInt(scaled - z3.RealVal("1/2"))),
                )
            case RoundingMode.FLOOR:
                rounded = z3.ToReal(z3.ToInt(scaled))
            case RoundingMode.CEILING:
                int_part = z3.ToInt(scaled)
                rounded = z3.If(
                    z3.ToReal(int_part) == scaled,
                    z3.ToReal(int_part),
                    z3.ToReal(int_part + 1),
                )
            case RoundingMode.UP:
                # Round away from zero
                int_part = z3.ToInt(scaled)
                rounded = z3.If(
                    z3.ToReal(int_part) == scaled,
                    z3.ToReal(int_part),
                    z3.If(
                        scaled >= 0,
                        z3.ToReal(int_part + 1),
                        z3.ToReal(int_part - 1),
                    ),
                )

        return rounded / multiplier

    def to_real(self, expr: z3.ArithRef) -> z3.ArithRef:
        return expr  # Already Real

    def extract_value(self, model: z3.ModelRef, var: z3.ExprRef) -> Decimal:
        val = model.eval(var, model_completion=True)
        # Z3 returns rationals as string "num/den" or just "num"
        val_str = str(val)
        if "/" in val_str:
            num, den = val_str.split("/")
            return Decimal(num) / Decimal(den)
        return Decimal(val_str)


class Float64Strategy(TypeStrategy):
    """
    Strategy for IEEE 754 double precision (Java double).

    Uses Z3's floating-point theory with explicit rounding mode.
    This models the representation errors in Java's double type.
    """

    def __init__(self) -> None:
        self._sort = z3.Float64()
        self._rm = z3.RNE()  # Round Nearest Even (IEEE default)

    @property
    def numeric_type(self) -> NumericType:
        return NumericType.FLOAT64

    def create_variable(self, name: str) -> z3.FPRef:
        return z3.FP(name, self._sort)

    def create_constant(self, value: Decimal) -> z3.FPRef:
        # Convert Decimal to float, then to FP
        # This introduces the IEEE 754 representation error we want to model!
        return z3.FPVal(float(value), self._sort)

    def apply_binary_op(
        self,
        left: z3.FPRef,
        right: z3.FPRef,
        op: BinaryOperator,
    ) -> z3.FPRef:
        match op:
            case BinaryOperator.ADD:
                return z3.fpAdd(self._rm, left, right)
            case BinaryOperator.SUB:
                return z3.fpSub(self._rm, left, right)
            case BinaryOperator.MUL:
                return z3.fpMul(self._rm, left, right)
            case BinaryOperator.DIV:
                return z3.fpDiv(self._rm, left, right)
            case BinaryOperator.MOD:
                return z3.fpRem(left, right)
            case BinaryOperator.POWER:
                # Convert to Real, compute power, convert back
                real_left = z3.fpToReal(left)
                real_right = z3.fpToReal(right)
                real_result = real_left**real_right
                return z3.fpRealToFP(self._rm, real_result, self._sort)

    def apply_unary_op(self, operand: z3.FPRef, op: UnaryOperator) -> z3.FPRef:
        match op:
            case UnaryOperator.NEG:
                return z3.fpNeg(operand)
            case UnaryOperator.ABS:
                return z3.fpAbs(operand)

    def apply_rounding(
        self,
        expr: z3.FPRef,
        scale: int,
        mode: RoundingMode,
    ) -> z3.FPRef:
        """
        Apply rounding by converting to Real, rounding, and back to FP.

        This models Java's typical pattern:
            Math.round(x * 100) / 100.0
        """
        # Convert to Real for rounding
        real_expr = z3.fpToReal(expr)

        # Apply decimal rounding
        multiplier = z3.RealVal(10**scale)
        scaled = real_expr * multiplier

        match mode:
            case RoundingMode.DOWN:
                rounded_int = z3.ToInt(scaled)
            case RoundingMode.HALF_UP | RoundingMode.HALF_EVEN:
                rounded_int = z3.If(
                    scaled >= 0,
                    z3.ToInt(scaled + z3.RealVal("1/2")),
                    z3.ToInt(scaled - z3.RealVal("1/2")),
                )
            case RoundingMode.FLOOR:
                rounded_int = z3.ToInt(scaled)
            case RoundingMode.CEILING:
                int_part = z3.ToInt(scaled)
                rounded_int = z3.If(
                    z3.ToReal(int_part) == scaled,
                    int_part,
                    int_part + 1,
                )
            case RoundingMode.UP:
                int_part = z3.ToInt(scaled)
                rounded_int = z3.If(
                    z3.ToReal(int_part) == scaled,
                    int_part,
                    z3.If(scaled >= 0, int_part + 1, int_part - 1),
                )

        # Convert back to FP (this can introduce additional FP error)
        rounded_real = z3.ToReal(rounded_int) / multiplier
        return z3.fpRealToFP(self._rm, rounded_real, self._sort)

    def to_real(self, expr: z3.FPRef) -> z3.ArithRef:
        return z3.fpToReal(expr)

    def extract_value(self, model: z3.ModelRef, var: z3.ExprRef) -> Decimal:
        # First convert FP to Real, then extract
        real_var = z3.fpToReal(var)
        val = model.eval(real_var, model_completion=True)
        val_str = str(val)
        if "/" in val_str:
            num, den = val_str.split("/")
            return Decimal(num) / Decimal(den)
        return Decimal(val_str)


def get_strategy(numeric_type: NumericType) -> TypeStrategy:
    """Factory function to get the appropriate strategy for a numeric type."""
    match numeric_type:
        case NumericType.DECIMAL | NumericType.INTEGER:
            return DecimalStrategy()
        case NumericType.FLOAT64:
            return Float64Strategy()
        case NumericType.FLOAT32:
            # TODO: Implement Float32Strategy
            raise NotImplementedError("FLOAT32 not yet supported")
