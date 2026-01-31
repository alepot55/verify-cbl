"""
Test scenarios replicating the PoC penny drift cases.

These tests validate that the new architecture can detect the same
penny drift issues demonstrated in poc_verify_final.py.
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


class TestDivisionScenario:
    """
    SCENARIO 1: Division between beneficiaries.

    Replicates PoC scenario: amount / 3 in COBOL vs Java
    """

    def test_division_by_3_rounding_drift(self) -> None:
        """
        Test COBOL ROUNDED vs truncation for division by 3.

        Uses DECIMAL only (avoids slow FP theory) to demonstrate
        that different rounding modes cause penny drift.

        Uses HybridEngine to avoid Z3 timeout on division constraints.

        Expected: SAT - should find cases where HALF_UP != DOWN
        """
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=[
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                )
            ],
        )

        divisor = Constant(value=Decimal("3"))

        # COBOL: round half up
        cobol_expr = (amount / divisor).round(2, RoundingMode.HALF_UP)

        # Java: truncation (simulated with DECIMAL for speed)
        java_expr = (amount / divisor).round(2, RoundingMode.DOWN)

        # Use HybridEngine - falls back to fuzzer if Z3 times out
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
        engine = HybridEngine(config)
        result = engine.verify_equivalence(cobol_expr, java_expr, [amount])

        # Should find divergence (ROUNDED vs truncation)
        assert not result.is_equivalent, "Expected to find penny drift"
        assert result.counter_example is not None
        print(f"\n{result.describe()}")

    def test_division_by_3_same_rounding(self) -> None:
        """
        Test COBOL vs Java division when using same rounding mode.

        If both use HALF_UP, should they still diverge due to FP errors?
        """
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=[
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                )
            ],
        )

        # COBOL: exact division, round half up
        cobol_expr = (amount / Constant(value=Decimal("3"))).round(2, RoundingMode.HALF_UP)

        # Java: FP division, also round half up
        java_amount = amount.with_type(NumericType.FLOAT64)
        java_expr = (
            java_amount / Constant(value=Decimal("3"), type_=NumericType.FLOAT64)
        ).round(2, RoundingMode.HALF_UP)

        engine = SymbolicEngine()
        result = engine.verify_equivalence(cobol_expr, java_expr, [amount])

        # May or may not find divergence - FP representation error is small
        print(f"\n{result.describe()}")


class TestVATScenario:
    """
    SCENARIO 2: VAT calculation at various rates.

    Tests multiplication with rates that can't be exactly represented in FP.
    """

    def test_vat_22_percent(self) -> None:
        """
        Test IVA 22% calculation.

        0.22 cannot be exactly represented in IEEE 754.
        0.22 ≈ 7926335344172073/36028797018963968
        """
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=[
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("1000.00"),
                )
            ],
        )

        vat_rate_decimal = Constant(value=Decimal("0.22"), type_=NumericType.DECIMAL)
        vat_rate_float = Constant(value=Decimal("0.22"), type_=NumericType.FLOAT64)

        # COBOL: exact multiplication
        cobol_expr = (amount * vat_rate_decimal).round(2, RoundingMode.HALF_UP)

        # Java: FP multiplication
        java_amount = amount.with_type(NumericType.FLOAT64)
        java_expr = (java_amount * vat_rate_float).round(2, RoundingMode.HALF_UP)

        engine = SymbolicEngine()
        result = engine.verify_equivalence(cobol_expr, java_expr, [amount])

        print(f"\n{result.describe()}")

    def test_vat_20_percent(self) -> None:
        """
        Test IVA 20% (1/5) - should be close to equivalent.

        0.20 = 1/5 is a simpler fraction, but still has FP representation issues.
        """
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=[
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("1000.00"),
                )
            ],
        )

        cobol_expr = (amount * Constant(value=Decimal("0.20"))).round(
            2, RoundingMode.HALF_UP
        )

        java_amount = amount.with_type(NumericType.FLOAT64)
        java_expr = (
            java_amount * Constant(value=Decimal("0.20"), type_=NumericType.FLOAT64)
        ).round(2, RoundingMode.HALF_UP)

        engine = SymbolicEngine()
        result = engine.verify_equivalence(cobol_expr, java_expr, [amount])

        print(f"\n{result.describe()}")


class TestExpressionOperators:
    """Test that expression operators work correctly."""

    def test_arithmetic_operators(self) -> None:
        """Test +, -, *, / operators on expressions."""
        a = Variable(name="a", type_=NumericType.DECIMAL)
        b = Variable(name="b", type_=NumericType.DECIMAL)
        c = Constant(value=Decimal("10"))

        # Test all operators
        add_expr = a + b
        sub_expr = a - b
        mul_expr = a * c
        div_expr = a / c

        assert repr(add_expr) == "(Var(a:decimal) + Var(b:decimal))"
        assert repr(sub_expr) == "(Var(a:decimal) - Var(b:decimal))"
        assert repr(mul_expr) == "(Var(a:decimal) * Const(10:decimal))"
        assert repr(div_expr) == "(Var(a:decimal) / Const(10:decimal))"

    def test_rounding_operator(self) -> None:
        """Test .round() method."""
        a = Variable(name="a")

        rounded = a.round(2, RoundingMode.HALF_UP)
        assert "round" in repr(rounded)

    def test_type_conversion(self) -> None:
        """Test .with_type() preserves structure."""
        a = Variable(name="a", type_=NumericType.DECIMAL)
        expr = (a / Constant(value=Decimal("3"))).round(2)

        float_expr = expr.with_type(NumericType.FLOAT64)
        assert float_expr.numeric_type == NumericType.FLOAT64


class TestVerificationResult:
    """Test the VerificationResult model."""

    def test_equivalent_result(self) -> None:
        """Test creating an equivalent result."""
        from verify_cbl import Severity, VerificationResult

        result = VerificationResult.equivalent(time_ms=100.5)

        assert result.is_equivalent
        assert result.counter_example is None
        assert result.severity == Severity.INFO
        assert result.verification_time_ms == 100.5

    def test_divergent_result(self) -> None:
        """Test creating a divergent result with counter-example."""
        from verify_cbl import CounterExample, Severity, VerificationResult

        ce = CounterExample(
            inputs={"amount": Decimal("2.25")},
            output_a=Decimal("0.50"),
            output_b=Decimal("0.49"),
        )

        result = VerificationResult.divergent(counter_example=ce)

        assert not result.is_equivalent
        assert result.counter_example == ce
        assert result.severity == Severity.CRITICAL  # 1 cent drift
        assert ce.difference_cents == 1


class TestOverflowDetection:
    """Test the overflow detection feature (P0.1 industrial fix)."""

    def test_overflow_detected_multiplication(self) -> None:
        """Test that multiplication overflow is detected.

        When two large numbers are multiplied, the result may exceed
        the target variable's PIC bounds.
        """
        from verify_cbl.engine import SymbolicEngine

        # PIC 9(3)V99 variables (max 999.99)
        a = Variable(
            name="a",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0"), max_value=Decimal("999.99")),),
        )
        b = Variable(
            name="b",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0"), max_value=Decimal("999.99")),),
        )

        # Expression: a * b
        expr = a * b

        engine = SymbolicEngine(timeout_ms=5000)

        # Target PIC 9(5)V99 (max 99999.99)
        # 999.99 * 999.99 = 999980.0001 > 99999.99 → OVERFLOW
        result = engine.check_overflow(
            expression=expr,
            shared_inputs=[a, b],
            target_min=Decimal("0"),
            target_max=Decimal("99999.99"),
        )

        assert result.overflow_possible, "Should detect potential overflow"
        assert result.overflow_direction == "high"
        assert result.result_value is not None
        assert result.result_value > Decimal("99999.99")

    def test_no_overflow_within_bounds(self) -> None:
        """Test that no overflow is reported when result fits in target."""
        from verify_cbl.engine import SymbolicEngine

        # PIC 9(2)V99 variable (max 99.99)
        a = Variable(
            name="a",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0"), max_value=Decimal("99.99")),),
        )

        # Expression: a * 2 (max 199.98)
        expr = a * Constant(value=Decimal("2"))

        engine = SymbolicEngine(timeout_ms=5000)

        # Target PIC 9(3)V99 (max 999.99) - plenty of room
        result = engine.check_overflow(
            expression=expr,
            shared_inputs=[a],
            target_min=Decimal("0"),
            target_max=Decimal("999.99"),
        )

        assert not result.overflow_possible, "Should not detect overflow when result fits"

    def test_negative_overflow_signed(self) -> None:
        """Test that negative overflow is detected for signed targets."""
        from verify_cbl.engine import SymbolicEngine

        # Signed variable: PIC S9(3)V99 (range -999.99 to 999.99)
        a = Variable(
            name="a",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("-999.99"), max_value=Decimal("999.99")),),
        )

        # Expression: a * -2 (can be -1999.98)
        expr = a * Constant(value=Decimal("-2"))

        engine = SymbolicEngine(timeout_ms=5000)

        # Unsigned target PIC 9(3)V99 (min 0) - negative values overflow low
        result = engine.check_overflow(
            expression=expr,
            shared_inputs=[a],
            target_min=Decimal("0"),
            target_max=Decimal("999.99"),
        )

        assert result.overflow_possible, "Should detect negative overflow"
        # Could be either high or low depending on Z3's choice
        assert result.result_value is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
