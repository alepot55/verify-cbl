"""Tests for the translation pipeline module.

Tests the pipeline phases and context objects.
"""

import pytest

from verify_cbl.agent.pipeline import (
    ChainedCalculationDetector,
    CobolParsingPhase,
    PhaseResult,
    PreValidationPhase,
    TranslationContext,
    VerificationContext,
)


class TestTranslationContext:
    """Tests for TranslationContext."""

    def test_default_values(self) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            cobol_vars="",
        )
        assert ctx.cobol_statement == "COMPUTE WS-TAX = WS-AMOUNT * 0.22."
        assert ctx.cobol_vars == ""
        assert ctx.current_attempt == 0
        assert ctx.max_attempts == 5
        assert ctx.attempts == []

    def test_expected_rounding_mode_half_up(self) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            cobol_vars="",
            has_rounded=True,
        )
        assert ctx.expected_rounding_mode == "HALF_UP"

    def test_expected_rounding_mode_down(self) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            cobol_vars="",
            has_rounded=False,
        )
        assert ctx.expected_rounding_mode == "DOWN"

    def test_is_first_attempt(self) -> None:
        ctx = TranslationContext(
            cobol_statement="",
            cobol_vars="",
            current_attempt=1,
        )
        assert ctx.is_first_attempt is True

        ctx.current_attempt = 2
        assert ctx.is_first_attempt is False

    def test_has_previous_error(self) -> None:
        from verify_cbl.agent.errors import ErrorCategory

        ctx = TranslationContext(
            cobol_statement="",
            cobol_vars="",
        )
        assert ctx.has_previous_error is False

        ctx.last_error_category = ErrorCategory.WRONG_ROUNDING
        assert ctx.has_previous_error is True


class TestPhaseResult:
    """Tests for PhaseResult."""

    def test_ok_result(self) -> None:
        result = PhaseResult.ok(key="value")
        assert result.success is True
        assert result.should_continue is True
        assert result.data == {"key": "value"}

    def test_fail_result(self) -> None:
        result = PhaseResult.fail("Something went wrong")
        assert result.success is False
        assert result.error_message == "Something went wrong"
        assert result.should_continue is False

    def test_fail_result_with_continue(self) -> None:
        result = PhaseResult.fail("Minor issue", should_continue=True)
        assert result.success is False
        assert result.should_continue is True

    def test_retry_result(self) -> None:
        result = PhaseResult.retry("Retry needed")
        assert result.success is False
        assert result.should_retry is True


class TestVerificationContext:
    """Tests for VerificationContext."""

    def test_default_values(self) -> None:
        ctx = VerificationContext(java_code="BigDecimal tax = amount.multiply(rate);")
        assert ctx.java_code == "BigDecimal tax = amount.multiply(rate);"
        assert ctx.java_expr is None
        assert ctx.parse_error is None
        assert ctx.verification_result is None
        assert ctx.small_drift_accepted is False


class TestPreValidationPhase:
    """Tests for PreValidationPhase."""

    @pytest.fixture
    def phase(self) -> PreValidationPhase:
        return PreValidationPhase()

    def test_valid_compute_statement(self, phase: PreValidationPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            cobol_vars="",
        )
        result = phase.execute(ctx)
        assert result.success is True
        assert ctx.has_rounded is False

    def test_valid_compute_with_rounded(self, phase: PreValidationPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            cobol_vars="",
        )
        result = phase.execute(ctx)
        assert result.success is True
        assert ctx.has_rounded is True

    def test_empty_statement(self, phase: PreValidationPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="",
            cobol_vars="",
        )
        result = phase.execute(ctx)
        assert result.success is False
        assert "empty" in result.error_message.lower()

    def test_missing_compute_keyword(self, phase: PreValidationPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="MOVE WS-A TO WS-B.",
            cobol_vars="",
        )
        result = phase.execute(ctx)
        assert result.success is False
        assert "COMPUTE" in result.error_message


class TestCobolParsingPhase:
    """Tests for CobolParsingPhase."""

    @pytest.fixture
    def phase(self) -> CobolParsingPhase:
        return CobolParsingPhase()

    def test_parse_simple_compute(self, phase: CobolParsingPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            cobol_vars="WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99",
        )
        result = phase.execute(ctx)
        assert result.success is True
        assert ctx.cobol_symbols is not None
        assert ctx.cobol_expr is not None
        assert ctx.cobol_target == "WS-TAX"

    def test_parse_with_empty_vars(self, phase: CobolParsingPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            cobol_vars="",
        )
        result = phase.execute(ctx)
        assert result.success is True
        # Parser should auto-declare variables

    def test_parse_invalid_statement(self, phase: CobolParsingPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE = MISSING TARGET",
            cobol_vars="",
        )
        result = phase.execute(ctx)
        assert result.success is False
        assert "parse" in result.error_message.lower() or "Failed" in result.error_message

    def test_builds_shared_inputs(self, phase: CobolParsingPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-RESULT = WS-A + WS-B.",
            cobol_vars="WS-RESULT:9(5)V99, WS-A:9(3)V99, WS-B:9(3)V99",
        )
        result = phase.execute(ctx)
        assert result.success is True
        assert len(ctx.shared_inputs) > 0

    def test_extracts_target_scale(self, phase: CobolParsingPhase) -> None:
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            cobol_vars="WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99",
        )
        result = phase.execute(ctx)
        assert result.success is True
        assert ctx.target_scale == 2  # V99 = 2 decimal places


class TestChainedCalculationDetector:
    """Tests for ChainedCalculationDetector."""

    @pytest.fixture
    def detector(self) -> ChainedCalculationDetector:
        return ChainedCalculationDetector()

    def test_detects_step_variable(self, detector: ChainedCalculationDetector) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-TOTAL = WS-STEP-1 + WS-STEP-2.")
        assert is_chained is True
        assert "WS-STEP-1" in vars_
        assert "WS-STEP-2" in vars_

    def test_detects_result_variable(self, detector: ChainedCalculationDetector) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-FINAL = WS-RESULT-1 * 2.")
        assert is_chained is True
        assert "WS-RESULT-1" in vars_

    def test_detects_temp_variable(self, detector: ChainedCalculationDetector) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-OUT = WS-TEMP-1 / 10.")
        assert is_chained is True
        assert "WS-TEMP-1" in vars_

    def test_detects_accum_variable(self, detector: ChainedCalculationDetector) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-TOTAL = WS-ACCUM + 100.")
        assert is_chained is True
        assert "WS-ACCUM" in vars_

    def test_detects_italian_variables(self, detector: ChainedCalculationDetector) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-NETTO = WS-LORDO - WS-INTERESSE.")
        assert is_chained is True
        assert "WS-LORDO" in vars_
        assert "WS-INTERESSE" in vars_

    def test_not_chained_simple_expression(
        self, detector: ChainedCalculationDetector
    ) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-TAX = WS-AMOUNT * 0.22.")
        assert is_chained is False
        assert len(vars_) == 0

    def test_not_chained_standard_variables(
        self, detector: ChainedCalculationDetector
    ) -> None:
        is_chained, vars_ = detector.detect("COMPUTE WS-TOTAL = WS-PRICE + WS-TAX.")
        assert is_chained is False
        assert len(vars_) == 0


class TestPipelineIntegration:
    """Integration tests for the pipeline."""

    def test_pre_validation_then_parsing(self) -> None:
        """Test that phases can be chained."""
        ctx = TranslationContext(
            cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            cobol_vars="WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99",
        )

        # Phase 1: Pre-validation
        pre_validation = PreValidationPhase()
        result1 = pre_validation.execute(ctx)
        assert result1.success is True
        assert ctx.has_rounded is True

        # Phase 2: COBOL parsing
        cobol_parsing = CobolParsingPhase()
        result2 = cobol_parsing.execute(ctx)
        assert result2.success is True
        assert ctx.cobol_expr is not None
        assert ctx.target_scale == 2

    def test_pipeline_stops_on_validation_failure(self) -> None:
        """Test that pipeline stops when validation fails."""
        ctx = TranslationContext(
            cobol_statement="MOVE WS-A TO WS-B.",  # Not a COMPUTE
            cobol_vars="",
        )

        pre_validation = PreValidationPhase()
        result = pre_validation.execute(ctx)
        assert result.success is False
        assert result.should_continue is False
