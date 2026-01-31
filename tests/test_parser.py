"""Tests for COBOL COMPUTE parser.

Tests the tokenizer, symbol table, recursive descent parser, and
integration with the SymbolicEngine for penny drift detection.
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
    CobolComputeParser,
    CobolParseError,
    SymbolTable,
    VariableInfo,
)


class TestVariableInfo:
    """Tests for VariableInfo and PIC parsing."""

    def test_from_pic_simple(self) -> None:
        """Parse simple PIC clause without parentheses."""
        info = VariableInfo.from_pic("AMOUNT", "999V99")
        assert info.name == "AMOUNT"
        assert info.integer_digits == 3
        assert info.decimal_digits == 2
        assert info.signed is False

    def test_from_pic_compressed(self) -> None:
        """Parse PIC clause with parentheses notation."""
        info = VariableInfo.from_pic("TOTAL", "9(5)V9(2)")
        assert info.name == "TOTAL"
        assert info.integer_digits == 5
        assert info.decimal_digits == 2

    def test_from_pic_signed(self) -> None:
        """Parse signed PIC clause."""
        info = VariableInfo.from_pic("BALANCE", "S9(7)V99")
        assert info.name == "BALANCE"
        assert info.integer_digits == 7
        assert info.decimal_digits == 2
        assert info.signed is True

    def test_from_pic_integer_only(self) -> None:
        """Parse PIC clause without decimal places."""
        info = VariableInfo.from_pic("COUNT", "9(4)")
        assert info.name == "COUNT"
        assert info.integer_digits == 4
        assert info.decimal_digits == 0

    def test_from_pic_decimal_only(self) -> None:
        """Parse PIC clause with only decimal places."""
        info = VariableInfo.from_pic("RATE", "V9(4)")
        assert info.name == "RATE"
        assert info.integer_digits == 0
        assert info.decimal_digits == 4

    def test_from_pic_case_insensitive(self) -> None:
        """PIC parsing should be case-insensitive."""
        info = VariableInfo.from_pic("rate", "s9(5)v99")
        assert info.name == "RATE"
        assert info.signed is True
        assert info.integer_digits == 5
        assert info.decimal_digits == 2

    def test_from_pic_mixed_notation(self) -> None:
        """Parse PIC with mixed explicit and compressed notation."""
        info = VariableInfo.from_pic("MIXED", "9(3)99V9(2)9")
        assert info.integer_digits == 5  # 3 + 2
        assert info.decimal_digits == 3  # 2 + 1

    def test_to_variable(self) -> None:
        """Convert VariableInfo to IR Variable with constraints."""
        info = VariableInfo(
            name="AMOUNT",
            integer_digits=5,
            decimal_digits=2,
            signed=False,
        )
        var = info.to_variable()

        assert var.name == "AMOUNT"
        assert var.type_ == NumericType.DECIMAL
        assert len(var.constraints) == 2

    def test_invalid_pic_multiple_v(self) -> None:
        """Multiple V in PIC should raise error."""
        with pytest.raises(ValueError, match="multiple V"):
            VariableInfo.from_pic("BAD", "9(5)V99V9")


class TestSymbolTable:
    """Tests for SymbolTable."""

    def test_define_and_lookup(self) -> None:
        """Define a variable and look it up."""
        symbols = SymbolTable()
        symbols.define("AMOUNT", "9(5)V99")

        var = symbols.lookup("AMOUNT")
        assert var.name == "AMOUNT"
        assert var.type_ == NumericType.DECIMAL

    def test_lookup_case_insensitive(self) -> None:
        """Variable lookup should be case-insensitive."""
        symbols = SymbolTable()
        symbols.define("Amount", "9(5)V99")

        var1 = symbols.lookup("AMOUNT")
        var2 = symbols.lookup("amount")
        assert var1.name == var2.name == "AMOUNT"

    def test_undefined_variable(self) -> None:
        """Looking up undefined variable should raise KeyError."""
        symbols = SymbolTable()
        with pytest.raises(KeyError, match="Undefined variable"):
            symbols.lookup("MISSING")

    def test_duplicate_definition(self) -> None:
        """Defining the same variable twice should raise ValueError."""
        symbols = SymbolTable()
        symbols.define("AMOUNT", "9(5)V99")
        with pytest.raises(ValueError, match="already defined"):
            symbols.define("AMOUNT", "9(3)V99")

    def test_is_defined(self) -> None:
        """Check if variable is defined."""
        symbols = SymbolTable()
        symbols.define("AMOUNT", "9(5)V99")

        assert symbols.is_defined("AMOUNT") is True
        assert symbols.is_defined("amount") is True
        assert symbols.is_defined("MISSING") is False

    def test_all_variables(self) -> None:
        """Get all defined variables."""
        symbols = SymbolTable()
        symbols.define("A", "9(3)V99")
        symbols.define("B", "9(5)V9(4)")

        variables = symbols.all_variables()
        assert len(variables) == 2
        names = {v.name for v in variables}
        assert names == {"A", "B"}

    def test_clear(self) -> None:
        """Clear all definitions."""
        symbols = SymbolTable()
        symbols.define("A", "9(3)V99")
        symbols.clear()
        assert symbols.is_defined("A") is False


class TestTokenizer:
    """Tests for COBOL tokenization."""

    def test_simple_compute(self) -> None:
        """Tokenize a simple COMPUTE statement."""
        parser = CobolComputeParser(auto_declare=True)
        result = parser.parse("COMPUTE TOTAL = A + B.")
        assert result.target == "TOTAL"
        assert result.rounded is False

    def test_compute_with_rounded(self) -> None:
        """Tokenize COMPUTE with ROUNDED keyword."""
        symbols = SymbolTable()
        symbols.define("TOTAL", "9(5)V99")
        symbols.define("A", "9(5)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE TOTAL ROUNDED = A.")
        assert result.rounded is True
        assert isinstance(result.expression, RoundingOp)

    def test_number_literals(self) -> None:
        """Parse numeric literals."""
        parser = CobolComputeParser(auto_declare=True)
        result = parser.parse("COMPUTE R = 3.14159.")

        # Non-ROUNDED COBOL wraps in RoundingOp with DOWN mode
        assert isinstance(result.expression, RoundingOp)
        assert result.expression.mode == RoundingMode.DOWN
        # The inner operand should be a Constant
        assert isinstance(result.expression.operand, Constant)
        assert result.expression.operand.value == Decimal("3.14159")


class TestParserExpressions:
    """Tests for expression parsing."""

    def test_addition(self) -> None:
        """Parse addition expression."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("A + B")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.ADD

    def test_subtraction(self) -> None:
        """Parse subtraction expression."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("A - B")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.SUB

    def test_multiplication(self) -> None:
        """Parse multiplication expression."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("A * B")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.MUL

    def test_division(self) -> None:
        """Parse division expression."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("A / B")

        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.DIV

    def test_operator_precedence(self) -> None:
        """Multiplication and division should bind tighter than + and -."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")
        symbols.define("C", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("A + B * C")

        # Should parse as A + (B * C)
        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.ADD
        assert isinstance(expr.left, Variable)
        assert isinstance(expr.right, BinaryOp)
        assert expr.right.operator == BinaryOperator.MUL

    def test_parentheses(self) -> None:
        """Parentheses should override precedence."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")
        symbols.define("C", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("(A + B) * C")

        # Should parse as (A + B) * C
        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.MUL
        assert isinstance(expr.left, BinaryOp)
        assert expr.left.operator == BinaryOperator.ADD

    def test_unary_minus(self) -> None:
        """Parse unary minus."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("-A")

        assert isinstance(expr, UnaryOp)
        assert expr.operator == UnaryOperator.NEG

    def test_complex_expression(self) -> None:
        """Parse a complex expression with multiple operators."""
        symbols = SymbolTable()
        symbols.define("IMPORTO", "9(5)V99")
        symbols.define("ALIQUOTA", "9V9(4)")

        parser = CobolComputeParser(symbols)
        expr = parser.parse_expression("(IMPORTO * ALIQUOTA) / 3")

        # Should be ((IMPORTO * ALIQUOTA) / 3)
        assert isinstance(expr, BinaryOp)
        assert expr.operator == BinaryOperator.DIV
        assert isinstance(expr.left, BinaryOp)
        assert expr.left.operator == BinaryOperator.MUL
        assert isinstance(expr.right, Constant)
        assert expr.right.value == Decimal("3")


class TestParserErrors:
    """Tests for parser error handling."""

    def test_missing_compute_keyword(self) -> None:
        """Missing COMPUTE keyword should raise error."""
        parser = CobolComputeParser(auto_declare=True)
        with pytest.raises(CobolParseError, match="Expected 'COMPUTE'"):
            parser.parse("TOTAL = A + B.")

    def test_undefined_variable(self) -> None:
        """Reference to undefined variable should raise error."""
        symbols = SymbolTable()
        symbols.define("TOTAL", "9(5)V99")

        parser = CobolComputeParser(symbols)
        with pytest.raises(CobolParseError, match="Undefined variable"):
            parser.parse("COMPUTE TOTAL = MISSING.")

    def test_missing_period(self) -> None:
        """Missing terminating period should raise error."""
        parser = CobolComputeParser(auto_declare=True)
        with pytest.raises(CobolParseError, match="Expected '.'"):
            parser.parse("COMPUTE TOTAL = A + B")

    def test_missing_equals(self) -> None:
        """Missing equals sign should raise error."""
        parser = CobolComputeParser(auto_declare=True)
        with pytest.raises(CobolParseError, match="Expected '='"):
            parser.parse("COMPUTE TOTAL A + B.")

    def test_unexpected_character(self) -> None:
        """Unexpected character should raise error."""
        parser = CobolComputeParser(auto_declare=True)
        with pytest.raises(CobolParseError, match="Unexpected character"):
            parser.parse("COMPUTE TOTAL = A @ B.")

    def test_unmatched_parenthesis(self) -> None:
        """Unmatched parenthesis should raise error."""
        parser = CobolComputeParser(auto_declare=True)
        with pytest.raises(CobolParseError, match="Expected '\\)'"):
            parser.parse("COMPUTE R = (A + B.")

    def test_error_position(self) -> None:
        """Error should include position information."""
        parser = CobolComputeParser(auto_declare=True)
        try:
            parser.parse("COMPUTE R = A @@ B.")
        except CobolParseError as e:
            assert e.line == 1
            assert e.column > 0
            assert "Unexpected character" in str(e)


class TestComputeStatement:
    """Tests for full COMPUTE statement parsing."""

    def test_simple_compute(self) -> None:
        """Parse simple COMPUTE without rounding."""
        symbols = SymbolTable()
        symbols.define("TOTALE", "9(7)V99")
        symbols.define("IMPORTO", "9(5)V99")
        symbols.define("ALIQUOTA", "9V9(4)")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE TOTALE = IMPORTO * ALIQUOTA.")

        assert result.target == "TOTALE"
        assert result.rounded is False
        # Non-ROUNDED COBOL wraps in RoundingOp with DOWN mode (truncation)
        assert isinstance(result.expression, RoundingOp)
        assert result.expression.mode == RoundingMode.DOWN
        # The inner operand should be the BinaryOp
        assert isinstance(result.expression.operand, BinaryOp)

    def test_compute_rounded(self) -> None:
        """Parse COMPUTE with ROUNDED keyword."""
        symbols = SymbolTable()
        symbols.define("TOTALE", "9(7)V99")
        symbols.define("IMPORTO", "9(5)V99")
        symbols.define("ALIQUOTA", "9V9(4)")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE TOTALE ROUNDED = (IMPORTO * ALIQUOTA) / 3.")

        assert result.target == "TOTALE"
        assert result.rounded is True
        assert result.scale == 2  # From TOTALE's PIC V99
        assert isinstance(result.expression, RoundingOp)
        assert result.expression.mode == RoundingMode.HALF_UP

    def test_compute_scale_from_target(self) -> None:
        """Rounding scale should come from target variable's PIC."""
        symbols = SymbolTable()
        symbols.define("RESULT", "9(5)V9(4)")  # 4 decimal places
        symbols.define("A", "9(5)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE RESULT ROUNDED = A / 3.")

        assert result.scale == 4
        assert result.expression.scale == 4


class TestPennyDriftScenario:
    """Integration test: Parser + SymbolicEngine for penny drift detection.

    This is the main scenario from the mission specification:
    Parse COBOL: "COMPUTE RESULT ROUNDED = AMOUNT * 0.22"
    Compare with Java-style truncation and detect penny drift.

    Note: We use DECIMAL arithmetic with different rounding modes to keep
    tests fast. Full FLOAT64 tests would require longer timeouts.
    """

    def test_vat_calculation_penny_drift(self) -> None:
        """Parse COBOL VAT calculation and detect penny drift.

        Uses division by 7 to guarantee rounding differences, since
        1/7 = 0.142857142857... is a repeating decimal.

        COBOL: COMPUTE RESULT ROUNDED = AMOUNT / 7 (HALF_UP)
        Java:  result = (int)(amount / 7.0 * 100) / 100.0 (truncation/DOWN)
        """
        # Setup symbol table (Data Division) with constrained range
        symbols = SymbolTable()
        symbols.define("RESULT", "9(3)V99")  # Smaller to help Z3
        symbols.define("AMOUNT", "9(3)V99")  # Constrained range

        # Parse COBOL statement - use division which creates repeating decimals
        parser = CobolComputeParser(symbols)
        cobol_result = parser.parse("COMPUTE RESULT ROUNDED = AMOUNT / 7.")

        # Extract the COBOL expression (includes HALF_UP rounding)
        cobol_expr = cobol_result.expression

        # Build Java-style expression (same arithmetic, but truncation)
        # Create amount variable with explicit small range for faster Z3 solving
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

        # Verify equivalence
        engine = SymbolicEngine(timeout_ms=10000)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=[amount],
        )

        # Should find penny drift (HALF_UP vs DOWN)
        assert not result.is_equivalent, "Expected to detect penny drift"
        assert result.counter_example is not None

        # Display the result
        print("\n" + "=" * 60)
        print("PENNY DRIFT DETECTION: Division by 7 Scenario")
        print("=" * 60)
        print("COBOL: COMPUTE RESULT ROUNDED = AMOUNT / 7  (HALF_UP)")
        print("Java:  result = truncate(amount / 7.0)      (DOWN)")
        print("-" * 60)
        print(result.describe())

    def test_division_by_3_penny_drift(self) -> None:
        """Parse COBOL division by 3 and detect penny drift.

        COBOL: COMPUTE QUOTIENT ROUNDED = DIVIDEND / 3. (HALF_UP)
        Java:  quotient = (int)(dividend / 3.0 * 100) / 100.0 (truncation)

        Division by 3 produces repeating decimals where rounding mode matters.
        Uses HybridEngine to avoid Z3 timeout on division constraints.
        """
        # Setup symbol table with small ranges for fast Z3 solving
        symbols = SymbolTable()
        symbols.define("QUOTIENT", "9(3)V99")
        symbols.define("DIVIDEND", "9(3)V99")

        # Parse COBOL statement
        parser = CobolComputeParser(symbols)
        cobol_result = parser.parse("COMPUTE QUOTIENT ROUNDED = DIVIDEND / 3.")

        cobol_expr = cobol_result.expression

        # Build Java expression (truncation) with explicit small range
        dividend = Variable(
            name="DIVIDEND",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                ),
            ),
        )
        java_expr = (dividend / Constant(value=Decimal("3"))).round(
            2, RoundingMode.DOWN
        )

        # Use HybridEngine - falls back to fuzzer if Z3 times out
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
        engine = HybridEngine(config)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=[dividend],
        )

        assert not result.is_equivalent, "Expected penny drift for division by 3"
        assert result.counter_example is not None

        print("\n" + "=" * 60)
        print("PENNY DRIFT DETECTION: Division by 3")
        print("=" * 60)
        print("COBOL: COMPUTE QUOTIENT ROUNDED = DIVIDEND / 3  (HALF_UP)")
        print("Java:  quotient = truncate(dividend / 3.0)      (DOWN)")
        print("-" * 60)
        print(result.describe())

    def test_complex_expression_drift(self) -> None:
        """Parse complex COBOL expression and verify against Java-style truncation.

        COBOL: COMPUTE TOTAL ROUNDED = (PRICE * QTY - DISCOUNT) / TAX.
        """
        # Setup symbol table with small ranges
        symbols = SymbolTable()
        symbols.define("TOTAL", "9(3)V99")
        symbols.define("PRICE", "9(2)V99")
        symbols.define("QTY", "9(2)")
        symbols.define("DISCOUNT", "9(2)V99")
        symbols.define("TAX", "9V99")

        # Parse COBOL
        parser = CobolComputeParser(symbols)
        cobol_result = parser.parse(
            "COMPUTE TOTAL ROUNDED = (PRICE * QTY - DISCOUNT) / TAX."
        )

        cobol_expr = cobol_result.expression

        # Build Java-style expression with explicit small ranges
        price = Variable(
            name="PRICE",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("1.00"), max_value=Decimal("50.00")),
            ),
        )
        qty = Variable(
            name="QTY",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("1"), max_value=Decimal("10")),
            ),
        )
        discount = Variable(
            name="DISCOUNT",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("0.00"), max_value=Decimal("20.00")),
            ),
        )
        tax = Variable(
            name="TAX",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("1.10"), max_value=Decimal("1.25")),
            ),
        )

        java_expr = ((price * qty - discount) / tax).round(2, RoundingMode.DOWN)

        # Shared inputs
        inputs = [price, qty, discount, tax]

        # Verify
        engine = SymbolicEngine(timeout_ms=10000)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=inputs,
        )

        assert not result.is_equivalent, "Expected drift in complex expression"
        assert result.counter_example is not None

        print("\n" + "=" * 60)
        print("PENNY DRIFT DETECTION: Complex Expression")
        print("=" * 60)
        print("COBOL: COMPUTE TOTAL ROUNDED = (PRICE * QTY - DISCOUNT) / TAX")
        print("-" * 60)
        print(result.describe())


class TestEquivalentExpressions:
    """Test that parser produces correct results for equivalent expressions."""

    def test_same_rounding_mode_equivalent(self) -> None:
        """Expressions with same rounding mode should be equivalent."""
        symbols = SymbolTable()
        symbols.define("A", "9(5)V99")
        symbols.define("B", "9(5)V99")

        parser = CobolComputeParser(symbols)
        expr1 = parser.parse_expression("A + B")

        # Build equivalent expression manually
        a = symbols.lookup("A")
        b = symbols.lookup("B")
        expr2 = a + b

        engine = SymbolicEngine()
        result = engine.verify_equivalence(
            expr_a=expr1,
            expr_b=expr2,
            shared_inputs=[a, b],
        )

        assert result.is_equivalent, f"Expressions should be equivalent: {result}"

    def test_constant_folding_equivalent(self) -> None:
        """Constant expressions should evaluate correctly."""
        parser = CobolComputeParser(auto_declare=True)

        expr1 = parser.parse_expression("2 + 3")
        expr2 = parser.parse_expression("5")

        # Both are constants, verify they evaluate to same value
        # Using engine verification (overkill but demonstrates integration)
        engine = SymbolicEngine()
        result = engine.verify_equivalence(
            expr_a=expr1,
            expr_b=expr2,
            shared_inputs=[],
        )

        assert result.is_equivalent, "2 + 3 should equal 5"


class TestFunctionParsing:
    """Tests for COBOL intrinsic function parsing."""

    def test_parse_function_numval(self) -> None:
        """Parse FUNCTION NUMVAL with single argument."""
        symbols = SymbolTable()
        symbols.define("WS-INPUT", "9(9)V99")
        symbols.define("WS-RESULT", "9(9)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE WS-RESULT = FUNCTION NUMVAL(WS-INPUT).")

        assert result.target == "WS-RESULT"
        # Expression should contain a FunctionCall
        from verify_cbl.ir import FunctionCall, RoundingOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, FunctionCall)
        assert result.expression.operand.function_name == "NUMVAL"
        assert len(result.expression.operand.arguments) == 1

    def test_parse_function_numval_in_expression(self) -> None:
        """Parse FUNCTION NUMVAL as part of larger expression."""
        symbols = SymbolTable()
        symbols.define("WS-INPUT", "9(9)V99")
        symbols.define("WS-RESULT", "9(9)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE WS-RESULT = FUNCTION NUMVAL(WS-INPUT) * 0.22.")

        from verify_cbl.ir import FunctionCall, RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)
        # Left side should be the FUNCTION call
        assert isinstance(result.expression.operand.left, FunctionCall)
        assert result.expression.operand.left.function_name == "NUMVAL"

    def test_parse_function_abs(self) -> None:
        """Parse FUNCTION ABS with single argument."""
        symbols = SymbolTable()
        symbols.define("WS-DELTA", "S9(9)V99")
        symbols.define("WS-RESULT", "9(9)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE WS-RESULT = FUNCTION ABS(WS-DELTA).")

        from verify_cbl.ir import FunctionCall, RoundingOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, FunctionCall)
        assert result.expression.operand.function_name == "ABS"

    def test_parse_function_annuity(self) -> None:
        """Parse FUNCTION ANNUITY with two arguments."""
        symbols = SymbolTable()
        symbols.define("INTEREST", "9V9(6)")
        symbols.define("NO-OF-PERIODS", "9(3)")
        symbols.define("PAYMENT-FACTOR", "9(9)V9(8)")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE PAYMENT-FACTOR = FUNCTION ANNUITY((INTEREST / 12) NO-OF-PERIODS)."
        )

        from verify_cbl.ir import FunctionCall, RoundingOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, FunctionCall)
        assert result.expression.operand.function_name == "ANNUITY"
        assert len(result.expression.operand.arguments) == 2

    def test_parse_function_integer(self) -> None:
        """Parse FUNCTION INTEGER with single argument."""
        symbols = SymbolTable()
        symbols.define("WS-DECIMAL", "9(9)V99")
        symbols.define("WS-INT-RESULT", "9(9)")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE WS-INT-RESULT = FUNCTION INTEGER(WS-DECIMAL).")

        from verify_cbl.ir import FunctionCall, RoundingOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, FunctionCall)
        assert result.expression.operand.function_name == "INTEGER"

    def test_function_numval_verification(self) -> None:
        """Verify FUNCTION NUMVAL is equivalent to pass-through in Z3."""
        symbols = SymbolTable()
        symbols.define("WS-INPUT", "9(5)V99")
        symbols.define("WS-RESULT", "9(5)V99")

        parser = CobolComputeParser(symbols)
        cobol_result = parser.parse("COMPUTE WS-RESULT = FUNCTION NUMVAL(WS-INPUT).")

        # For NUMVAL, the result should equal the input (pass-through)
        input_var = Variable(
            name="WS-INPUT",
            type_=NumericType.DECIMAL,
            constraints=[RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("1000"))],
        )

        # Expected: just the input variable with same rounding
        expected_expr = RoundingOp(operand=input_var, scale=2, mode=RoundingMode.DOWN)

        engine = SymbolicEngine(timeout_ms=2000)
        result = engine.verify_equivalence(
            cobol_result.expression, expected_expr, [input_var]
        )

        assert result.is_equivalent, f"NUMVAL should be pass-through: {result}"

    def test_function_abs_verification(self) -> None:
        """Verify FUNCTION ABS works correctly with Z3."""
        symbols = SymbolTable()
        symbols.define("WS-DELTA", "S9(5)V99")
        symbols.define("WS-RESULT", "9(5)V99")

        parser = CobolComputeParser(symbols)
        cobol_result = parser.parse("COMPUTE WS-RESULT = FUNCTION ABS(WS-DELTA).")

        # Create the input variable
        delta_var = Variable(
            name="WS-DELTA",
            type_=NumericType.DECIMAL,
            constraints=[RangeConstraint(min_value=Decimal("-1000"), max_value=Decimal("1000"))],
        )

        # Expected: abs(delta) with rounding
        expected_expr = RoundingOp(operand=delta_var.abs(), scale=2, mode=RoundingMode.DOWN)

        engine = SymbolicEngine(timeout_ms=2000)
        result = engine.verify_equivalence(
            cobol_result.expression, expected_expr, [delta_var]
        )

        assert result.is_equivalent, f"ABS function should match: {result}"

    def test_loan_calculation_with_numval(self) -> None:
        """Test loan-style calculation similar to COBLOAN example."""
        symbols = SymbolTable()
        symbols.define("LOAN-AMOUNT-IN", "9(9)V99")
        symbols.define("INTEREST-IN", "9V9(6)")
        symbols.define("LOAN-AMOUNT", "9(9)V99")
        symbols.define("INTEREST", "9V9(6)")

        parser = CobolComputeParser(symbols)

        # Parse NUMVAL conversion
        result1 = parser.parse("COMPUTE LOAN-AMOUNT = FUNCTION NUMVAL(LOAN-AMOUNT-IN).")
        result2 = parser.parse("COMPUTE INTEREST = FUNCTION NUMVAL(INTEREST-IN).")

        from verify_cbl.ir import FunctionCall, RoundingOp
        assert isinstance(result1.expression.operand, FunctionCall)
        assert result1.expression.operand.function_name == "NUMVAL"
        assert isinstance(result2.expression.operand, FunctionCall)
        assert result2.expression.operand.function_name == "NUMVAL"


class TestArraySubscripts:
    """Tests for COBOL array subscript handling.

    COBOL allows array subscripts like VALUE-AMOUNT(COUNTER) or BUFFER-ARRAY(ALL).
    The parser should skip subscripts since the formula is the same regardless of index.
    """

    def test_subscript_in_target_with_space(self) -> None:
        """Parse COMPUTE with subscript in target variable (space before paren)."""
        symbols = SymbolTable()
        symbols.define("VALUE-AMOUNT", "9(7)V99")
        symbols.define("COUNTER", "9(2)")
        symbols.define("INPUT-1", "9(5)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE VALUE-AMOUNT (COUNTER) = INPUT-1 * 2.")

        assert result.target == "VALUE-AMOUNT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)

    def test_subscript_in_target_no_space(self) -> None:
        """Parse COMPUTE with subscript in target variable (no space)."""
        symbols = SymbolTable()
        symbols.define("VALUE-AMOUNT", "9(7)V99")
        symbols.define("COUNTER", "9(2)")
        symbols.define("INPUT-1", "9(5)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE VALUE-AMOUNT(COUNTER) = INPUT-1 * 2.")

        assert result.target == "VALUE-AMOUNT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)

    def test_subscript_in_expression(self) -> None:
        """Parse COMPUTE with subscript in expression variable."""
        symbols = SymbolTable()
        symbols.define("RESULT", "9(7)V99")
        symbols.define("BUFFER-ARRAY", "9(5)V99")
        symbols.define("INDEX", "9(2)")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE RESULT = BUFFER-ARRAY(INDEX) * 0.10.")

        assert result.target == "RESULT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)

    def test_subscript_all_keyword(self) -> None:
        """Parse COMPUTE with subscript containing ALL keyword."""
        symbols = SymbolTable()
        symbols.define("PAYMENT", "9(9)V99")
        symbols.define("VALUE-AMOUNT", "9(7)V99")
        symbols.define("INTEREST", "9V9(6)")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE PAYMENT = VALUE-AMOUNT(ALL) * INTEREST.")

        assert result.target == "PAYMENT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)

    def test_subscript_numeric_literal(self) -> None:
        """Parse COMPUTE with numeric subscript."""
        symbols = SymbolTable()
        symbols.define("RESULT", "9(7)V99")
        symbols.define("ARRAY-VAR", "9(5)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE RESULT = ARRAY-VAR(1) + ARRAY-VAR(2).")

        assert result.target == "RESULT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)

    def test_subscript_with_function(self) -> None:
        """Parse COMPUTE with subscript inside FUNCTION call."""
        symbols = SymbolTable()
        symbols.define("VALUE-AMOUNT", "9(7)V99")
        symbols.define("COUNTER", "9(2)")
        symbols.define("INPUT-1", "X(10)")  # Alphanumeric for NUMVAL input

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE VALUE-AMOUNT (COUNTER) = FUNCTION NUMVAL(INPUT-1)."
        )

        assert result.target == "VALUE-AMOUNT"
        from verify_cbl.ir import FunctionCall, RoundingOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, FunctionCall)
        assert result.expression.operand.function_name == "NUMVAL"

    def test_multiple_subscripts_in_expression(self) -> None:
        """Parse COMPUTE with multiple subscripted variables."""
        symbols = SymbolTable()
        symbols.define("RESULT", "9(9)V99")
        symbols.define("ARR-A", "9(5)V99")
        symbols.define("ARR-B", "9(5)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE RESULT = ARR-A(1) + ARR-B(2) + ARR-A(3).")

        assert result.target == "RESULT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        # ARR-A(1) + ARR-B(2) + ARR-A(3) should parse as ((A+B)+A)
        assert isinstance(result.expression.operand, BinaryOp)

    def test_nested_subscript_expression(self) -> None:
        """Parse subscript containing arithmetic expression."""
        symbols = SymbolTable()
        symbols.define("RESULT", "9(7)V99")
        symbols.define("DATA-ARRAY", "9(5)V99")
        symbols.define("I", "9(2)")

        parser = CobolComputeParser(symbols)
        # Subscript like (I + 1) should be skipped
        result = parser.parse("COMPUTE RESULT = DATA-ARRAY(I + 1) * 2.")

        assert result.target == "RESULT"
        from verify_cbl.ir import RoundingOp, BinaryOp
        assert isinstance(result.expression, RoundingOp)
        assert isinstance(result.expression.operand, BinaryOp)
