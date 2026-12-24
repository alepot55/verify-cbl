"""Tests for the compare module.

Tests the statement matching, verification, fix suggestions,
and report generation functionality.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from verify_cbl.compare import (
    CompareReport,
    CompareReportGenerator,
    FixSuggestion,
    FixType,
    MatchedPair,
    MatchResult,
    StatementMatcher,
    generate_fix_suggestion,
)
from verify_cbl.compare.matcher import MatchConfidence, VerificationDetail
from verify_cbl.ir import NumericType, RangeConstraint, RoundingMode, Variable
from verify_cbl.parsers import SymbolTable
from verify_cbl.scanners import DataDivisionScanner, JavaStatementExtractor
from verify_cbl.scanners.java_extractor import JavaArithmeticStatement


INDUSTRIAL_CASES_DIR = Path(__file__).parent / "industrial_cases"


class TestMatchConfidence:
    """Tests for MatchConfidence enum."""

    def test_confidence_ordering(self) -> None:
        """HIGH should be better (lower value) than NONE."""
        assert MatchConfidence.HIGH.value < MatchConfidence.MEDIUM.value
        assert MatchConfidence.MEDIUM.value < MatchConfidence.LOW.value
        assert MatchConfidence.LOW.value < MatchConfidence.NONE.value


class TestMatchedPair:
    """Tests for MatchedPair dataclass."""

    def test_create_matched_pair(self) -> None:
        """Create a basic matched pair."""
        pair = MatchedPair(
            cobol_statement="COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B.",
            cobol_line=10,
            java_statement=None,
            java_line=None,
            confidence=MatchConfidence.NONE,
            target_cobol="WS-TOTAL",
            target_java=None,
        )

        assert pair.cobol_statement == "COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B."
        assert pair.cobol_line == 10
        assert pair.confidence == MatchConfidence.NONE
        assert pair.target_cobol == "WS-TOTAL"

    def test_matched_pair_with_java(self) -> None:
        """Create a matched pair with Java statement."""
        java_stmt = JavaArithmeticStatement(
            line_number=25,
            line_content="double total = a + b;",
            target="total",
            expression="a + b",
            is_bigdecimal=False,
            rounding_mode=None,
            inferred_cobol_vars={"WS-A", "WS-B"},
        )

        pair = MatchedPair(
            cobol_statement="COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B.",
            cobol_line=10,
            java_statement=java_stmt,
            java_line=25,
            confidence=MatchConfidence.HIGH,
            target_cobol="WS-TOTAL",
            target_java="total",
            shared_vars={"WS-A", "WS-B"},
        )

        assert pair.java_statement is not None
        assert pair.java_line == 25
        assert pair.confidence == MatchConfidence.HIGH
        assert pair.shared_vars == {"WS-A", "WS-B"}


class TestStatementMatcher:
    """Tests for StatementMatcher class."""

    def test_matcher_initialization(self) -> None:
        """Test matcher initialization with config."""
        matcher = StatementMatcher(
            z3_timeout_ms=1000,
            fuzzing_iterations=10_000,
            java_rounding=RoundingMode.DOWN,
        )

        assert matcher.z3_timeout_ms == 1000
        assert matcher.fuzzing_iterations == 10_000
        assert matcher.java_rounding == RoundingMode.DOWN

    def test_extract_cobol_vars(self) -> None:
        """Test variable extraction from COBOL statement."""
        matcher = StatementMatcher()

        stmt = "COMPUTE WS-TOTAL ROUNDED = WS-AMOUNT * WS-RATE."
        vars_set = matcher._extract_cobol_vars(stmt)

        assert "WS-TOTAL" in vars_set
        assert "WS-AMOUNT" in vars_set
        assert "WS-RATE" in vars_set
        # Keywords should not be included
        assert "COMPUTE" not in vars_set
        assert "ROUNDED" not in vars_set

    def test_extract_cobol_vars_complex(self) -> None:
        """Test variable extraction from complex statement."""
        matcher = StatementMatcher()

        stmt = "COMPUTE WS-NET ROUNDED = WS-GROSS - WS-TAX - WS-DEDUCT."
        vars_set = matcher._extract_cobol_vars(stmt)

        assert vars_set == {"WS-NET", "WS-GROSS", "WS-TAX", "WS-DEDUCT"}

    def test_build_shared_inputs(self) -> None:
        """Test building shared input variables."""
        matcher = StatementMatcher()

        symbols = SymbolTable()
        symbols.define("WS-AMOUNT", "9(5)V99")
        symbols.define("WS-RATE", "9V9(4)")

        pair = MatchedPair(
            cobol_statement="COMPUTE WS-TOTAL ROUNDED = WS-AMOUNT * WS-RATE.",
            cobol_line=1,
            java_statement=None,
            java_line=None,
            confidence=MatchConfidence.NONE,
            target_cobol="WS-TOTAL",
            target_java=None,
        )

        shared_inputs = matcher._build_shared_inputs(pair, symbols)

        # Should have variables for AMOUNT, RATE, TOTAL
        var_names = {v.name for v in shared_inputs}
        assert "WS-AMOUNT" in var_names
        assert "WS-RATE" in var_names
        assert "WS-TOTAL" in var_names

    def test_detect_java_rounding_half_up(self) -> None:
        """Test detecting HALF_UP rounding in Java."""
        matcher = StatementMatcher()

        java_stmt = JavaArithmeticStatement(
            line_number=1,
            line_content="total.setScale(2, RoundingMode.HALF_UP);",
            target="total",
            expression="amount * rate",
            is_bigdecimal=True,
            rounding_mode="HALF_UP",
            inferred_cobol_vars=set(),
        )

        mode = matcher._detect_java_rounding(java_stmt)
        assert mode == RoundingMode.HALF_UP

    def test_detect_java_rounding_down(self) -> None:
        """Test detecting DOWN rounding in Java."""
        matcher = StatementMatcher()

        java_stmt = JavaArithmeticStatement(
            line_number=1,
            line_content="total.setScale(2, RoundingMode.DOWN);",
            target="total",
            expression="amount * rate",
            is_bigdecimal=True,
            rounding_mode="DOWN",
            inferred_cobol_vars=set(),
        )

        mode = matcher._detect_java_rounding(java_stmt)
        assert mode == RoundingMode.DOWN

    def test_normalize_java_expression_multiply(self) -> None:
        """Test normalizing BigDecimal multiply to infix."""
        matcher = StatementMatcher()

        java_stmt = JavaArithmeticStatement(
            line_number=1,
            line_content="BigDecimal total = amount.multiply(rate);",
            target="total",
            expression="amount.multiply(rate)",
            is_bigdecimal=True,
            rounding_mode=None,
            inferred_cobol_vars=set(),
        )

        normalized = matcher._normalize_java_expression(java_stmt)
        assert "amount * rate" in normalized

    def test_normalize_java_expression_divide(self) -> None:
        """Test normalizing BigDecimal divide to infix."""
        matcher = StatementMatcher()

        java_stmt = JavaArithmeticStatement(
            line_number=1,
            line_content="BigDecimal result = amount.divide(divisor);",
            target="result",
            expression="amount.divide(divisor)",
            is_bigdecimal=True,
            rounding_mode=None,
            inferred_cobol_vars=set(),
        )

        normalized = matcher._normalize_java_expression(java_stmt)
        assert "amount / divisor" in normalized


class TestVerificationDetail:
    """Tests for VerificationDetail dataclass."""

    def test_create_verification_detail(self) -> None:
        """Create a basic verification detail."""
        pair = MatchedPair(
            cobol_statement="COMPUTE WS-TOTAL = WS-A + WS-B.",
            cobol_line=10,
            java_statement=None,
            java_line=None,
            confidence=MatchConfidence.NONE,
            target_cobol="WS-TOTAL",
            target_java=None,
        )

        detail = VerificationDetail(
            matched_pair=pair,
            is_equivalent=True,
            drift_detected=False,
        )

        assert detail.is_equivalent is True
        assert detail.drift_detected is False
        assert detail.counter_example is None

    def test_verification_with_drift(self) -> None:
        """Create verification detail with detected drift."""
        pair = MatchedPair(
            cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMT * 0.22.",
            cobol_line=10,
            java_statement=None,
            java_line=20,
            confidence=MatchConfidence.HIGH,
            target_cobol="WS-TAX",
            target_java="tax",
        )

        detail = VerificationDetail(
            matched_pair=pair,
            is_equivalent=False,
            drift_detected=True,
            counter_example={"WS-AMT": Decimal("45.45")},
            cobol_result=Decimal("10.00"),
            java_result=Decimal("9.99"),
            drift_amount=Decimal("0.01"),
            verification_method="formal",
        )

        assert detail.is_equivalent is False
        assert detail.drift_detected is True
        assert detail.drift_amount == Decimal("0.01")
        assert detail.verification_method == "formal"


class TestMatchResult:
    """Tests for MatchResult dataclass."""

    def test_create_match_result(self) -> None:
        """Create a basic match result."""
        result = MatchResult()

        assert result.matched_pairs == []
        assert result.unmatched_cobol == []
        assert result.unmatched_java == []
        assert result.verifications == []
        assert result.summary == {}

    def test_match_result_with_summary(self) -> None:
        """Create match result with summary stats."""
        result = MatchResult(
            summary={
                "total_cobol": 10,
                "total_java": 8,
                "matched": 7,
                "equivalent": 5,
                "drift_detected": 2,
            }
        )

        assert result.summary["total_cobol"] == 10
        assert result.summary["drift_detected"] == 2


class TestFixSuggestion:
    """Tests for FixSuggestion and generate_fix_suggestion."""

    def test_create_fix_suggestion(self) -> None:
        """Create a basic fix suggestion."""
        fix = FixSuggestion(
            fix_type=FixType.ADD_ROUNDING,
            description="Add HALF_UP rounding",
            original_code="double tax = amount * 0.22;",
            suggested_code="BigDecimal tax = amount.multiply(new BigDecimal(\"0.22\")).setScale(2, RoundingMode.HALF_UP);",
            line_number=25,
            confidence=85,
        )

        assert fix.fix_type == FixType.ADD_ROUNDING
        assert fix.line_number == 25
        assert fix.confidence == 85
        assert "HALF_UP" in fix.suggested_code

    def test_fix_type_enum(self) -> None:
        """Test FixType enum values."""
        assert FixType.ADD_ROUNDING
        assert FixType.CHANGE_ROUNDING
        assert FixType.USE_BIGDECIMAL
        assert FixType.ADD_SCALE
        assert FixType.MANUAL_REVIEW

    def test_generate_fix_no_drift(self) -> None:
        """No fix should be generated if no drift detected."""
        pair = MatchedPair(
            cobol_statement="COMPUTE WS-TOTAL = WS-A + WS-B.",
            cobol_line=10,
            java_statement=None,
            java_line=20,
            confidence=MatchConfidence.HIGH,
            target_cobol="WS-TOTAL",
            target_java="total",
        )

        detail = VerificationDetail(
            matched_pair=pair,
            is_equivalent=True,
            drift_detected=False,
        )

        fix = generate_fix_suggestion(detail)
        assert fix is None


class TestIntegrationWithIndustrialCases:
    """Integration tests using industrial test cases."""

    @pytest.fixture
    def payroll_cobol_path(self) -> Path:
        """Path to payroll COBOL file."""
        return INDUSTRIAL_CASES_DIR / "case1_payroll_complex.cbl"

    @pytest.fixture
    def payroll_java_wrong_path(self) -> Path:
        """Path to payroll Java file with errors."""
        return INDUSTRIAL_CASES_DIR / "case1_payroll_wrong.java"

    @pytest.fixture
    def payroll_java_correct_path(self) -> Path:
        """Path to payroll Java file (correct)."""
        return INDUSTRIAL_CASES_DIR / "case1_payroll_correct.java"

    def test_scan_cobol_payroll(self, payroll_cobol_path: Path) -> None:
        """Test scanning payroll COBOL file."""
        scanner = DataDivisionScanner()
        result = scanner.scan_file(str(payroll_cobol_path))

        # Should find all variables
        var_names = {v.name for v in result.variables}
        assert "WS-REGULAR-HOURS" in var_names
        assert "WS-TOTAL-GROSS" in var_names
        assert "WS-NET-PAY" in var_names

    def test_extract_java_payroll(self, payroll_java_wrong_path: Path) -> None:
        """Test extracting Java statements from payroll file."""
        extractor = JavaStatementExtractor()
        result = extractor.extract_file(str(payroll_java_wrong_path))

        # Should find arithmetic statements
        assert len(result.statements) > 0

        # Check for known statements
        targets = {s.target for s in result.statements}
        assert "lordoOrdinario" in targets or any("lordo" in t.lower() for t in targets)

    def test_matcher_with_payroll_files(
        self,
        payroll_cobol_path: Path,
        payroll_java_wrong_path: Path,
    ) -> None:
        """Test matching payroll COBOL and Java statements."""
        import re

        # Scan COBOL
        scanner = DataDivisionScanner()
        cobol_result = scanner.scan_file(str(payroll_cobol_path))

        # Extract COMPUTE statements - handle multi-line
        content = payroll_cobol_path.read_text()

        # Join continuation lines first
        lines = content.split("\n")
        compute_statements = []
        current_stmt = ""
        current_line = 0

        for i, line in enumerate(lines, 1):
            # Skip comment lines (column 7 = *)
            if len(line) > 6 and line[6] == "*":
                continue

            # Get the code part (columns 8-72)
            code = line[7:72] if len(line) > 7 else ""

            if "COMPUTE" in code.upper():
                current_stmt = code.strip()
                current_line = i
            elif current_stmt and not code.strip().startswith("0"):
                current_stmt += " " + code.strip()

            if current_stmt and "." in current_stmt:
                compute_statements.append((current_stmt, current_line))
                current_stmt = ""

        # Extract Java
        java_extractor = JavaStatementExtractor()
        java_result = java_extractor.extract_file(str(payroll_java_wrong_path))

        # Create matcher
        matcher = StatementMatcher(
            z3_timeout_ms=2000,
            fuzzing_iterations=10_000,
        )

        # Match statements
        matched = matcher.match_statements(cobol_result, java_result, compute_statements)

        # The matcher creates MatchedPair for each COBOL statement (even unmatched)
        # Check that we found COBOL statements
        assert len(compute_statements) > 0, "Should find COBOL COMPUTE statements"

        # Check that matcher processed them
        assert len(matched) == len(compute_statements), "Matcher should return pair for each COBOL stmt"


class TestCompareReportGenerator:
    """Tests for CompareReportGenerator."""

    def test_generator_initialization(self) -> None:
        """Test report generator initialization."""
        # CompareReportGenerator takes no constructor args
        generator = CompareReportGenerator()
        assert generator is not None

    def test_generate_empty_report(self) -> None:
        """Test generating report with no results."""
        generator = CompareReportGenerator()

        result = MatchResult(
            summary={
                "total_cobol": 0,
                "total_java": 0,
                "matched": 0,
                "equivalent": 0,
                "drift_detected": 0,
            }
        )

        report = generator.generate(
            result,
            cobol_file="test.cbl",
            java_file="Test.java",
        )

        assert isinstance(report, CompareReport)
        assert report.cobol_file == "test.cbl"
        assert report.java_file == "Test.java"

    def test_generate_report_with_transactions(self) -> None:
        """Test generating report with transaction count."""
        generator = CompareReportGenerator()

        result = MatchResult(
            summary={
                "total_cobol": 5,
                "total_java": 5,
                "matched": 5,
                "equivalent": 3,
                "drift_detected": 2,
            }
        )

        report = generator.generate(
            result,
            cobol_file="payroll.cbl",
            java_file="Payroll.java",
            transactions_per_year=500_000,
        )

        assert report.summary["transactions_per_year"] == 500_000


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
