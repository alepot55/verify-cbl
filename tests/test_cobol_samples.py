"""
Tests for representative COBOL programs.

These tests parse real-world COBOL COMPUTE statements and verify
that the engine correctly detects penny drift scenarios.
"""

from decimal import Decimal
from pathlib import Path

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


SAMPLES_DIR = Path(__file__).parent / "cobol_samples"


class TestSimpleAddition:
    """Test Case 1: Simple addition/subtraction operations."""

    def test_addition_no_drift(self) -> None:
        """Simple addition should not produce penny drift."""
        symbols = SymbolTable()
        symbols.define("WS-AMOUNT-A", "9(5)V99")
        symbols.define("WS-AMOUNT-B", "9(5)V99")
        symbols.define("WS-RESULT", "9(6)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse("COMPUTE WS-RESULT = WS-AMOUNT-A + WS-AMOUNT-B.")

        # COBOL and Java addition with same rounding should be equivalent
        a = Variable(
            name="WS-AMOUNT-A",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0"), max_value=Decimal("99999.99")),),
        )
        b = Variable(
            name="WS-AMOUNT-B",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0"), max_value=Decimal("99999.99")),),
        )

        java_expr = (a + b).round(2, RoundingMode.DOWN)

        engine = SymbolicEngine(timeout_ms=5000)
        verification = engine.verify_equivalence(result.expression, java_expr, [a, b])

        assert verification.is_equivalent, "Addition should be equivalent"


class TestVATCalculation:
    """Test Case 2: VAT/IVA calculation (22%)."""

    def test_vat_22_percent_drift(self) -> None:
        """VAT at 22% should detect drift between COBOL HALF_UP and DOWN.

        Uses HybridEngine to avoid Z3 timeout on complex rounding constraints.
        """
        # Build expressions directly (without parsing) for cleaner test
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("100")),),
        )
        rate = Constant(value=Decimal("0.22"))

        # COBOL: HALF_UP rounding
        cobol_expr = (amount * rate).round(2, RoundingMode.HALF_UP)

        # Java: DOWN rounding (truncation)
        java_expr = (amount * rate).round(2, RoundingMode.DOWN)

        # Use HybridEngine - falls back to fuzzer if Z3 times out
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
        engine = HybridEngine(config)
        verification = engine.verify_equivalence(cobol_expr, java_expr, [amount])

        assert not verification.is_equivalent, "VAT calculation should show drift"
        assert verification.counter_example is not None


class TestDivisionByThree:
    """Test Case 3: Division by 3 (repeating decimal)."""

    def test_division_by_3_drift(self) -> None:
        """Division by 3 should produce penny drift.

        Uses HybridEngine to avoid Z3 timeout on division with repeating decimals.
        """
        # Build expressions directly for cleaner test
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("100")),),
        )
        divisor = Constant(value=Decimal("3"))

        # COBOL: HALF_UP rounding
        cobol_expr = (amount / divisor).round(2, RoundingMode.HALF_UP)

        # Java: DOWN rounding (truncation)
        java_expr = (amount / divisor).round(2, RoundingMode.DOWN)

        # Use HybridEngine - falls back to fuzzer if Z3 times out
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
        engine = HybridEngine(config)
        verification = engine.verify_equivalence(cobol_expr, java_expr, [amount])

        assert not verification.is_equivalent
        assert verification.counter_example is not None


class TestCompoundInterest:
    """Test Case 4: Compound interest with exponentiation."""

    def test_compound_interest_parsing(self) -> None:
        """Compound interest formula should parse correctly."""
        symbols = SymbolTable()
        symbols.define("WS-PRINCIPAL", "9(9)V99")
        symbols.define("WS-RATE", "9V9(6)")
        symbols.define("WS-YEARS", "9(2)")
        symbols.define("WS-FINAL-AMOUNT", "9(12)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-FINAL-AMOUNT ROUNDED = WS-PRINCIPAL * (1 + WS-RATE) ** WS-YEARS."
        )

        # Verify it parsed correctly
        assert result.target == "WS-FINAL-AMOUNT"
        assert result.rounded is True
        # Expression should contain a power operation
        expr_str = repr(result.expression)
        assert "**" in expr_str

    def test_exponentiation_drift(self) -> None:
        """Exponentiation with different rounding should show drift."""
        principal = Variable(
            name="P",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("1000"), max_value=Decimal("10000")),),
        )
        rate = Constant(value=Decimal("1.05"))  # 5% annual rate
        years = Constant(value=Decimal("5"))

        # COBOL: HALF_UP rounding
        cobol_expr = (principal * (rate ** years)).round(2, RoundingMode.HALF_UP)

        # Java: DOWN rounding
        java_expr = (principal * (rate ** years)).round(2, RoundingMode.DOWN)

        engine = SymbolicEngine(timeout_ms=10000)
        verification = engine.verify_equivalence(cobol_expr, java_expr, [principal])

        # Expect drift due to rounding mode difference
        assert not verification.is_equivalent


class TestInvoiceTotal:
    """Test Case 5: Invoice with discount and tax."""

    def test_invoice_calculation(self) -> None:
        """Complex invoice calculation should parse correctly."""
        symbols = SymbolTable()
        symbols.define("WS-UNIT-PRICE", "9(5)V99")
        symbols.define("WS-QUANTITY", "9(4)")
        symbols.define("WS-DISCOUNT-PCT", "9V99")
        symbols.define("WS-TAX-RATE", "9V9(4)")
        symbols.define("WS-GRAND-TOTAL", "9(10)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-GRAND-TOTAL ROUNDED = "
            "(WS-UNIT-PRICE * WS-QUANTITY) * "
            "(1 - WS-DISCOUNT-PCT) * (1 + WS-TAX-RATE)."
        )

        assert result.target == "WS-GRAND-TOTAL"
        assert result.rounded is True


class TestCurrencyConversion:
    """Test Case 6: Currency conversion."""

    def test_currency_conversion_precision(self) -> None:
        """Currency conversion should handle varying precision."""
        # EUR amount
        eur = Variable(
            name="eur",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("100"), max_value=Decimal("10000")),),
        )

        # USD rate (1.0850 - common EUR/USD rate)
        rate = Constant(value=Decimal("1.0850"))

        # COBOL with HALF_UP
        cobol_expr = (eur * rate).round(2, RoundingMode.HALF_UP)

        # Java with DOWN
        java_expr = (eur * rate).round(2, RoundingMode.DOWN)

        engine = SymbolicEngine(timeout_ms=10000)
        verification = engine.verify_equivalence(cobol_expr, java_expr, [eur])

        # Should detect drift
        assert not verification.is_equivalent


class TestPayrollDeduction:
    """Test Case 7: Payroll deductions."""

    def test_payroll_deduction_parsing(self) -> None:
        """Payroll deduction calculations should parse correctly."""
        symbols = SymbolTable()
        symbols.define("WS-GROSS-SALARY", "9(7)V99")
        symbols.define("WS-IRPEF-RATE", "9V99")
        symbols.define("WS-IRPEF-DEDUCT", "9(6)V99")
        symbols.define("WS-TAXABLE-BASE", "9(7)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-IRPEF-DEDUCT ROUNDED = WS-TAXABLE-BASE * WS-IRPEF-RATE."
        )

        assert result.target == "WS-IRPEF-DEDUCT"
        assert result.rounded is True


class TestLoanPayment:
    """Test Case 8: Loan payment calculation."""

    def test_loan_payment_formula(self) -> None:
        """Complex loan payment formula with exponentiation."""
        symbols = SymbolTable()
        symbols.define("WS-PRINCIPAL", "9(9)V99")
        symbols.define("WS-MONTHLY-RATE", "9V9(8)")
        symbols.define("WS-TERM-MONTHS", "9(3)")
        symbols.define("WS-MONTHLY-PMT", "9(7)V99")

        parser = CobolComputeParser(symbols)
        # Simplified version of PMT formula
        result = parser.parse(
            "COMPUTE WS-MONTHLY-PMT ROUNDED = "
            "WS-PRINCIPAL * WS-MONTHLY-RATE * "
            "(1 + WS-MONTHLY-RATE) ** WS-TERM-MONTHS."
        )

        assert "**" in repr(result.expression)


class TestInventoryValue:
    """Test Case 9: Inventory valuation."""

    def test_weighted_average_cost(self) -> None:
        """Weighted average cost calculation should parse."""
        symbols = SymbolTable()
        symbols.define("WS-TOTAL-COST", "9(10)V99")
        symbols.define("WS-TOTAL-QTY", "9(7)")
        symbols.define("WS-AVG-UNIT-COST", "9(5)V9(4)")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-AVG-UNIT-COST ROUNDED = WS-TOTAL-COST / WS-TOTAL-QTY."
        )

        assert result.target == "WS-AVG-UNIT-COST"
        assert result.scale == 4  # 4 decimal places from PIC


class TestCommissionCalc:
    """Test Case 10: Sales commission calculation."""

    def test_commission_calculation(self) -> None:
        """Commission calculation with rates should be equivalent with same rounding."""
        # Simple multiplication - should be equivalent with same rounding
        limit = Variable(
            name="limit",
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=Decimal("0"), max_value=Decimal("100000")),),
        )
        rate = Constant(value=Decimal("0.05"))

        # Both use HALF_UP
        cobol_expr = (limit * rate).round(2, RoundingMode.HALF_UP)
        java_expr = (limit * rate).round(2, RoundingMode.HALF_UP)

        engine = SymbolicEngine(timeout_ms=5000)
        verification = engine.verify_equivalence(cobol_expr, java_expr, [limit])

        # Same rounding mode should be equivalent
        assert verification.is_equivalent


class TestAllSamplesExist:
    """Verify all sample files exist."""

    @pytest.mark.parametrize("sample_num", range(1, 11))
    def test_sample_file_exists(self, sample_num: int) -> None:
        """Each sample file should exist."""
        pattern = f"{sample_num:02d}_*.cbl"
        matches = list(SAMPLES_DIR.glob(pattern))
        assert len(matches) == 1, f"Sample {sample_num} not found"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
