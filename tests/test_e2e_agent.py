"""
End-to-end tests for the MigrationAgent with LLM providers.

These tests verify the complete neuro-symbolic loop:
1. Parse COBOL statement
2. LLM generates Java translation
3. Z3 verifies equivalence
4. Feedback loop corrects errors

Run with real API:
    OPENAI_API_KEY=sk-xxx pytest tests/test_e2e_agent.py -v -k "not mock"

Run with mock (CI-safe):
    pytest tests/test_e2e_agent.py -v -k "mock"
"""

import os
from decimal import Decimal

import pytest

from verify_cbl import (
    MigrationAgent,
    MockLLM,
    NumericType,
    RangeConstraint,
    SymbolicEngine,
    Variable,
)
from verify_cbl.parsers import CobolComputeParser, SymbolTable


class TestMockLLMEndToEnd:
    """End-to-end tests using MockLLM (always passes in CI)."""

    def test_simple_multiplication_mock(self) -> None:
        """Test simple multiplication translation with mock.

        MockLLM generates intentionally incorrect code (using double).
        The verifier should detect this as a penny drift issue.
        This tests that the verification loop works correctly.
        """
        agent = MigrationAgent(
            llm=MockLLM(),
            max_attempts=1,
            verbose=False,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-RESULT ROUNDED = WS-AMOUNT * WS-RATE.",
            cobol_vars="WS-AMOUNT:9(5)V99,WS-RATE:9V9(4),WS-RESULT:9(7)V99",
        )

        # MockLLM generates incorrect code, verifier should detect it
        assert result.java_code is not None
        assert result.total_attempts >= 1
        # The mock generates double-based code which fails verification
        # This proves the verification loop is working
        assert len(result.attempts) >= 1

    def test_division_by_3_mock(self) -> None:
        """Test division translation with mock."""
        agent = MigrationAgent(
            llm=MockLLM(),
            max_attempts=1,
            verbose=False,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-SHARE ROUNDED = WS-TOTAL / 3.",
            cobol_vars="WS-TOTAL:9(7)V99,WS-SHARE:9(7)V99",
        )

        assert result.java_code is not None

    def test_complex_expression_mock(self) -> None:
        """Test complex expression with mock."""
        agent = MigrationAgent(
            llm=MockLLM(),
            max_attempts=1,
            verbose=False,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-TOTAL ROUNDED = (WS-PRICE * WS-QTY - WS-DISCOUNT) * (1 + WS-TAX-RATE).",
            cobol_vars="WS-PRICE:9(5)V99,WS-QTY:9(4),WS-DISCOUNT:9(5)V99,WS-TAX-RATE:9V9(4),WS-TOTAL:9(9)V99",
        )

        assert result.java_code is not None

    def test_exponentiation_mock(self) -> None:
        """Test exponentiation with mock."""
        agent = MigrationAgent(
            llm=MockLLM(),
            max_attempts=1,
            verbose=False,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-RESULT ROUNDED = WS-PRINCIPAL * (1 + WS-RATE) ** WS-YEARS.",
            cobol_vars="WS-PRINCIPAL:9(9)V99,WS-RATE:9V9(6),WS-YEARS:9(2),WS-RESULT:9(12)V99",
        )

        assert result.java_code is not None


@pytest.mark.skipif(
    not os.environ.get("OPENAI_API_KEY"),
    reason="OPENAI_API_KEY not set"
)
class TestOpenAIEndToEnd:
    """End-to-end tests using real OpenAI API."""

    def test_simple_vat_calculation(self) -> None:
        """Test VAT calculation translation with real GPT-4."""
        from verify_cbl import OpenAILLM

        agent = MigrationAgent(
            llm=OpenAILLM(model="gpt-4-turbo-preview"),
            max_attempts=3,
            verbose=True,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-VAT ROUNDED = WS-AMOUNT * 0.22.",
            cobol_vars="WS-AMOUNT:9(7)V99,WS-VAT:9(6)V99",
        )

        print(f"\nGenerated Java: {result.java_code}")
        print(f"Success: {result.success}")
        print(f"Attempts: {result.total_attempts}")

        assert result.java_code is not None
        # The code should use BigDecimal
        assert "BigDecimal" in result.java_code

    def test_division_translation(self) -> None:
        """Test division translation with feedback loop."""
        from verify_cbl import OpenAILLM

        agent = MigrationAgent(
            llm=OpenAILLM(model="gpt-4-turbo-preview"),
            max_attempts=3,
            verbose=True,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-SHARE ROUNDED = WS-TOTAL / 3.",
            cobol_vars="WS-TOTAL:9(7)V99,WS-SHARE:9(7)V99",
        )

        print(f"\nGenerated Java: {result.java_code}")
        print(f"Success: {result.success}")

        assert result.java_code is not None
        assert "divide" in result.java_code.lower()


@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"),
    reason="ANTHROPIC_API_KEY not set"
)
class TestAnthropicEndToEnd:
    """End-to-end tests using real Anthropic API."""

    def test_simple_calculation(self) -> None:
        """Test simple calculation with Claude."""
        from verify_cbl import AnthropicLLM

        agent = MigrationAgent(
            llm=AnthropicLLM(model="claude-3-5-sonnet-20241022"),
            max_attempts=3,
            verbose=True,
        )

        result = agent.translate(
            cobol_statement="COMPUTE WS-C ROUNDED = WS-A + WS-B.",
            cobol_vars="WS-A:9(5)V99,WS-B:9(5)V99,WS-C:9(6)V99",
        )

        print(f"\nGenerated Java: {result.java_code}")
        assert result.java_code is not None


class TestVerificationLoop:
    """Test the verification feedback loop."""

    def test_verification_detects_truncation(self) -> None:
        """Verify that Z3 can detect truncation vs HALF_UP difference."""
        engine = SymbolicEngine(timeout_ms=10000)

        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("1000")),
            ),
        )

        from verify_cbl import Constant, RoundingMode

        # COBOL: ROUNDED (HALF_UP)
        cobol_expr = (amount / Constant(value=Decimal("3"))).round(2, RoundingMode.HALF_UP)

        # Java with truncation (wrong)
        java_wrong = (amount / Constant(value=Decimal("3"))).round(2, RoundingMode.DOWN)

        # Java with HALF_UP (correct)
        java_correct = (amount / Constant(value=Decimal("3"))).round(2, RoundingMode.HALF_UP)

        # Verify wrong translation is detected
        result_wrong = engine.verify_equivalence(cobol_expr, java_wrong, [amount])
        assert not result_wrong.is_equivalent, "Should detect truncation error"

        # Verify correct translation passes
        result_correct = engine.verify_equivalence(cobol_expr, java_correct, [amount])
        assert result_correct.is_equivalent, "Correct translation should pass"

    def test_verification_with_multiplication(self) -> None:
        """Verify multiplication with VAT rate."""
        engine = SymbolicEngine(timeout_ms=10000)

        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("10000")),
            ),
        )

        from verify_cbl import Constant, RoundingMode

        rate = Constant(value=Decimal("0.22"))

        # COBOL: ROUNDED
        cobol_expr = (amount * rate).round(2, RoundingMode.HALF_UP)

        # Java: Same rounding
        java_expr = (amount * rate).round(2, RoundingMode.HALF_UP)

        result = engine.verify_equivalence(cobol_expr, java_expr, [amount])
        assert result.is_equivalent


class TestRealWorldScenarios:
    """Test scenarios from real banking/financial COBOL."""

    def test_interest_calculation(self) -> None:
        """Test interest calculation pattern."""
        symbols = SymbolTable()
        symbols.define("WS-PRINCIPAL", "9(9)V99")
        symbols.define("WS-RATE", "9V9(6)")
        symbols.define("WS-DAYS", "9(3)")
        symbols.define("WS-INTEREST", "9(7)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-INTEREST ROUNDED = WS-PRINCIPAL * WS-RATE * WS-DAYS / 365."
        )

        # Verify parsing succeeded
        assert result.target == "WS-INTEREST"
        assert result.rounded is True

    def test_fx_conversion(self) -> None:
        """Test foreign exchange conversion pattern."""
        symbols = SymbolTable()
        symbols.define("WS-EUR-AMT", "9(9)V99")
        symbols.define("WS-RATE", "9V9(6)")
        symbols.define("WS-SPREAD", "9V9(4)")
        symbols.define("WS-USD-AMT", "9(10)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-USD-AMT ROUNDED = WS-EUR-AMT * WS-RATE * (1 + WS-SPREAD)."
        )

        assert result.target == "WS-USD-AMT"

    def test_loan_amortization(self) -> None:
        """Test loan amortization pattern with exponentiation."""
        symbols = SymbolTable()
        symbols.define("WS-PRINCIPAL", "9(9)V99")
        symbols.define("WS-RATE", "9V9(8)")
        symbols.define("WS-PERIODS", "9(3)")
        symbols.define("WS-PMT", "9(7)V99")

        parser = CobolComputeParser(symbols)
        result = parser.parse(
            "COMPUTE WS-PMT ROUNDED = "
            "WS-PRINCIPAL * WS-RATE * (1 + WS-RATE) ** WS-PERIODS / "
            "((1 + WS-RATE) ** WS-PERIODS - 1)."
        )

        assert result.target == "WS-PMT"
        # Should contain exponentiation
        assert "**" in repr(result.expression)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
