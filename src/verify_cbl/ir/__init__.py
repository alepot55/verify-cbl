"""
Intermediate Representation (IR) for verify-cbl.

This module provides the abstract syntax tree (AST) nodes for representing
arithmetic operations in a language-agnostic way.
"""

from verify_cbl.ir.constraints import (
    Constraint,
    IntegralConstraint,
    NonNegativeConstraint,
    PositiveConstraint,
    PrecisionConstraint,
    RangeConstraint,
)
from verify_cbl.ir.expressions import (
    BinaryOp,
    Constant,
    Expression,
    FunctionCall,
    RoundingOp,
    UnaryOp,
    Variable,
)
from verify_cbl.ir.types import (
    BinaryOperator,
    NumericType,
    RoundingMode,
    UnaryOperator,
)

__all__ = [
    # Types
    "NumericType",
    "BinaryOperator",
    "UnaryOperator",
    "RoundingMode",
    # Constraints
    "Constraint",
    "RangeConstraint",
    "PrecisionConstraint",
    "IntegralConstraint",
    "PositiveConstraint",
    "NonNegativeConstraint",
    # Expressions
    "Expression",
    "Constant",
    "Variable",
    "BinaryOp",
    "UnaryOp",
    "RoundingOp",
    "FunctionCall",
]
