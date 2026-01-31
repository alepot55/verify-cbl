"""
Expression tree nodes for the Intermediate Representation.

Expressions form a composable tree structure representing arithmetic
operations. Each node knows its numeric type and can be transpiled
to Z3 constraints.
"""

from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Self

from pydantic import BaseModel, ConfigDict, field_validator

from verify_cbl.ir.constraints import Constraint
from verify_cbl.ir.types import BinaryOperator, NumericType, RoundingMode, UnaryOperator


class Expression(BaseModel, ABC):
    """
    Base class for all expression nodes.

    Expressions are immutable and form a tree structure.
    """

    model_config = ConfigDict(frozen=True)

    @property
    @abstractmethod
    def numeric_type(self) -> NumericType:
        """The numeric type of this expression's result."""
        ...

    @abstractmethod
    def with_type(self, new_type: NumericType) -> Self:
        """Create a copy of this expression with a different numeric type."""
        ...

    def __add__(self, other: "Expression") -> "BinaryOp":
        return BinaryOp(left=self, right=other, operator=BinaryOperator.ADD)

    def __sub__(self, other: "Expression") -> "BinaryOp":
        return BinaryOp(left=self, right=other, operator=BinaryOperator.SUB)

    def __mul__(self, other: "Expression") -> "BinaryOp":
        return BinaryOp(left=self, right=other, operator=BinaryOperator.MUL)

    def __truediv__(self, other: "Expression") -> "BinaryOp":
        return BinaryOp(left=self, right=other, operator=BinaryOperator.DIV)

    def __mod__(self, other: "Expression") -> "BinaryOp":
        return BinaryOp(left=self, right=other, operator=BinaryOperator.MOD)

    def __pow__(self, other: "Expression") -> "BinaryOp":
        return BinaryOp(left=self, right=other, operator=BinaryOperator.POWER)

    def __neg__(self) -> "UnaryOp":
        return UnaryOp(operand=self, operator=UnaryOperator.NEG)

    def round(self, scale: int, mode: RoundingMode = RoundingMode.HALF_UP) -> "RoundingOp":
        """Round this expression to the given scale (decimal places)."""
        return RoundingOp(operand=self, scale=scale, mode=mode)

    def abs(self) -> "UnaryOp":
        """Absolute value of this expression."""
        return UnaryOp(operand=self, operator=UnaryOperator.ABS)


class Constant(Expression):
    """
    A constant numeric value.

    Example: Constant(value=Decimal("0.22"), type_=NumericType.DECIMAL)
    """

    value: Decimal
    type_: NumericType = NumericType.DECIMAL

    @field_validator("value", mode="before")
    @classmethod
    def coerce_to_decimal(cls, v: int | float | str | Decimal) -> Decimal:
        if isinstance(v, Decimal):
            return v
        return Decimal(str(v))

    @property
    def numeric_type(self) -> NumericType:
        return self.type_

    def with_type(self, new_type: NumericType) -> Self:
        return self.model_copy(update={"type_": new_type})

    def __repr__(self) -> str:
        return f"Const({self.value}:{self.type_.value})"


class Variable(Expression):
    """
    A symbolic input variable.

    Variables represent unknown inputs that Z3 will try to find
    counter-examples for.

    Example:
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=[RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("1000"))]
        )
    """

    name: str
    type_: NumericType = NumericType.DECIMAL
    constraints: tuple[Constraint, ...] = ()

    @field_validator("constraints", mode="before")
    @classmethod
    def coerce_constraints(cls, v: list[Constraint] | tuple[Constraint, ...]) -> tuple[Constraint, ...]:
        if isinstance(v, list):
            return tuple(v)
        return v

    @property
    def numeric_type(self) -> NumericType:
        return self.type_

    def with_type(self, new_type: NumericType) -> Self:
        return self.model_copy(update={"type_": new_type})

    def with_constraints(self, *constraints: Constraint) -> Self:
        return self.model_copy(update={"constraints": constraints})

    def __repr__(self) -> str:
        return f"Var({self.name}:{self.type_.value})"


class BinaryOp(Expression):
    """
    A binary operation between two expressions.

    The result type is determined by the operands (type promotion rules).
    """

    left: Expression
    right: Expression
    operator: BinaryOperator

    @property
    def numeric_type(self) -> NumericType:
        # Type promotion: if either operand is FLOAT, result is FLOAT
        left_type = self.left.numeric_type
        right_type = self.right.numeric_type

        if left_type == NumericType.FLOAT64 or right_type == NumericType.FLOAT64:
            return NumericType.FLOAT64
        if left_type == NumericType.FLOAT32 or right_type == NumericType.FLOAT32:
            return NumericType.FLOAT32
        return NumericType.DECIMAL

    def with_type(self, new_type: NumericType) -> Self:
        return self.model_copy(
            update={
                "left": self.left.with_type(new_type),
                "right": self.right.with_type(new_type),
            }
        )

    def __repr__(self) -> str:
        return f"({self.left!r} {self.operator.value} {self.right!r})"


class UnaryOp(Expression):
    """A unary operation on a single expression."""

    operand: Expression
    operator: UnaryOperator

    @property
    def numeric_type(self) -> NumericType:
        return self.operand.numeric_type

    def with_type(self, new_type: NumericType) -> Self:
        return self.model_copy(update={"operand": self.operand.with_type(new_type)})

    def __repr__(self) -> str:
        if self.operator == UnaryOperator.NEG:
            return f"(-{self.operand!r})"
        return f"{self.operator.value}({self.operand!r})"


class RoundingOp(Expression):
    """
    A rounding operation that truncates/rounds to a specific precision.

    scale: Number of decimal places to round to
    mode: Rounding mode (HALF_UP, DOWN, etc.)
    """

    operand: Expression
    scale: int
    mode: RoundingMode = RoundingMode.HALF_UP

    @property
    def numeric_type(self) -> NumericType:
        return self.operand.numeric_type

    def with_type(self, new_type: NumericType) -> Self:
        return self.model_copy(update={"operand": self.operand.with_type(new_type)})

    def __repr__(self) -> str:
        return f"round({self.operand!r}, {self.scale}, {self.mode.value})"


class FunctionCall(Expression):
    """
    A COBOL intrinsic function call.

    Represents COBOL functions like NUMVAL, ANNUITY, ABS, INTEGER, etc.

    Examples:
        FUNCTION NUMVAL(WS-INPUT)
        FUNCTION ANNUITY(RATE / 12, PERIODS)
        FUNCTION ABS(WS-DELTA)
    """

    function_name: str
    arguments: tuple[Expression, ...]

    @field_validator("arguments", mode="before")
    @classmethod
    def coerce_arguments(cls, v: list[Expression] | tuple[Expression, ...]) -> tuple[Expression, ...]:
        if isinstance(v, list):
            return tuple(v)
        return v

    @property
    def numeric_type(self) -> NumericType:
        # Most COBOL functions return DECIMAL
        return NumericType.DECIMAL

    def with_type(self, new_type: NumericType) -> Self:
        # Functions keep their own type semantics
        return self

    def __repr__(self) -> str:
        args_str = ", ".join(repr(arg) for arg in self.arguments)
        return f"FUNCTION {self.function_name}({args_str})"
