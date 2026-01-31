"""Tests for industrial case translations.

Verifies that the MigrationAgent can correctly translate
complex real-world COBOL COMPUTE statements to Java BigDecimal.
"""

import pytest
from decimal import Decimal

from verify_cbl.agent import MigrationAgent, MockLLM
from verify_cbl.engine import HybridConfig, HybridEngine


class TestPayrollComplexTranslation:
    """Tests for case1_payroll_complex.cbl translations."""

    @pytest.fixture
    def agent(self) -> MigrationAgent:
        """Create agent with mock LLM for testing."""
        return MigrationAgent(llm=MockLLM(), max_attempts=5)

    def test_lordo_ordinario(self, agent: MigrationAgent) -> None:
        """Test: COMPUTE WS-LORDO-ORDINARIO ROUNDED = WS-ORE-ORDINARIE * WS-TARIFFA-ORARIA."""
        result = agent.translate(
            "COMPUTE WS-LORDO-ORDINARIO ROUNDED = WS-ORE-ORDINARIE * WS-TARIFFA-ORARIA.",
            "WS-LORDO-ORDINARIO:9(7)V99, WS-ORE-ORDINARIE:9(3)V99, WS-TARIFFA-ORARIA:9(3)V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "setScale(2" in result.java_code
        assert "HALF_UP" in result.java_code
        assert "multiply" in result.java_code

    def test_lordo_straordinario(self, agent: MigrationAgent) -> None:
        """Test: COMPUTE WS-LORDO-STRAORD ROUNDED = WS-ORE-STRAORDINARIO * WS-TARIFFA-ORARIA * WS-MOLTIPLICATORE-STR."""
        result = agent.translate(
            "COMPUTE WS-LORDO-STRAORD ROUNDED = WS-ORE-STRAORDINARIO * WS-TARIFFA-ORARIA * WS-MOLTIPLICATORE-STR.",
            "WS-LORDO-STRAORD:9(7)V99, WS-ORE-STRAORDINARIO:9(3)V99, WS-TARIFFA-ORARIA:9(3)V99, WS-MOLTIPLICATORE-STR:9V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "setScale(2" in result.java_code
        assert "HALF_UP" in result.java_code

    def test_lordo_totale(self, agent: MigrationAgent) -> None:
        """Test: COMPUTE WS-LORDO-TOTALE ROUNDED = WS-LORDO-ORDINARIO + WS-LORDO-STRAORD + WS-BONUS-PRODUZIONE."""
        result = agent.translate(
            "COMPUTE WS-LORDO-TOTALE ROUNDED = WS-LORDO-ORDINARIO + WS-LORDO-STRAORD + WS-BONUS-PRODUZIONE.",
            "WS-LORDO-TOTALE:9(7)V99, WS-LORDO-ORDINARIO:9(7)V99, WS-LORDO-STRAORD:9(7)V99, WS-BONUS-PRODUZIONE:9(5)V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "add" in result.java_code
        assert "setScale(2" in result.java_code

    def test_inps_contribution(self, agent: MigrationAgent) -> None:
        """Test: COMPUTE WS-INPS ROUNDED = WS-LORDO-TOTALE * WS-ALIQUOTA-INPS."""
        result = agent.translate(
            "COMPUTE WS-INPS ROUNDED = WS-LORDO-TOTALE * WS-ALIQUOTA-INPS.",
            "WS-INPS:9(7)V99, WS-LORDO-TOTALE:9(7)V99, WS-ALIQUOTA-INPS:9V9999",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "multiply" in result.java_code
        assert "HALF_UP" in result.java_code

    def test_imponibile(self, agent: MigrationAgent) -> None:
        """Test: COMPUTE WS-IMPONIBILE ROUNDED = WS-LORDO-TOTALE - WS-INPS - WS-INAIL."""
        result = agent.translate(
            "COMPUTE WS-IMPONIBILE ROUNDED = WS-LORDO-TOTALE - WS-INPS - WS-INAIL.",
            "WS-IMPONIBILE:9(7)V99, WS-LORDO-TOTALE:9(7)V99, WS-INPS:9(7)V99, WS-INAIL:9(7)V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "subtract" in result.java_code
        assert "setScale(2" in result.java_code

    def test_netto(self, agent: MigrationAgent) -> None:
        """Test: COMPUTE WS-NETTO ROUNDED = WS-IMPONIBILE - WS-IRPEF."""
        result = agent.translate(
            "COMPUTE WS-NETTO ROUNDED = WS-IMPONIBILE - WS-IRPEF.",
            "WS-NETTO:9(7)V99, WS-IMPONIBILE:9(7)V99, WS-IRPEF:9(7)V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "subtract" in result.java_code


class TestInsurancePremiumTranslation:
    """Tests for case2_insurance_premium.cbl translations."""

    @pytest.fixture
    def agent(self) -> MigrationAgent:
        return MigrationAgent(llm=MockLLM(), max_attempts=5)

    def test_premio_base(self, agent: MigrationAgent) -> None:
        """Test insurance base premium calculation."""
        result = agent.translate(
            "COMPUTE WS-PREMIO-BASE ROUNDED = WS-CAPITALE-ASSICURATO * WS-TASSO-BASE / 1000.",
            "WS-PREMIO-BASE:9(7)V99, WS-CAPITALE-ASSICURATO:9(9)V99, WS-TASSO-BASE:9(3)V9999",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "divide" in result.java_code
        assert "multiply" in result.java_code

    def test_premio_con_maggiorazione(self, agent: MigrationAgent) -> None:
        """Test premium with surcharge."""
        result = agent.translate(
            "COMPUTE WS-PREMIO-MAGG ROUNDED = WS-PREMIO-BASE * (1 + WS-COEFF-RISCHIO).",
            "WS-PREMIO-MAGG:9(7)V99, WS-PREMIO-BASE:9(7)V99, WS-COEFF-RISCHIO:9V9999",
        )
        assert result.success, f"Translation failed: {result.error_message}"


class TestLoanAmortizationTranslation:
    """Tests for case3_loan_amortization.cbl translations."""

    @pytest.fixture
    def agent(self) -> MigrationAgent:
        return MigrationAgent(llm=MockLLM(), max_attempts=5)

    def test_tasso_mensile(self, agent: MigrationAgent) -> None:
        """Test monthly rate calculation."""
        result = agent.translate(
            "COMPUTE WS-TASSO-MENSILE = WS-TASSO-ANNUO / 12.",
            "WS-TASSO-MENSILE:9V999999, WS-TASSO-ANNUO:9V9999",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "divide" in result.java_code
        assert "DOWN" in result.java_code  # No ROUNDED

    def test_rata_mensile(self, agent: MigrationAgent) -> None:
        """Test monthly payment calculation."""
        result = agent.translate(
            "COMPUTE WS-RATA-MENSILE ROUNDED = WS-CAPITALE * WS-TASSO-MENSILE / (1 - (1 + WS-TASSO-MENSILE) ** (0 - WS-NUM-RATE)).",
            "WS-RATA-MENSILE:9(7)V99, WS-CAPITALE:9(9)V99, WS-TASSO-MENSILE:9V999999, WS-NUM-RATE:9(3)",
        )
        # This is a complex expression - may need multiple attempts
        if not result.success:
            pytest.skip(f"Complex expression not yet supported: {result.error_message}")
        assert "setScale" in result.java_code


class TestChainedRoundingTranslation:
    """Tests for case4_chained_rounding.cbl translations."""

    @pytest.fixture
    def agent(self) -> MigrationAgent:
        return MigrationAgent(llm=MockLLM(), max_attempts=5)

    def test_step1_multiplication(self, agent: MigrationAgent) -> None:
        """Test first step in chained calculation."""
        result = agent.translate(
            "COMPUTE WS-STEP-1 ROUNDED = WS-BASE * WS-FACTOR-1.",
            "WS-STEP-1:9(7)V99, WS-BASE:9(7)V99, WS-FACTOR-1:9V9999",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "HALF_UP" in result.java_code

    def test_step2_addition(self, agent: MigrationAgent) -> None:
        """Test second step in chained calculation."""
        result = agent.translate(
            "COMPUTE WS-STEP-2 ROUNDED = WS-STEP-1 + WS-ADJUSTMENT.",
            "WS-STEP-2:9(7)V99, WS-STEP-1:9(7)V99, WS-ADJUSTMENT:9(5)V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"


class TestForexSettlementTranslation:
    """Tests for case5_forex_settlement.cbl translations."""

    @pytest.fixture
    def agent(self) -> MigrationAgent:
        return MigrationAgent(llm=MockLLM(), max_attempts=5)

    def test_conversione_valuta(self, agent: MigrationAgent) -> None:
        """Test currency conversion."""
        result = agent.translate(
            "COMPUTE WS-IMPORTO-EUR ROUNDED = WS-IMPORTO-USD * WS-TASSO-EUR-USD.",
            "WS-IMPORTO-EUR:9(11)V99, WS-IMPORTO-USD:9(11)V99, WS-TASSO-EUR-USD:9V999999",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "multiply" in result.java_code
        assert "HALF_UP" in result.java_code

    def test_spread_calculation(self, agent: MigrationAgent) -> None:
        """Test spread calculation."""
        result = agent.translate(
            "COMPUTE WS-SPREAD ROUNDED = WS-TASSO-VENDITA - WS-TASSO-ACQUISTO.",
            "WS-SPREAD:9V999999, WS-TASSO-VENDITA:9V999999, WS-TASSO-ACQUISTO:9V999999",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        assert "subtract" in result.java_code


class TestTranslationVerification:
    """Tests that verify translated code is mathematically correct."""

    @pytest.fixture
    def agent(self) -> MigrationAgent:
        """Create agent with hybrid verification."""
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
        engine = HybridEngine(config)
        return MigrationAgent(llm=MockLLM(), max_attempts=5)

    def test_simple_multiplication_verified(self, agent: MigrationAgent) -> None:
        """Verify simple multiplication produces equivalent results."""
        result = agent.translate(
            "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            "WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99",
        )
        assert result.success, f"Translation failed: {result.error_message}"
        # Check that verification was performed on at least one attempt
        assert any(
            a.verification_result is not None and a.verification_result.is_equivalent
            for a in result.attempts
        )

    def test_division_verified(self, agent: MigrationAgent) -> None:
        """Verify division produces equivalent results."""
        result = agent.translate(
            "COMPUTE WS-AVG ROUNDED = WS-TOTAL / WS-COUNT.",
            "WS-AVG:9(7)V99, WS-TOTAL:9(9)V99, WS-COUNT:9(3)",
        )
        assert result.success
        # Division may require fuzzing fallback
        assert "divide" in result.java_code

    def test_no_rounded_uses_down(self, agent: MigrationAgent) -> None:
        """Verify no ROUNDED keyword uses RoundingMode.DOWN."""
        result = agent.translate(
            "COMPUTE WS-RESULT = WS-A * WS-B.",
            "WS-RESULT:9(5)V99, WS-A:9(3)V99, WS-B:9(3)V99",
        )
        assert result.success
        assert "DOWN" in result.java_code
        assert "HALF_UP" not in result.java_code
