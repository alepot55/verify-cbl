"""Tests for BigDecimalSimplifier.

This module tests the conversion of Java BigDecimal method chains
to arithmetic notation for Z3 verification.
"""

import pytest

from verify_cbl.parsers.bigdecimal_simplifier import (
    BigDecimalSimplifier,
    SimplificationResult,
    SimplifierConfig,
)


class TestSimplificationResult:
    """Tests for SimplificationResult dataclass."""

    def test_default_values(self) -> None:
        result = SimplificationResult(simplified_code="a + b")
        assert result.simplified_code == "a + b"
        assert result.rounding_mode is None
        assert result.scale is None
        assert result.constants_replaced == []

    def test_with_rounding_info(self) -> None:
        result = SimplificationResult(
            simplified_code="(a + b)",
            rounding_mode="HALF_UP",
            scale=2,
            constants_replaced=["1", "0"],
        )
        assert result.rounding_mode == "HALF_UP"
        assert result.scale == 2
        assert result.constants_replaced == ["1", "0"]


class TestSimplifierConfig:
    """Tests for SimplifierConfig defaults."""

    def test_defaults(self) -> None:
        config = SimplifierConfig()
        assert config.handle_pow_intvalue is True
        assert config.preserve_setscale_info is True
        assert config.max_iterations == 20

    def test_custom_config(self) -> None:
        config = SimplifierConfig(
            handle_pow_intvalue=False,
            max_iterations=10,
        )
        assert config.handle_pow_intvalue is False
        assert config.max_iterations == 10


class TestMethodChainSimplification:
    """Tests for BigDecimal method chain simplification."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_add(self, simplifier: BigDecimalSimplifier) -> None:
        code = "a.add(b)"
        result = simplifier.simplify(code)
        assert "(a + b)" in result.simplified_code

    def test_subtract(self, simplifier: BigDecimalSimplifier) -> None:
        code = "a.subtract(b)"
        result = simplifier.simplify(code)
        assert "(a - b)" in result.simplified_code

    def test_multiply(self, simplifier: BigDecimalSimplifier) -> None:
        code = "a.multiply(b)"
        result = simplifier.simplify(code)
        assert "(a * b)" in result.simplified_code

    def test_divide(self, simplifier: BigDecimalSimplifier) -> None:
        code = "a.divide(b)"
        result = simplifier.simplify(code)
        assert "(a / b)" in result.simplified_code

    def test_pow(self, simplifier: BigDecimalSimplifier) -> None:
        code = "base.pow(exp)"
        result = simplifier.simplify(code)
        assert "(base ** exp)" in result.simplified_code

    def test_chained_add_multiply(self, simplifier: BigDecimalSimplifier) -> None:
        """Test: a.add(b).multiply(c) → ((a + b) * c)"""
        code = "a.add(b).multiply(c)"
        result = simplifier.simplify(code)
        # Should have nested parens preserving left-to-right evaluation
        assert "+" in result.simplified_code
        assert "*" in result.simplified_code

    def test_chained_three_operations(self, simplifier: BigDecimalSimplifier) -> None:
        """Test: a.add(b).add(c).multiply(d) → (((a + b) + c) * d)"""
        code = "a.add(b).add(c).multiply(d)"
        result = simplifier.simplify(code)
        simplified = result.simplified_code
        # Count operators
        assert simplified.count('+') == 2
        assert simplified.count('*') == 1

    def test_nested_calls(self, simplifier: BigDecimalSimplifier) -> None:
        """Test nested argument: a.add(b.multiply(c))"""
        code = "a.add(b.multiply(c))"
        result = simplifier.simplify(code)
        simplified = result.simplified_code
        assert '+' in simplified
        assert '*' in simplified

    def test_complex_expression(self, simplifier: BigDecimalSimplifier) -> None:
        """Test: amount.subtract(fee).multiply(rate)"""
        code = "amount.subtract(fee).multiply(rate)"
        result = simplifier.simplify(code)
        simplified = result.simplified_code
        assert 'amount' in simplified
        assert 'fee' in simplified
        assert 'rate' in simplified
        assert '-' in simplified
        assert '*' in simplified


class TestConstantReplacement:
    """Tests for BigDecimal constant replacement."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_bigdecimal_one(self, simplifier: BigDecimalSimplifier) -> None:
        code = "amount.add(BigDecimal.ONE)"
        result = simplifier.simplify(code)
        assert "BigDecimal.ONE" not in result.simplified_code
        assert "1" in result.simplified_code
        assert "1" in result.constants_replaced

    def test_bigdecimal_zero(self, simplifier: BigDecimalSimplifier) -> None:
        code = "amount.add(BigDecimal.ZERO)"
        result = simplifier.simplify(code)
        assert "BigDecimal.ZERO" not in result.simplified_code
        assert "0" in result.constants_replaced

    def test_bigdecimal_ten(self, simplifier: BigDecimalSimplifier) -> None:
        code = "amount.divide(BigDecimal.TEN)"
        result = simplifier.simplify(code)
        assert "BigDecimal.TEN" not in result.simplified_code
        assert "10" in result.constants_replaced

    def test_new_bigdecimal_string(self, simplifier: BigDecimalSimplifier) -> None:
        """Test: new BigDecimal("0.22") → 0.22"""
        code = 'amount.multiply(new BigDecimal("0.22"))'
        result = simplifier.simplify(code)
        assert 'new BigDecimal' not in result.simplified_code
        assert '0.22' in result.simplified_code

    def test_bigdecimal_valueof(self, simplifier: BigDecimalSimplifier) -> None:
        """Test: BigDecimal.valueOf(x) → x"""
        code = "amount.add(BigDecimal.valueOf(tax))"
        result = simplifier.simplify(code)
        assert "BigDecimal.valueOf" not in result.simplified_code
        assert "tax" in result.simplified_code


class TestSetScaleExtraction:
    """Tests for setScale() rounding mode extraction."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_final_setscale_half_up(self, simplifier: BigDecimalSimplifier) -> None:
        code = "amount.multiply(rate).setScale(2, RoundingMode.HALF_UP)"
        result = simplifier.simplify(code)
        assert result.rounding_mode == "HALF_UP"
        assert result.scale == 2
        # setScale should be removed from simplified code
        assert ".setScale" not in result.simplified_code

    def test_final_setscale_down(self, simplifier: BigDecimalSimplifier) -> None:
        code = "amount.multiply(rate).setScale(4, RoundingMode.DOWN)"
        result = simplifier.simplify(code)
        assert result.rounding_mode == "DOWN"
        assert result.scale == 4

    def test_multiple_setscale_uses_final(self, simplifier: BigDecimalSimplifier) -> None:
        """When there are multiple setScale calls, use the FINAL one."""
        code = "amount.divide(count, 20, RoundingMode.HALF_UP).setScale(2, RoundingMode.DOWN)"
        result = simplifier.simplify(code)
        # Final setScale has DOWN, which should be extracted
        assert result.rounding_mode == "DOWN"
        assert result.scale == 2

    def test_missing_setscale(self, simplifier: BigDecimalSimplifier) -> None:
        code = "amount.multiply(rate)"
        result = simplifier.simplify(code)
        assert result.rounding_mode is None
        assert result.scale is None

    def test_setscale_removed_from_output(self, simplifier: BigDecimalSimplifier) -> None:
        code = "a.setScale(2, RoundingMode.HALF_UP)"
        result = simplifier.simplify(code)
        assert ".setScale" not in result.simplified_code


class TestPowIntValue:
    """Tests for .pow() with intValue() handling."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_fix_pow_with_variable(self, simplifier: BigDecimalSimplifier) -> None:
        code = "base.pow(years)"
        fixed = simplifier.fix_pow_with_variable(code)
        assert ".pow(years.intValue())" in fixed

    def test_pow_already_has_intvalue(self, simplifier: BigDecimalSimplifier) -> None:
        code = "base.pow(years.intValue())"
        fixed = simplifier.fix_pow_with_variable(code)
        # Should not double-wrap
        assert fixed == code

    def test_pow_with_literal_number(self, simplifier: BigDecimalSimplifier) -> None:
        code = "base.pow(2)"
        fixed = simplifier.fix_pow_with_variable(code)
        # Numbers should stay as-is (no .intValue())
        assert "intValue" not in fixed

    def test_pow_disabled_in_config(self) -> None:
        config = SimplifierConfig(handle_pow_intvalue=False)
        simplifier = BigDecimalSimplifier(config)
        code = "base.pow(years)"
        fixed = simplifier.fix_pow_with_variable(code)
        # Should NOT add intValue when disabled
        assert ".intValue()" not in fixed


class TestLLMOutputCleaning:
    """Tests for LLM output cleaning."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_remove_markdown_code_block(self, simplifier: BigDecimalSimplifier) -> None:
        output = "```java\nBigDecimal tax = amount.multiply(rate);\n```"
        cleaned = simplifier.clean_llm_output(output)
        assert "```" not in cleaned
        assert "BigDecimal tax" in cleaned

    def test_extract_after_arrow(self, simplifier: BigDecimalSimplifier) -> None:
        output = "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22. → BigDecimal tax = amount.multiply(rate);"
        cleaned = simplifier.clean_llm_output(output)
        assert "COMPUTE" not in cleaned
        assert "BigDecimal tax" in cleaned

    def test_skip_cobol_lines(self, simplifier: BigDecimalSimplifier) -> None:
        output = "COMPUTE WS-TAX = 100.\nBigDecimal tax = new BigDecimal(\"100\");"
        cleaned = simplifier.clean_llm_output(output)
        assert "COMPUTE" not in cleaned
        assert "BigDecimal" in cleaned

    def test_empty_input(self, simplifier: BigDecimalSimplifier) -> None:
        assert simplifier.clean_llm_output("") == ""
        assert simplifier.clean_llm_output(None) is None  # type: ignore[arg-type]


class TestEdgeCases:
    """Tests for edge cases and error conditions."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_empty_code(self, simplifier: BigDecimalSimplifier) -> None:
        result = simplifier.simplify("")
        assert result.simplified_code == ""

    def test_no_bigdecimal_methods(self, simplifier: BigDecimalSimplifier) -> None:
        code = "int x = 5 + 3;"
        result = simplifier.simplify(code)
        assert result.simplified_code == code

    def test_malformed_method_call(self, simplifier: BigDecimalSimplifier) -> None:
        """Test handling of incomplete method call (missing closing paren)."""
        code = "a.add(b"  # Missing closing paren
        result = simplifier.simplify(code)
        # Should not crash, returns original
        assert "add" in result.simplified_code

    def test_deeply_nested_parens(self, simplifier: BigDecimalSimplifier) -> None:
        """Test deeply nested parentheses."""
        code = "a.add(b.add(c.add(d)))"
        result = simplifier.simplify(code)
        simplified = result.simplified_code
        # Should have multiple + operations
        assert simplified.count('+') >= 2

    def test_divide_with_scale_and_rounding(self, simplifier: BigDecimalSimplifier) -> None:
        """Test divide with extra parameters (scale, rounding mode)."""
        code = "amount.divide(count, 10, RoundingMode.HALF_UP)"
        result = simplifier.simplify(code)
        # Should extract just 'amount / count', ignoring extra params
        assert '/' in result.simplified_code
        assert 'amount' in result.simplified_code
        assert 'count' in result.simplified_code


class TestIntegration:
    """Integration tests with realistic BigDecimal expressions."""

    @pytest.fixture
    def simplifier(self) -> BigDecimalSimplifier:
        return BigDecimalSimplifier()

    def test_vat_calculation(self, simplifier: BigDecimalSimplifier) -> None:
        """COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22"""
        code = 'amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP)'
        result = simplifier.simplify(code)
        assert '0.22' in result.simplified_code
        assert 'amount' in result.simplified_code
        assert '*' in result.simplified_code
        assert result.rounding_mode == "HALF_UP"
        assert result.scale == 2

    def test_compound_interest(self, simplifier: BigDecimalSimplifier) -> None:
        """COMPUTE FACTOR ROUNDED = (1 + RATE) ** YEARS"""
        code = "BigDecimal.ONE.add(rate).pow(years.intValue()).setScale(8, RoundingMode.HALF_UP)"
        result = simplifier.simplify(code)
        assert '**' in result.simplified_code
        assert result.rounding_mode == "HALF_UP"

    def test_payroll_deduction(self, simplifier: BigDecimalSimplifier) -> None:
        """Complex payroll calculation."""
        code = "grossPay.subtract(tax).subtract(insurance).setScale(2, RoundingMode.DOWN)"
        result = simplifier.simplify(code)
        assert result.simplified_code.count('-') == 2
        assert result.rounding_mode == "DOWN"

    def test_division_with_intermediate_precision(
        self, simplifier: BigDecimalSimplifier
    ) -> None:
        """Division with high intermediate precision, final rounding."""
        code = "total.divide(count, 20, RoundingMode.HALF_UP).setScale(2, RoundingMode.DOWN)"
        result = simplifier.simplify(code)
        # Final setScale should be DOWN
        assert result.rounding_mode == "DOWN"
        assert result.scale == 2
        assert '/' in result.simplified_code
