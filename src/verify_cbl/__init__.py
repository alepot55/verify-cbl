"""
verify-cbl: Formal Verification Engine for COBOL to Java Migration

Detects penny drift and numeric discrepancies using SMT solvers (Z3).

Example:
    >>> from verify_cbl import *
    >>>
    >>> # Define input variable
    >>> amount = Variable(
    ...     name="amount",
    ...     type_=NumericType.DECIMAL,
    ...     constraints=[RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("1000"))]
    ... )
    >>>
    >>> # COBOL: exact division with rounding
    >>> cobol_expr = (amount / Constant(3)).round(2, RoundingMode.HALF_UP)
    >>>
    >>> # Java: floating-point division with truncation
    >>> java_expr = (amount.with_type(NumericType.FLOAT64) /
    ...              Constant(3, NumericType.FLOAT64)).round(2, RoundingMode.DOWN)
    >>>
    >>> # Verify equivalence
    >>> engine = SymbolicEngine()
    >>> result = engine.verify_equivalence(cobol_expr, java_expr, [amount])
    >>> print(result.describe())
"""

from decimal import Decimal

from verify_cbl.engine import SymbolicEngine
from verify_cbl.ir import (
    BinaryOp,
    BinaryOperator,
    Constant,
    Constraint,
    Expression,
    FunctionCall,
    IntegralConstraint,
    NonNegativeConstraint,
    NumericType,
    PositiveConstraint,
    PrecisionConstraint,
    RangeConstraint,
    RoundingMode,
    RoundingOp,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from verify_cbl.parsers import (
    CobolComputeParser,
    CobolParseError,
    JavaAssignment,
    JavaMathParser,
    JavaParseError,
    JavaSymbolTable,
    JavaVariableInfo,
    SymbolTable,
    VariableInfo,
    parse_java_rounding_pattern,
)
from verify_cbl.reporting import (
    AuditRecord,
    CounterExample,
    get_random_seed,
    set_fuzzing_seed,
    Severity,
    StatementAudit,
    VerificationMethod,
    VerificationResult,
)
from verify_cbl.translator import VerificationLevel, FileTranslator
from verify_cbl.agent import (
    BaseLLM,
    MigrationAgent,
    MockLLM,
    RuleWriter,
    OllamaLLM,
    OpenAILLM,
    AnthropicLLM,
)
from verify_cbl.scanners import (
    CobolVariable,
    DataDivisionScanner,
    JavaAnnotationScanner,
    ScanResult,
    VerificationAnnotation,
)

__version__ = "0.2.0"

__all__ = [
    # Engine
    "SymbolicEngine",
    # COBOL Parsers
    "CobolComputeParser",
    "CobolParseError",
    "SymbolTable",
    "VariableInfo",
    # Java Parsers
    "JavaMathParser",
    "JavaParseError",
    "JavaSymbolTable",
    "JavaVariableInfo",
    "JavaAssignment",
    "parse_java_rounding_pattern",
    # Types
    "NumericType",
    "RoundingMode",
    "BinaryOperator",
    "UnaryOperator",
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
    # Results
    "VerificationResult",
    "CounterExample",
    "Severity",
    "VerificationMethod",
    "VerificationLevel",
    # Audit
    "AuditRecord",
    "StatementAudit",
    "get_random_seed",
    "set_fuzzing_seed",
    # Scanners
    "DataDivisionScanner",
    "JavaAnnotationScanner",
    "CobolVariable",
    "ScanResult",
    "VerificationAnnotation",
    # Agent & LLM Providers
    "BaseLLM",
    "MigrationAgent",
    "MockLLM",
    "RuleWriter",
    "OllamaLLM",
    "OpenAILLM",
    "AnthropicLLM",
    "FileTranslator",
    # Re-export Decimal for convenience
    "Decimal",
]
