"""
Pytest configuration and shared fixtures for verify-cbl tests.

Provides common fixtures for engines, symbol tables, and test variables
to reduce code duplication across test modules.
"""

from decimal import Decimal

import pytest

from verify_cbl import (
    Constant,
    NumericType,
    RangeConstraint,
    RoundingMode,
    SymbolicEngine,
    Variable,
)
from verify_cbl.engine import HybridConfig, HybridEngine
from verify_cbl.parsers import CobolComputeParser, SymbolTable


# --- Engine Fixtures ---


@pytest.fixture
def symbolic_engine() -> SymbolicEngine:
    """Create a SymbolicEngine with reasonable timeout for unit tests."""
    return SymbolicEngine(timeout_ms=5000)


@pytest.fixture
def symbolic_engine_long() -> SymbolicEngine:
    """Create a SymbolicEngine with longer timeout for complex tests."""
    return SymbolicEngine(timeout_ms=10000)


@pytest.fixture
def hybrid_engine() -> HybridEngine:
    """Create a HybridEngine with Z3 + fuzzer fallback.

    This engine never times out - it falls back to fuzzing if Z3 is slow.
    Use this for tests that might be computationally expensive for Z3.
    """
    config = HybridConfig(
        z3_timeout_ms=2000,
        fuzzing_iterations=50_000,
    )
    return HybridEngine(config)


# --- Symbol Table Fixtures ---


@pytest.fixture
def empty_symbols() -> SymbolTable:
    """Create an empty COBOL symbol table."""
    return SymbolTable()


@pytest.fixture
def basic_symbols() -> SymbolTable:
    """Create a symbol table with common variable patterns."""
    symbols = SymbolTable()
    symbols.define("WS-AMOUNT", "9(5)V99")
    symbols.define("WS-RATE", "9V9(4)")
    symbols.define("WS-RESULT", "9(7)V99")
    return symbols


@pytest.fixture
def financial_symbols() -> SymbolTable:
    """Create a symbol table for financial calculations."""
    symbols = SymbolTable()
    symbols.define("WS-PRINCIPAL", "9(9)V99")
    symbols.define("WS-RATE", "9V9(6)")
    symbols.define("WS-YEARS", "9(2)")
    symbols.define("WS-INTEREST", "9(7)V99")
    symbols.define("WS-TOTAL", "9(10)V99")
    return symbols


# --- Variable Fixtures ---


@pytest.fixture
def amount_var() -> Variable:
    """Create a constrained amount variable for testing."""
    return Variable(
        name="amount",
        type_=NumericType.DECIMAL,
        constraints=(
            RangeConstraint(
                min_value=Decimal("0.01"),
                max_value=Decimal("100.00"),
            ),
        ),
    )


@pytest.fixture
def small_amount_var() -> Variable:
    """Create a small range amount variable (faster Z3 solving)."""
    return Variable(
        name="amount",
        type_=NumericType.DECIMAL,
        constraints=(
            RangeConstraint(
                min_value=Decimal("0.01"),
                max_value=Decimal("10.00"),
            ),
        ),
    )


@pytest.fixture
def large_amount_var() -> Variable:
    """Create a large range amount variable."""
    return Variable(
        name="amount",
        type_=NumericType.DECIMAL,
        constraints=(
            RangeConstraint(
                min_value=Decimal("0.01"),
                max_value=Decimal("10000.00"),
            ),
        ),
    )


# --- Parser Fixtures ---


@pytest.fixture
def cobol_parser(basic_symbols: SymbolTable) -> CobolComputeParser:
    """Create a COBOL parser with basic symbols."""
    return CobolComputeParser(basic_symbols)


@pytest.fixture
def auto_declare_parser() -> CobolComputeParser:
    """Create a COBOL parser with auto-declare enabled."""
    return CobolComputeParser(auto_declare=True)


# --- Expression Fixtures ---


@pytest.fixture
def division_by_3_cobol(amount_var: Variable) -> tuple:
    """Create COBOL-style division by 3 expression (HALF_UP).

    Returns:
        Tuple of (cobol_expr, java_expr, shared_inputs)
    """
    divisor = Constant(value=Decimal("3"))
    cobol_expr = (amount_var / divisor).round(2, RoundingMode.HALF_UP)
    java_expr = (amount_var / divisor).round(2, RoundingMode.DOWN)
    return cobol_expr, java_expr, [amount_var]


@pytest.fixture
def vat_22_expressions(amount_var: Variable) -> tuple:
    """Create VAT 22% calculation expressions.

    Returns:
        Tuple of (cobol_expr, java_expr, shared_inputs)
    """
    rate = Constant(value=Decimal("0.22"))
    cobol_expr = (amount_var * rate).round(2, RoundingMode.HALF_UP)
    java_expr = (amount_var * rate).round(2, RoundingMode.DOWN)
    return cobol_expr, java_expr, [amount_var]


# --- Pytest Markers ---


def pytest_configure(config):
    """Register custom markers."""
    config.addinivalue_line(
        "markers", "slow: marks tests as slow (may timeout with pure Z3)"
    )
    config.addinivalue_line(
        "markers", "integration: marks tests as integration tests"
    )
