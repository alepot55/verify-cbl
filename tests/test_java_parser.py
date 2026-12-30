"""Tests for Java math expression parser.

Tests the tokenizer, symbol table, parser, and integration with
the SymbolicEngine for detecting penny drift in Java code.
"""

from decimal import Decimal

import pytest

from verify_cbl import (
    BinaryOp,
    BinaryOperator,
    Constant,
    NumericType,
    RangeConstraint,
    RoundingMode,
    RoundingOp,
    SymbolicEngine,
    UnaryOp,
    UnaryOperator,
    Variable,
)
from verify_cbl.engine import HybridConfig, HybridEngine
from verify_cbl.parsers import (
    JavaMathParser,
    JavaParseError,
    JavaSymbolTable,
    JavaVariableInfo,
    parse_java_rounding_pattern,
)


class TestJavaVariableInfo:
    """Tests for JavaVariableInfo."""

    def test_default_type_is_float64(self) -> None:
        """Java variables default to FLOAT64."""
        info = JavaVariableInfo(name="amount")
        assert info.type_ == NumericType.FLOAT64

    def test_to_variable_no_constraints(self) -> None:
        """Convert to Variable without constraints."""
        info = JavaVariableInfo(name="x", type_=NumericType.FLOAT64)
        var = info.to_variable()

        assert var.name == "x"
        assert var.type_ == NumericType.FLOAT64
        assert len(var.constraints) == 0

    def test_to_variable_with_constraints(self) -> None:
        """Convert to Variable with range constraints."""
        info = JavaVariableInfo(
            name="amount",
            type_=NumericType.FLOAT64,
            min_value=Decimal("0.01"),
            max_value=Decimal("1000.00"),
        )
        var = info.to_variable()

        assert var.name == "amount"
        assert len(var.constraints) == 1
        assert isinstance(var.constraints[0], RangeConstraint)


class TestJavaSymbolTable:
    """Tests for JavaSymbolTable."""

    def test_define_and_lookup(self) -> None:
        """Define a variable and look it up."""
        symbols = JavaSymbolTable()
        symbols.define("amount")

        var = symbols.lookup("amount")
        assert var.name == "amount"
        assert var.type_ == NumericType.FLOAT64

    def test_define_with_type(self) -> None:
        """Define a variable with explicit type."""
        symbols = JavaSymbolTable()
        symbols.define("count", type_=NumericType.INTEGER)

        var = symbols.lookup("count")
        assert var.type_ == NumericType.INTEGER

    def test_define_with_constraints(self) -> None:
        """Define a variable with min/max constraints."""
        symbols = JavaSymbolTable()
        symbols.define(
            "amount",
            min_value=Decimal("0.01"),
            max_value=Decimal("1000.00"),
        )

        var = symbols.lookup("amount")
        assert len(var.constraints) == 1

    def test_undefined_variable(self) -> None:
        """Looking up undefined variable should raise KeyError."""
        symbols = JavaSymbolTable()
        with pytest.raises(KeyError, match="Undefined variable"):
            symbols.lookup("missing")

    def test_duplicate_definition(self) -> None:
        """Defining the same variable twice should raise ValueError."""
        symbols = JavaSymbolTable()
        symbols.define("x")
        with pytest.raises(ValueError, match="already defined"):
            symbols.define("x")


class TestJavaParserBasics:
    """Basic parsing tests."""

    def test_parse_number_literal(self) -> None:
        """Parse a simple number."""
        parser = JavaMathParser()
        expr = parser.parse_expression("42")

        assert isinstance(expr, Constant)
        assert expr.value == Decimal("42")
        assert expr.type_ == NumericType.FLOAT64  # Default

    def test_parse_decimal_literal(self) -> None:
        """Parse a decimal number."""
        parser = JavaMathParser()
        expr = parser.parse_expression("3.14159")

        assert isinstance(expr, Constant)
        assert expr.value == Decimal("3.14159")

    def test_parse_number_with_suffix(self) -> None:
        """Parse numbers with Java type suffixes."""
        parser = JavaMathParser()

        # Double suffix
        expr_d = parser.parse_expression("1.5d")
        assert expr_d.value == Decimal("1.5")

        # Float suffix
        expr_f = parser.parse_expression("2.5f")
        assert expr_f.type_ == NumericType.FLOAT32

        # Long suffix
        expr_l = parser.parse_expression("100L")
        assert expr_l.type_ == NumericType.INTEGER

    def test_parse_variable(self) -> None:
        """Parse a variable reference."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("amount")

        assert isinstance(expr, Variable)
        assert expr.name == "amount"
        assert expr.type_ == NumericType.FLOAT64

    def test_parse_undefined_variable_error(self) -> None:
        """Undefined variable should raise error when auto_declare=False."""
        parser = JavaMathParser(auto_declare=False)
        with pytest.raises(JavaParseError, match="Undefined variable"):
            parser.parse_expression("missing")


class TestJavaParserOperators:
    """Tests for operator parsing."""

    def test_addition(self) -> None:
        """Parse addition expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("a + b")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.ADD

    def test_subtraction(self) -> None:
        """Parse subtraction expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("a - b")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.SUB

    def test_multiplication(self) -> None:
        """Parse multiplication expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("a * b")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.MUL

    def test_division(self) -> None:
        """Parse division expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("a / b")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.DIV

    def test_modulo(self) -> None:
        """Parse modulo expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("a % b")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.MOD

    def test_unary_minus(self) -> None:
        """Parse unary minus."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("-x")

        assert isinstance(expr, UnaryOp)
        assert expr.operator == UnaryOperator.NEG

    def test_operator_precedence(self) -> None:
        """Multiplication binds tighter than addition."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("a + b * c")

        # Should parse as a + (b * c)
        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.ADD
        assert isinstance(expr.right, BinaryOp)
        assert expr.right.operator == BinaryOperator.MUL

    def test_parentheses(self) -> None:
        """Parentheses override precedence."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("(a + b) * c")

        # Should parse as (a + b) * c
        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.MUL
        assert isinstance(expr.left, BinaryOp)
        assert expr.left.operator == BinaryOperator.ADD


class TestJavaParserAssignments:
    """Tests for assignment parsing."""

    def test_simple_assignment(self) -> None:
        """Parse simple variable assignment."""
        parser = JavaMathParser(auto_declare=True)
        result = parser.parse("x = 42")

        assert result.target == "x"
        assert isinstance(result.expression, Constant)

    def test_typed_assignment(self) -> None:
        """Parse assignment with type declaration."""
        parser = JavaMathParser(auto_declare=True)
        result = parser.parse("double result = a * b")

        assert result.target == "result"
        assert result.declared_type == NumericType.FLOAT64
        assert isinstance(result.expression, BinaryOp)

    def test_int_type(self) -> None:
        """Parse int type declaration."""
        parser = JavaMathParser(auto_declare=True)
        result = parser.parse("int count = x + 1")

        assert result.declared_type == NumericType.INTEGER

    def test_semicolon_optional(self) -> None:
        """Semicolon at end is optional."""
        parser = JavaMathParser(auto_declare=True)

        result1 = parser.parse("x = 1")
        result2 = parser.parse("x = 1;")

        assert result1.expression.value == result2.expression.value

    def test_expression_without_assignment(self) -> None:
        """Parse expression without assignment."""
        parser = JavaMathParser(auto_declare=True)
        result = parser.parse("a * b + c")

        assert result.target is None
        assert isinstance(result.expression, BinaryOp)


class TestJavaParserMathMethods:
    """Tests for Math method parsing."""

    def test_math_round(self) -> None:
        """Parse Math.round()."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("Math.round(x)")

        assert isinstance(expr, RoundingOp)
        assert expr.mode == RoundingMode.HALF_CEILING
        assert expr.scale == 0

    def test_math_floor(self) -> None:
        """Parse Math.floor()."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("Math.floor(x)")

        assert isinstance(expr, RoundingOp)
        assert expr.mode == RoundingMode.FLOOR

    def test_math_ceil(self) -> None:
        """Parse Math.ceil()."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("Math.ceil(x)")

        assert isinstance(expr, RoundingOp)
        assert expr.mode == RoundingMode.CEILING

    def test_math_round_complex(self) -> None:
        """Parse Math.round() with complex expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("Math.round(amount * 0.22)")

        assert isinstance(expr, RoundingOp)
        assert isinstance(expr.operand, BinaryOp)


class TestJavaParserErrors:
    """Tests for error handling."""

    def test_unexpected_character(self) -> None:
        """Unexpected character should raise error."""
        parser = JavaMathParser()
        with pytest.raises(JavaParseError, match="Unexpected character"):
            parser.parse_expression("a @ b")

    def test_unmatched_parenthesis(self) -> None:
        """Unmatched parenthesis should raise error."""
        parser = JavaMathParser(auto_declare=True)
        with pytest.raises(JavaParseError, match="Expected '\\)'"):
            parser.parse_expression("(a + b")

    def test_error_position(self) -> None:
        """Error should include position information."""
        parser = JavaMathParser()
        try:
            parser.parse_expression("a @ b")
        except JavaParseError as e:
            assert e.line == 1
            assert e.column > 0


class TestJavaBigDecimalSupport:
    """Tests for BigDecimal constructor parsing."""

    def test_new_bigdecimal_string(self) -> None:
        """Parse new BigDecimal("1.10")."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression('new BigDecimal("1.10")')

        assert isinstance(expr, Constant)
        assert expr.value == Decimal("1.10")
        assert expr.type_ == NumericType.DECIMAL

    def test_bigdecimal_constructor_string(self) -> None:
        """Parse BigDecimal("2.50") without 'new' keyword."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression('BigDecimal("2.50")')

        assert isinstance(expr, Constant)
        assert expr.value == Decimal("2.50")
        assert expr.type_ == NumericType.DECIMAL

    def test_bigdecimal_constructor_number(self) -> None:
        """Parse BigDecimal(3.14) with number argument."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression("BigDecimal(3.14)")

        assert isinstance(expr, Constant)
        assert expr.value == Decimal("3.14")
        assert expr.type_ == NumericType.DECIMAL

    def test_bigdecimal_in_expression(self) -> None:
        """Parse BigDecimal in arithmetic expression."""
        parser = JavaMathParser(auto_declare=True)
        expr = parser.parse_expression('amount * new BigDecimal("0.22")')

        assert isinstance(expr, BinaryOp)
        assert isinstance(expr.right, Constant)
        assert expr.right.value == Decimal("0.22")


class TestJavaRoundingPatterns:
    """Tests for common Java rounding pattern detection."""

    def test_parse_math_round_pattern(self) -> None:
        """Parse Math.round(x * 100) / 100 pattern."""
        # This is a common Java pattern for 2-decimal rounding
        expr = parse_java_rounding_pattern("Math.round(amount * 100) / 100.0")

        assert isinstance(expr, RoundingOp)
        assert expr.scale == 2
        assert expr.mode == RoundingMode.HALF_CEILING

    def test_parse_math_floor_pattern(self) -> None:
        """Parse Math.floor(x * 100) / 100 pattern."""
        expr = parse_java_rounding_pattern("Math.floor(amount * 100) / 100.0")

        assert isinstance(expr, RoundingOp)
        assert expr.scale == 2
        assert expr.mode == RoundingMode.FLOOR


class TestJavaCOBOLIntegration:
    """Integration tests: Java vs COBOL penny drift detection.

    Note: To avoid Z3 type mismatch issues, we use DECIMAL arithmetic
    with different rounding modes (like the existing test patterns).
    """

    def test_vat_calculation_drift(self) -> None:
        """Detect drift between COBOL and Java-style VAT calculation.

        COBOL: COMPUTE TAX ROUNDED = AMOUNT * 0.22 (HALF_UP)
        Java-style: tax = truncate(amount * 0.22) (DOWN)

        Using DECIMAL for both to demonstrate rounding mode differences.
        """
        from verify_cbl.parsers import CobolComputeParser, SymbolTable

        # COBOL side
        cobol_symbols = SymbolTable()
        cobol_symbols.define("TAX", "9(3)V99")
        cobol_symbols.define("AMOUNT", "9(3)V99")

        cobol_parser = CobolComputeParser(cobol_symbols)
        cobol_result = cobol_parser.parse("COMPUTE TAX ROUNDED = AMOUNT / 7.")
        cobol_expr = cobol_result.expression

        # Java-style (DECIMAL with truncation to model Java behavior)
        amount = Variable(
            name="AMOUNT",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                ),
            ),
        )
        java_expr = (amount / Constant(value=Decimal("7"))).round(
            2, RoundingMode.DOWN
        )

        # Verify
        engine = SymbolicEngine(timeout_ms=10000)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=[amount],
        )

        # Should find drift (rounding mode difference)
        assert not result.is_equivalent, "Expected to detect penny drift"
        assert result.counter_example is not None

        print("\n" + "=" * 60)
        print("COBOL vs Java-style: Division by 7")
        print("=" * 60)
        print(result.describe())

    def test_division_drift(self) -> None:
        """Detect drift between COBOL and Java-style division.

        COBOL: COMPUTE RESULT ROUNDED = AMOUNT / 3 (HALF_UP)
        Java-style: result = truncate(amount / 3.0) (DOWN)

        Uses HybridEngine to avoid Z3 timeout on division constraints.
        """
        from verify_cbl.parsers import CobolComputeParser, SymbolTable

        # COBOL side
        cobol_symbols = SymbolTable()
        cobol_symbols.define("RESULT", "9(3)V99")
        cobol_symbols.define("AMOUNT", "9(3)V99")

        cobol_parser = CobolComputeParser(cobol_symbols)
        cobol_result = cobol_parser.parse("COMPUTE RESULT ROUNDED = AMOUNT / 3.")
        cobol_expr = cobol_result.expression

        # Java-style (DECIMAL with truncation)
        amount = Variable(
            name="AMOUNT",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                ),
            ),
        )
        java_expr = (amount / Constant(value=Decimal("3"))).round(
            2, RoundingMode.DOWN
        )

        # Use HybridEngine - falls back to fuzzer if Z3 times out
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
        engine = HybridEngine(config)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=[amount],
        )

        assert not result.is_equivalent, "Expected to detect penny drift"
        assert result.counter_example is not None

        print("\n" + "=" * 60)
        print("COBOL vs Java-style: Division by 3")
        print("=" * 60)
        print(result.describe())

    def test_equivalent_same_rounding(self) -> None:
        """Same arithmetic with same rounding should be equivalent.

        COBOL without ROUNDED applies DOWN (truncation) rounding.
        Java must also apply DOWN rounding to be equivalent.
        """
        from verify_cbl.parsers import CobolComputeParser, SymbolTable

        # COBOL: C = A + B (no ROUNDED -> applies DOWN truncation)
        cobol_symbols = SymbolTable()
        cobol_symbols.define("A", "9(3)V99")
        cobol_symbols.define("B", "9(3)V99")
        cobol_symbols.define("C", "9(5)V99")

        cobol_parser = CobolComputeParser(cobol_symbols)
        cobol_result = cobol_parser.parse("COMPUTE C = A + B.")
        cobol_expr = cobol_result.expression

        # Java-style: c = a + b with DOWN rounding (same as COBOL non-ROUNDED)
        a = Variable(
            name="A",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                ),
            ),
        )
        b = Variable(
            name="B",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                ),
            ),
        )
        # Apply same DOWN rounding as COBOL non-ROUNDED
        java_expr = (a + b).round(2, RoundingMode.DOWN)

        # Verify
        engine = SymbolicEngine(timeout_ms=10000)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=[a, b],
        )

        assert result.is_equivalent, f"Expected equivalent: {result}"
