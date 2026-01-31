"""Tests for the diagnostics module.

Tests error diagnosis strategies and the ErrorDiagnoser orchestrator.
"""

from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from verify_cbl.agent.diagnostics import (
    ChainedCalculationDiagnoser,
    DiagnosticContext,
    DiagnosticResult,
    ErrorDiagnoser,
    LargeDriftDiagnoser,
    MissingOperandDiagnoser,
    ParseErrorDiagnoser,
    PennyDriftDiagnoser,
    SmallDriftDiagnoser,
    WrongVariableDiagnoser,
)
from verify_cbl.agent.diagnostics.base import (
    extract_cobol_vars_from_expression,
    extract_java_vars_from_code,
    find_original_cobol_name,
)
from verify_cbl.agent.errors import ErrorCategory


class TestDiagnosticContext:
    """Tests for DiagnosticContext."""

    def test_expected_rounding_mode_with_rounded(self) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            has_rounded=True,
        )
        assert ctx.expected_rounding_mode == "HALF_UP"

    def test_expected_rounding_mode_without_rounded(self) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            has_rounded=False,
        )
        assert ctx.expected_rounding_mode == "DOWN"

    def test_drift_property_with_counter_example(self) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.01")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
        )
        assert ctx.drift == Decimal("0.01")

    def test_drift_property_without_counter_example(self) -> None:
        ctx = DiagnosticContext(java_code="", cobol_statement="")
        assert ctx.drift is None

    def test_missing_vars(self) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            cobol_vars={"amount", "rate", "tax"},
            java_vars={"amount", "rate"},
        )
        assert ctx.missing_vars == {"tax"}

    def test_extra_vars(self) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            cobol_vars={"amount", "rate"},
            java_vars={"amount", "rate", "extra"},
        )
        assert ctx.extra_vars == {"extra"}


class TestDiagnosticResult:
    """Tests for DiagnosticResult."""

    def test_as_tuple(self) -> None:
        result = DiagnosticResult(
            category=ErrorCategory.WRONG_ROUNDING,
            message="Wrong rounding",
            suggestions=["Use HALF_UP"],
        )
        cat, msg, sugg = result.as_tuple()
        assert cat == ErrorCategory.WRONG_ROUNDING
        assert msg == "Wrong rounding"
        assert sugg == ["Use HALF_UP"]


class TestExtractCobolVars:
    """Tests for extract_cobol_vars_from_expression."""

    def test_simple_expression(self) -> None:
        stmt = "COMPUTE WS-TAX = WS-AMOUNT * WS-RATE."
        vars_ = extract_cobol_vars_from_expression(stmt)
        assert "amount" in vars_
        assert "rate" in vars_

    def test_excludes_keywords(self) -> None:
        stmt = "COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B."
        vars_ = extract_cobol_vars_from_expression(stmt)
        assert "rounded" not in vars_
        assert "a" in vars_
        assert "b" in vars_

    def test_excludes_function_keywords(self) -> None:
        """FUNCTION and intrinsic function names should be excluded."""
        stmt = "COMPUTE WS-PAYMENT = WS-AMOUNT * FUNCTION ANNUITY((WS-RATE / 12) WS-PERIODS)."
        vars_ = extract_cobol_vars_from_expression(stmt)
        # Variables should be included
        assert "amount" in vars_
        assert "rate" in vars_
        assert "periods" in vars_
        # FUNCTION and function names should be excluded
        assert "function" not in vars_
        assert "annuity" not in vars_

    def test_excludes_numval_function(self) -> None:
        """FUNCTION NUMVAL should not be treated as variable."""
        stmt = "COMPUTE WS-AMOUNT = FUNCTION NUMVAL(WS-INPUT)."
        vars_ = extract_cobol_vars_from_expression(stmt)
        assert "input" in vars_
        assert "function" not in vars_
        assert "numval" not in vars_

    def test_no_equals_sign(self) -> None:
        stmt = "MOVE WS-A TO WS-B"
        vars_ = extract_cobol_vars_from_expression(stmt)
        assert len(vars_) == 0


class TestExtractJavaVars:
    """Tests for extract_java_vars_from_code."""

    def test_simple_expression(self) -> None:
        code = "amount.multiply(rate).setScale(2, RoundingMode.HALF_UP)"
        vars_ = extract_java_vars_from_code(code)
        assert "amount" in vars_
        assert "rate" in vars_

    def test_excludes_methods(self) -> None:
        code = "amount.add(tax).multiply(rate)"
        vars_ = extract_java_vars_from_code(code)
        assert "add" not in vars_
        assert "multiply" not in vars_
        assert "amount" in vars_
        assert "tax" in vars_
        assert "rate" in vars_


class TestFindOriginalCobolName:
    """Tests for find_original_cobol_name."""

    def test_finds_with_ws_prefix(self) -> None:
        stmt = "COMPUTE WS-AMOUNT-DUE = WS-TOTAL - WS-DISCOUNT."
        assert find_original_cobol_name("amountdue", stmt) == "WS-AMOUNT-DUE"

    def test_finds_simple_name(self) -> None:
        stmt = "COMPUTE TOTAL = AMOUNT + TAX."
        assert find_original_cobol_name("amount", stmt) == "AMOUNT"

    def test_returns_none_if_not_found(self) -> None:
        stmt = "COMPUTE WS-TAX = WS-AMOUNT * 0.22."
        assert find_original_cobol_name("notexist", stmt) is None


class TestParseErrorDiagnoser:
    """Tests for ParseErrorDiagnoser strategy."""

    @pytest.fixture
    def strategy(self) -> ParseErrorDiagnoser:
        return ParseErrorDiagnoser()

    def test_can_diagnose_with_parse_error(self, strategy: ParseErrorDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            parse_error="Syntax error at line 1",
        )
        assert strategy.can_diagnose(ctx) is True

    def test_cannot_diagnose_without_parse_error(self, strategy: ParseErrorDiagnoser) -> None:
        ctx = DiagnosticContext(java_code="", cobol_statement="")
        assert strategy.can_diagnose(ctx) is False

    def test_diagnose_variable_not_found(self, strategy: ParseErrorDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            parse_error="Variable 'amountCopy' not found",
            cobol_vars={"amount"},
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.VARIABLE_NOT_FOUND
        assert "amountCopy" in result.message

    def test_diagnose_generic_syntax_error(self, strategy: ParseErrorDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            parse_error="Unexpected token",
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.SYNTAX_ERROR


class TestMissingOperandDiagnoser:
    """Tests for MissingOperandDiagnoser strategy."""

    @pytest.fixture
    def strategy(self) -> MissingOperandDiagnoser:
        return MissingOperandDiagnoser()

    def test_can_diagnose_with_missing_vars(self, strategy: MissingOperandDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            cobol_vars={"amount", "rate"},
            java_vars={"amount"},
        )
        assert strategy.can_diagnose(ctx) is True

    def test_cannot_diagnose_without_missing_vars(
        self, strategy: MissingOperandDiagnoser
    ) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            cobol_vars={"amount"},
            java_vars={"amount"},
        )
        assert strategy.can_diagnose(ctx) is False

    def test_diagnose_missing_operand(self, strategy: MissingOperandDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="amount.multiply(rate)",
            cobol_statement="COMPUTE WS-RESULT = WS-AMOUNT * WS-RATE * WS-TAX.",
            cobol_vars={"amount", "rate", "tax"},
            java_vars={"amount", "rate"},
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.MISSING_OPERAND
        assert "tax" in result.message.lower() or "TAX" in result.message


class TestWrongVariableDiagnoser:
    """Tests for WrongVariableDiagnoser strategy."""

    @pytest.fixture
    def strategy(self) -> WrongVariableDiagnoser:
        return WrongVariableDiagnoser()

    def test_can_diagnose_with_extra_vars(self, strategy: WrongVariableDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-RESULT = WS-AMOUNT.",
            cobol_vars={"amount"},
            java_vars={"amount", "extra"},
        )
        assert strategy.can_diagnose(ctx) is True

    def test_excludes_target_variable(self, strategy: WrongVariableDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-RESULT = WS-AMOUNT.",
            cobol_vars={"amount"},
            java_vars={"amount", "result"},  # result is target, should be excluded
        )
        assert strategy.can_diagnose(ctx) is False

    def test_diagnose_wrong_variable(self, strategy: WrongVariableDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-RESULT = WS-AMOUNT.",
            cobol_vars={"amount"},
            java_vars={"amount", "wrongvar"},
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.WRONG_VARIABLE
        assert "wrongvar" in result.message


class TestLargeDriftDiagnoser:
    """Tests for LargeDriftDiagnoser strategy."""

    @pytest.fixture
    def strategy(self) -> LargeDriftDiagnoser:
        return LargeDriftDiagnoser()

    def test_can_diagnose_with_large_drift(self, strategy: LargeDriftDiagnoser) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("5.0")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
        )
        assert strategy.can_diagnose(ctx) is True

    def test_cannot_diagnose_with_small_drift(self, strategy: LargeDriftDiagnoser) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.01")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
        )
        assert strategy.can_diagnose(ctx) is False

    def test_diagnose_large_drift(self, strategy: LargeDriftDiagnoser) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("10.0")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.WRONG_OPERATOR


class TestChainedCalculationDiagnoser:
    """Tests for ChainedCalculationDiagnoser strategy."""

    @pytest.fixture
    def strategy(self) -> ChainedCalculationDiagnoser:
        return ChainedCalculationDiagnoser()

    def test_can_diagnose_chained_with_small_drift(
        self, strategy: ChainedCalculationDiagnoser
    ) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.05")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
            is_chained=True,
            chained_vars=["WS-STEP-1"],
        )
        assert strategy.can_diagnose(ctx) is True

    def test_cannot_diagnose_non_chained(
        self, strategy: ChainedCalculationDiagnoser
    ) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            is_chained=False,
        )
        assert strategy.can_diagnose(ctx) is False

    def test_diagnose_chained_calculation(
        self, strategy: ChainedCalculationDiagnoser
    ) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.02")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
            is_chained=True,
            chained_vars=["WS-STEP-1", "WS-STEP-2"],
            has_rounded=True,
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.CHAINED_CALCULATION
        assert "WS-STEP-1" in result.message


class TestSmallDriftDiagnoser:
    """Tests for SmallDriftDiagnoser strategy."""

    @pytest.fixture
    def strategy(self) -> SmallDriftDiagnoser:
        return SmallDriftDiagnoser()

    def test_can_diagnose_small_drift_not_chained(
        self, strategy: SmallDriftDiagnoser
    ) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.01")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
            is_chained=False,
        )
        assert strategy.can_diagnose(ctx) is True

    def test_cannot_diagnose_if_chained(self, strategy: SmallDriftDiagnoser) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.01")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="",
            verification_result=mock_result,
            is_chained=True,
        )
        assert strategy.can_diagnose(ctx) is False

    def test_diagnose_small_drift(self, strategy: SmallDriftDiagnoser) -> None:
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.01")

        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            verification_result=mock_result,
            has_rounded=True,
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.WRONG_ROUNDING
        assert "HALF_UP" in str(result.suggestions)


class TestPennyDriftDiagnoser:
    """Tests for PennyDriftDiagnoser fallback strategy."""

    @pytest.fixture
    def strategy(self) -> PennyDriftDiagnoser:
        return PennyDriftDiagnoser()

    def test_always_can_diagnose(self, strategy: PennyDriftDiagnoser) -> None:
        ctx = DiagnosticContext(java_code="", cobol_statement="")
        assert strategy.can_diagnose(ctx) is True

    def test_diagnose_generic_drift(self, strategy: PennyDriftDiagnoser) -> None:
        ctx = DiagnosticContext(
            java_code="",
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            has_rounded=False,
        )
        result = strategy.diagnose(ctx)
        assert result.category == ErrorCategory.PENNY_DRIFT
        assert "DOWN" in str(result.suggestions)


class TestErrorDiagnoser:
    """Tests for ErrorDiagnoser orchestrator."""

    @pytest.fixture
    def diagnoser(self) -> ErrorDiagnoser:
        return ErrorDiagnoser()

    def test_diagnose_parse_error(self, diagnoser: ErrorDiagnoser) -> None:
        result = diagnoser.diagnose(
            java_code="",
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            parse_error="Variable 'amountCopy' not found",
        )
        assert result.category == ErrorCategory.VARIABLE_NOT_FOUND

    def test_diagnose_missing_operand(self, diagnoser: ErrorDiagnoser) -> None:
        result = diagnoser.diagnose(
            java_code="amount.multiply(rate)",
            cobol_statement="COMPUTE WS-RESULT = WS-AMOUNT * WS-RATE * WS-TAX.",
        )
        assert result.category == ErrorCategory.MISSING_OPERAND

    def test_diagnose_tuple_returns_tuple(self, diagnoser: ErrorDiagnoser) -> None:
        cat, msg, sugg = diagnoser.diagnose_tuple(
            java_code="",
            cobol_statement="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            parse_error="Syntax error",
        )
        assert isinstance(cat, ErrorCategory)
        assert isinstance(msg, str)
        assert isinstance(sugg, list)

    def test_strategy_order_priority(self, diagnoser: ErrorDiagnoser) -> None:
        """Verify that missing operand takes priority over rounding issues."""
        mock_result = MagicMock()
        mock_result.counter_example.difference = Decimal("0.01")

        result = diagnoser.diagnose(
            java_code="amount.multiply(rate)",
            cobol_statement="COMPUTE WS-RESULT = WS-AMOUNT * WS-RATE * WS-TAX.",
            verification_result=mock_result,
        )
        # Missing operand should be detected before small drift
        assert result.category == ErrorCategory.MISSING_OPERAND

    def test_custom_strategies(self) -> None:
        """Test with custom strategy list."""
        custom_diagnoser = ErrorDiagnoser(strategies=[PennyDriftDiagnoser()])
        result = custom_diagnoser.diagnose(
            java_code="",
            cobol_statement="",
            parse_error="Some error",  # Would normally be caught by ParseErrorDiagnoser
        )
        # PennyDriftDiagnoser doesn't handle parse errors, so it should use fallback
        assert result.category == ErrorCategory.PENNY_DRIFT
