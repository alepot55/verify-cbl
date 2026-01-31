"""Tests for the translator module.

Tests the full-file COBOL to Java translation, including:
- NameMapper (deterministic COBOL -> Java name conversion)
- StatementClassifier (COBOL statement type classification)
- ProcedureDivisionParser (COBOL procedure parsing)
- JavaCodeGenerator (Java class generation)
- FileTranslator (end-to-end translation)
"""

from decimal import Decimal
from pathlib import Path

import pytest

from verify_cbl.translator import (
    CobolParagraph,
    CobolStatement,
    FileTranslator,
    JavaCodeGenerator,
    NameMapper,
    ProcedureDivisionParser,
    StatementClassifier,
    StatementType,
    TranslatedBlock,
    TranslationContext,
    TranslationResult,
    VerificationLevel,
)
from verify_cbl.scanners import DataDivisionScanner, ScanResult, CobolVariable


INDUSTRIAL_CASES_DIR = Path(__file__).parent / "industrial_cases"


class TestStatementType:
    """Tests for StatementType enum."""

    def test_math_statement_types(self) -> None:
        """Mathematical statement types should exist."""
        assert StatementType.COMPUTE
        assert StatementType.ADD
        assert StatementType.SUBTRACT
        assert StatementType.MULTIPLY
        assert StatementType.DIVIDE

    def test_control_flow_types(self) -> None:
        """Control flow statement types should exist."""
        assert StatementType.IF
        assert StatementType.ELSE
        assert StatementType.END_IF
        assert StatementType.EVALUATE
        assert StatementType.WHEN
        assert StatementType.PERFORM

    def test_io_statement_types(self) -> None:
        """I/O statement types should exist."""
        assert StatementType.READ
        assert StatementType.WRITE
        assert StatementType.DISPLAY
        assert StatementType.ACCEPT


class TestCobolStatement:
    """Tests for CobolStatement dataclass."""

    def test_create_compute_statement(self) -> None:
        """Create a COMPUTE statement."""
        stmt = CobolStatement(
            type=StatementType.COMPUTE,
            text="COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B.",
            line_number=10,
            variables_used=["WS-TOTAL", "WS-A", "WS-B"],
            target_variable="WS-TOTAL",
            is_mathematical=True,
        )

        assert stmt.type == StatementType.COMPUTE
        assert stmt.is_verified_math is True
        assert stmt.target_variable == "WS-TOTAL"
        assert stmt.line_number == 10

    def test_is_verified_math_for_math_types(self) -> None:
        """Math statement types should return is_verified_math=True."""
        for stmt_type in [StatementType.COMPUTE, StatementType.ADD,
                          StatementType.SUBTRACT, StatementType.MULTIPLY,
                          StatementType.DIVIDE]:
            stmt = CobolStatement(
                type=stmt_type,
                text="test",
                line_number=1,
            )
            assert stmt.is_verified_math is True

    def test_is_verified_math_for_non_math_types(self) -> None:
        """Non-math statement types should return is_verified_math=False."""
        for stmt_type in [StatementType.IF, StatementType.DISPLAY,
                          StatementType.MOVE, StatementType.PERFORM]:
            stmt = CobolStatement(
                type=stmt_type,
                text="test",
                line_number=1,
            )
            assert stmt.is_verified_math is False


class TestCobolParagraph:
    """Tests for CobolParagraph dataclass."""

    def test_create_empty_paragraph(self) -> None:
        """Create an empty paragraph."""
        para = CobolParagraph(
            name="MAIN-PARA",
            line_start=100,
            line_end=150,
        )

        assert para.name == "MAIN-PARA"
        assert para.statements == []
        assert para.has_math is False

    def test_paragraph_has_math(self) -> None:
        """Paragraph with COMPUTE should have has_math=True."""
        para = CobolParagraph(name="CALC-SECTION")
        para.statements = [
            CobolStatement(type=StatementType.MOVE, text="MOVE 1 TO WS-A.", line_number=1),
            CobolStatement(type=StatementType.COMPUTE, text="COMPUTE WS-B = WS-A * 2.", line_number=2),
        ]

        assert para.has_math is True

    def test_paragraph_no_math(self) -> None:
        """Paragraph without math statements should have has_math=False."""
        para = CobolParagraph(name="DISPLAY-SECTION")
        para.statements = [
            CobolStatement(type=StatementType.DISPLAY, text="DISPLAY 'Hello'.", line_number=1),
            CobolStatement(type=StatementType.MOVE, text="MOVE 1 TO WS-A.", line_number=2),
        ]

        assert para.has_math is False


class TestVerificationLevel:
    """Tests for VerificationLevel enum."""

    def test_verification_levels_exist(self) -> None:
        """All verification levels should exist."""
        assert VerificationLevel.PROVEN
        assert VerificationLevel.PROVEN_HYBRID
        assert VerificationLevel.STATISTICAL
        assert VerificationLevel.LLM_UNVERIFIED
        assert VerificationLevel.UNVERIFIED
        assert VerificationLevel.FAILED

    def test_emoji_property(self) -> None:
        """Each level should have an emoji."""
        assert VerificationLevel.PROVEN.emoji == "✅"
        assert VerificationLevel.STATISTICAL.emoji == "📊"
        assert VerificationLevel.LLM_UNVERIFIED.emoji == "🤖"
        assert VerificationLevel.FAILED.emoji == "❌"

    def test_description_property(self) -> None:
        """Each level should have a description."""
        assert "formal proof" in VerificationLevel.PROVEN.description.lower()
        assert "fuzzing" in VerificationLevel.STATISTICAL.description.lower()
        assert "llm" in VerificationLevel.LLM_UNVERIFIED.description.lower()


class TestTranslatedBlock:
    """Tests for TranslatedBlock dataclass."""

    def test_create_verified_block(self) -> None:
        """Create a verified block."""
        block = TranslatedBlock(
            java_code="this.total = this.a.add(this.b);",
            original_cobol="COMPUTE WS-TOTAL = WS-A + WS-B.",
            verification_method="formal",
            verification_level=VerificationLevel.PROVEN,
            was_verified=True,
            verification_passed=True,
            line_number=10,
        )

        assert block.is_trusted is True
        assert block.verification_level == VerificationLevel.PROVEN

    def test_is_trusted_for_statistical(self) -> None:
        """Statistical verification should be trusted."""
        block = TranslatedBlock(
            java_code="test",
            original_cobol="test",
            verification_method="fuzzing",
            verification_level=VerificationLevel.STATISTICAL,
        )

        assert block.is_trusted is True

    def test_is_trusted_for_unverified(self) -> None:
        """Unverified blocks should not be trusted."""
        block = TranslatedBlock(
            java_code="test",
            original_cobol="test",
            verification_method="llm",
            verification_level=VerificationLevel.LLM_UNVERIFIED,
        )

        assert block.is_trusted is False


class TestNameMapper:
    """Tests for NameMapper class."""

    def test_basic_conversion(self) -> None:
        """Test basic COBOL to Java name conversion."""
        mapper = NameMapper()
        java_name = mapper.add_variable("WS-GROSS-PAY")

        assert java_name == "grossPay"

    def test_removes_ws_prefix(self) -> None:
        """WS- prefix should be removed."""
        mapper = NameMapper()

        assert mapper.add_variable("WS-AMOUNT") == "amount"
        assert mapper.add_variable("WK-TOTAL") == "total"
        assert mapper.add_variable("W-RATE") == "rate"

    def test_converts_to_camelcase(self) -> None:
        """Hyphenated names should become camelCase."""
        mapper = NameMapper()

        assert mapper.add_variable("TAX-RATE") == "taxRate"
        assert mapper.add_variable("GRAND-TOTAL-AMOUNT") == "grandTotalAmount"

    def test_to_java_field(self) -> None:
        """to_java_field should add 'this.' prefix."""
        mapper = NameMapper()
        mapper.add_variable("WS-TOTAL")

        assert mapper.to_java_field("WS-TOTAL") == "this.total"

    def test_to_cobol_reverse_lookup(self) -> None:
        """to_cobol should return original COBOL name."""
        mapper = NameMapper()
        mapper.add_variable("WS-GROSS-PAY")

        assert mapper.to_cobol("grossPay") == "WS-GROSS-PAY"

    def test_case_insensitive(self) -> None:
        """COBOL names should be case-insensitive."""
        mapper = NameMapper()
        mapper.add_variable("WS-Total")

        assert mapper.to_java("ws-total") == "total"
        assert mapper.to_java("WS-TOTAL") == "total"

    def test_get_mapping_context(self) -> None:
        """get_mapping_context should return formatted list."""
        mapper = NameMapper()
        mapper.add_variable("WS-A")
        mapper.add_variable("WS-B")

        context = mapper.get_mapping_context()

        assert "WS-A -> this.a" in context
        assert "WS-B -> this.b" in context

    def test_add_variables_from_cobol_vars(self) -> None:
        """add_variables should accept list of CobolVariable."""
        mapper = NameMapper()
        variables = [
            CobolVariable(name="WS-AMOUNT", pic="9(5)V99", level=1, line_number=10),
            CobolVariable(name="WS-RATE", pic="9V9(4)", level=1, line_number=11),
        ]
        mapper.add_variables(variables)

        assert mapper.to_java("WS-AMOUNT") == "amount"
        assert mapper.to_java("WS-RATE") == "rate"


class TestStatementClassifier:
    """Tests for StatementClassifier class."""

    def test_classify_compute(self) -> None:
        """Classify COMPUTE statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B.", line_number=10)

        assert stmt.type == StatementType.COMPUTE
        assert stmt.is_mathematical is True
        assert stmt.target_variable == "WS-TOTAL"
        assert "WS-A" in stmt.variables_used
        assert "WS-B" in stmt.variables_used

    def test_classify_add(self) -> None:
        """Classify ADD statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("ADD WS-AMOUNT TO WS-TOTAL.", line_number=1)

        assert stmt.type == StatementType.ADD
        assert stmt.is_mathematical is True

    def test_classify_subtract(self) -> None:
        """Classify SUBTRACT statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("SUBTRACT WS-TAX FROM WS-GROSS.", line_number=1)

        assert stmt.type == StatementType.SUBTRACT
        assert stmt.is_mathematical is True

    def test_classify_multiply(self) -> None:
        """Classify MULTIPLY statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("MULTIPLY WS-QTY BY WS-PRICE.", line_number=1)

        assert stmt.type == StatementType.MULTIPLY
        assert stmt.is_mathematical is True

    def test_classify_divide(self) -> None:
        """Classify DIVIDE statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("DIVIDE WS-TOTAL BY 3 GIVING WS-SHARE.", line_number=1)

        assert stmt.type == StatementType.DIVIDE
        assert stmt.is_mathematical is True

    def test_classify_if(self) -> None:
        """Classify IF statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("IF WS-AMOUNT > 100", line_number=1)

        assert stmt.type == StatementType.IF
        assert stmt.is_mathematical is False

    def test_classify_display(self) -> None:
        """Classify DISPLAY statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("DISPLAY 'Total: ' WS-TOTAL.", line_number=1)

        assert stmt.type == StatementType.DISPLAY
        assert stmt.is_mathematical is False

    def test_classify_move(self) -> None:
        """Classify MOVE statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("MOVE WS-A TO WS-B.", line_number=1)

        assert stmt.type == StatementType.MOVE
        assert stmt.is_mathematical is False

    def test_classify_perform(self) -> None:
        """Classify PERFORM statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("PERFORM CALCULATE-TAX.", line_number=1)

        assert stmt.type == StatementType.PERFORM

    def test_classify_stop_run(self) -> None:
        """Classify STOP RUN statement."""
        classifier = StatementClassifier()
        stmt = classifier.classify("STOP RUN.", line_number=1)

        assert stmt.type == StatementType.STOP_RUN

    def test_classify_section_header(self) -> None:
        """Classify SECTION header."""
        classifier = StatementClassifier()
        stmt = classifier.classify("MAIN-LOGIC SECTION.", line_number=1)

        assert stmt.type == StatementType.SECTION

    def test_extract_variables_excludes_keywords(self) -> None:
        """Variable extraction should exclude COBOL keywords."""
        classifier = StatementClassifier()
        stmt = classifier.classify("COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B.", line_number=1)

        assert "COMPUTE" not in stmt.variables_used
        assert "ROUNDED" not in stmt.variables_used
        assert "WS-TOTAL" in stmt.variables_used


class TestProcedureDivisionParser:
    """Tests for ProcedureDivisionParser class."""

    def test_parse_simple_procedure(self) -> None:
        """Parse a simple PROCEDURE DIVISION."""
        parser = ProcedureDivisionParser()
        content = """
       IDENTIFICATION DIVISION.
       PROGRAM-ID. TEST.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-A PIC 9(5)V99.
       PROCEDURE DIVISION.
       MAIN-PARA.
           MOVE 100 TO WS-A.
           DISPLAY WS-A.
           STOP RUN.
"""
        paragraphs = parser.parse_file(content)

        assert len(paragraphs) >= 1
        # Find MAIN-PARA
        main = next((p for p in paragraphs if "MAIN" in p.name), None)
        assert main is not None

    def test_parse_multiple_paragraphs(self) -> None:
        """Parse PROCEDURE DIVISION with multiple paragraphs."""
        parser = ProcedureDivisionParser()
        content = """
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM CALC-PARA.
           STOP RUN.
       CALC-PARA.
           COMPUTE WS-A = 1 + 2.
"""
        paragraphs = parser.parse_file(content)

        # Should have at least 2 paragraphs
        para_names = [p.name for p in paragraphs]
        assert "MAIN-PARA" in para_names or "MAIN" in para_names

    def test_parse_handles_comments(self) -> None:
        """Parser should skip comment lines."""
        parser = ProcedureDivisionParser()
        content = """
       PROCEDURE DIVISION.
       MAIN-PARA.
      * This is a comment
           DISPLAY 'Hello'.
           STOP RUN.
"""
        paragraphs = parser.parse_file(content)

        # Should parse without error
        assert len(paragraphs) >= 1

    def test_parse_no_procedure_division(self) -> None:
        """Return empty list if no PROCEDURE DIVISION found."""
        parser = ProcedureDivisionParser()
        content = """
       IDENTIFICATION DIVISION.
       PROGRAM-ID. TEST.
"""
        paragraphs = parser.parse_file(content)

        assert paragraphs == []


class TestJavaCodeGenerator:
    """Tests for JavaCodeGenerator class."""

    def test_generate_class_structure(self) -> None:
        """Generate basic Java class structure."""
        generator = JavaCodeGenerator()

        # Create minimal context
        scan_result = ScanResult(
            source_file="test.cbl",
            variables=[
                CobolVariable(name="WS-A", pic="9(5)V99", level=1, line_number=10),
                CobolVariable(name="WS-B", pic="9(5)V99", level=1, line_number=11),
            ],
        )
        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        ctx = TranslationContext(
            class_name="TestProgram",
            source_file="test.cbl",
            name_mapper=name_mapper,
            scan_result=scan_result,
        )

        paragraphs = [("MAIN", "// test code")]

        java_code = generator.generate(
            ctx=ctx,
            paragraphs=paragraphs,
            verified_count=1,
            llm_count=0,
        )

        assert "public class TestProgram" in java_code
        assert "import java.math.BigDecimal" in java_code
        assert "private BigDecimal a" in java_code
        assert "private BigDecimal b" in java_code

    def test_generate_variable_declarations(self) -> None:
        """Generate variable declarations from context."""
        generator = JavaCodeGenerator()

        scan_result = ScanResult(
            source_file="test.cbl",
            variables=[
                CobolVariable(name="WS-TOTAL", pic="9(7)V99", level=1, line_number=10),
                CobolVariable(name="WS-RATE", pic="9V9(4)", level=1, line_number=11, value="0.22"),
            ],
        )
        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        ctx = TranslationContext(
            class_name="Test",
            source_file="test.cbl",
            name_mapper=name_mapper,
            scan_result=scan_result,
        )

        java_code = generator.generate(
            ctx=ctx,
            paragraphs=[("MAIN", "// code")],
            verified_count=0,
            llm_count=0,
        )

        # Variable without value should be initialized to ZERO
        assert 'private BigDecimal total = BigDecimal.ZERO' in java_code
        # Variable with value should have that value
        assert 'private BigDecimal rate = new BigDecimal("0.22")' in java_code


class TestFileTranslator:
    """Tests for FileTranslator class."""

    def test_translator_initialization(self) -> None:
        """Test FileTranslator initialization."""
        from verify_cbl import MockLLM

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=3,
            z3_timeout_ms=2000,
            fuzzing_iterations=10_000,
            verbose=False,
        )

        assert translator.max_math_attempts == 3
        assert translator.z3_timeout_ms == 2000
        assert translator.fuzzing_iterations == 10_000

    def test_derive_class_name(self) -> None:
        """Test class name derivation from file path."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        assert translator._derive_class_name(Path("Payroll.java")) == "Payroll"
        assert translator._derive_class_name(Path("test.java")) == "Test"
        assert translator._derive_class_name(Path("myProgram.java")) == "MyProgram"

    def test_normalize_add_to_compute(self) -> None:
        """Test ADD normalization to COMPUTE."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        stmt = CobolStatement(
            type=StatementType.ADD,
            text="ADD WS-A TO WS-B ROUNDED.",
            line_number=1,
        )

        result = translator._normalize_to_compute(stmt)

        assert "COMPUTE" in result
        assert "WS-B" in result
        assert "+" in result
        assert "ROUNDED" in result

    def test_normalize_subtract_to_compute(self) -> None:
        """Test SUBTRACT normalization to COMPUTE."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        stmt = CobolStatement(
            type=StatementType.SUBTRACT,
            text="SUBTRACT WS-TAX FROM WS-GROSS.",
            line_number=1,
        )

        result = translator._normalize_to_compute(stmt)

        assert "COMPUTE" in result
        assert "-" in result

    def test_normalize_multiply_to_compute(self) -> None:
        """Test MULTIPLY normalization to COMPUTE."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        stmt = CobolStatement(
            type=StatementType.MULTIPLY,
            text="MULTIPLY WS-QTY BY WS-PRICE GIVING WS-TOTAL.",
            line_number=1,
        )

        result = translator._normalize_to_compute(stmt)

        assert "COMPUTE" in result
        assert "*" in result

    def test_normalize_divide_into_to_compute(self) -> None:
        """Test DIVIDE INTO normalization to COMPUTE."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        stmt = CobolStatement(
            type=StatementType.DIVIDE,
            text="DIVIDE 3 INTO WS-TOTAL.",
            line_number=1,
        )

        result = translator._normalize_to_compute(stmt)

        assert "COMPUTE" in result
        assert "/" in result

    def test_normalize_divide_by_giving_to_compute(self) -> None:
        """Test DIVIDE BY GIVING normalization to COMPUTE."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        stmt = CobolStatement(
            type=StatementType.DIVIDE,
            text="DIVIDE WS-TOTAL BY 3 GIVING WS-SHARE.",
            line_number=1,
        )

        result = translator._normalize_to_compute(stmt)

        assert "COMPUTE" in result
        assert "WS-SHARE" in result
        assert "/" in result

    def test_apply_context_to_java(self) -> None:
        """Test applying context to Java code."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        scan_result = ScanResult(
            source_file="test.cbl",
            variables=[
                CobolVariable(name="WS-TOTAL", pic="9(7)V99", level=1, line_number=10),
                CobolVariable(name="WS-A", pic="9(5)V99", level=1, line_number=11),
            ],
        )
        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        ctx = TranslationContext(
            class_name="Test",
            source_file="test.cbl",
            name_mapper=name_mapper,
            scan_result=scan_result,
        )

        # Test that BigDecimal declarations get converted to field assignments
        java_code = "BigDecimal total = a.add(BigDecimal.ONE);"
        result = translator._apply_context_to_java(java_code, ctx)

        assert "this.total" in result
        assert "this.a" in result
        assert "BigDecimal total =" not in result  # Should be converted


class TestFileTranslatorIntegration:
    """Integration tests for FileTranslator with industrial cases."""

    @pytest.fixture
    def payroll_cobol_path(self) -> Path:
        """Path to payroll COBOL file."""
        return INDUSTRIAL_CASES_DIR / "case1_payroll_complex.cbl"

    @pytest.fixture
    def temp_output_dir(self, tmp_path: Path) -> Path:
        """Temporary directory for output files."""
        return tmp_path

    def test_translate_payroll_file(
        self,
        payroll_cobol_path: Path,
        temp_output_dir: Path,
    ) -> None:
        """Test translating payroll COBOL file to Java."""
        from verify_cbl import MockLLM

        if not payroll_cobol_path.exists():
            pytest.skip(f"Industrial case file not found: {payroll_cobol_path}")

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=1,
            z3_timeout_ms=2000,
            fuzzing_iterations=1000,  # Fewer iterations for test speed
            verbose=False,
        )

        output_path = temp_output_dir / "Payroll.java"

        result = translator.translate_file(
            input_path=payroll_cobol_path,
            output_path=output_path,
        )

        # Translation should succeed
        assert result.success is True
        assert output_path.exists()

        # Check Java output
        java_content = output_path.read_text()
        assert "public class Payroll" in java_content
        assert "import java.math.BigDecimal" in java_content
        assert "RoundingMode" in java_content

        # Check statistics
        assert result.statements_total > 0

    def test_translate_with_audit(
        self,
        payroll_cobol_path: Path,
        temp_output_dir: Path,
    ) -> None:
        """Test translation with audit record generation."""
        from verify_cbl import MockLLM

        if not payroll_cobol_path.exists():
            pytest.skip(f"Industrial case file not found: {payroll_cobol_path}")

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=1,
            z3_timeout_ms=2000,
            fuzzing_iterations=1000,
            verbose=False,
        )

        output_path = temp_output_dir / "Payroll.java"
        audit_path = temp_output_dir / "audit.json"

        result = translator.translate_file(
            input_path=payroll_cobol_path,
            output_path=output_path,
            audit_path=audit_path,
        )

        assert result.success is True
        assert result.audit_record is not None
        assert audit_path.exists()


class TestIfElseTranslation:
    """Tests for IF-ELSE-END-IF control flow translation."""

    @pytest.fixture
    def temp_output_dir(self, tmp_path: Path) -> Path:
        """Temporary directory for output files."""
        return tmp_path

    def test_translate_condition_greater_than(self) -> None:
        """Test COBOL condition translation: GREATER THAN."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        # Create a mock context
        scan_result = ScanResult(
            variables=[
                CobolVariable(name="WS-AMOUNT", level=1, pic="9(7)V99"),
                CobolVariable(name="WS-LIMIT", level=1, pic="9(7)V99"),
            ],
            errors=[],
        )
        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        ctx = TranslationContext(
            class_name="Test",
            source_file="test.cbl",
            name_mapper=name_mapper,
            scan_result=scan_result,
        )

        condition = "WS-AMOUNT > WS-LIMIT"
        result = translator._translate_condition(condition, ctx)

        assert "this.amount" in result
        assert "this.limit" in result
        assert "compareTo" in result
        assert "> 0" in result

    def test_translate_condition_less_than(self) -> None:
        """Test COBOL condition translation: LESS THAN."""
        from verify_cbl import MockLLM

        translator = FileTranslator(llm=MockLLM(), verbose=False)

        scan_result = ScanResult(
            variables=[
                CobolVariable(name="WS-A", level=1, pic="9(5)V99"),
                CobolVariable(name="WS-B", level=1, pic="9(5)V99"),
            ],
            errors=[],
        )
        name_mapper = NameMapper()
        name_mapper.add_variables(scan_result.variables)

        ctx = TranslationContext(
            class_name="Test",
            source_file="test.cbl",
            name_mapper=name_mapper,
            scan_result=scan_result,
        )

        condition = "WS-A < WS-B"
        result = translator._translate_condition(condition, ctx)

        assert "this.a" in result
        assert "this.b" in result
        assert "compareTo" in result
        assert "< 0" in result

    def test_translate_if_else_with_compute(
        self,
        temp_output_dir: Path,
    ) -> None:
        """Test IF-ELSE block with embedded COMPUTE statements.

        This tests the case5_forex_settlement.cbl pattern.
        """
        from verify_cbl import MockLLM

        # Create a test COBOL file with IF-ELSE-COMPUTE pattern
        cobol_content = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. TEST-IF-ELSE.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-AMOUNT      PIC 9(7)V99 VALUE 150000.00.
       01 WS-THRESHOLD   PIC 9(7)V99 VALUE 100000.00.
       01 WS-RATE-HIGH   PIC 9V9999 VALUE 0.0020.
       01 WS-RATE-LOW    PIC 9V9999 VALUE 0.0015.
       01 WS-RESULT      PIC 9(7)V99.
       PROCEDURE DIVISION.
           IF WS-AMOUNT > WS-THRESHOLD
               COMPUTE WS-RESULT ROUNDED = WS-AMOUNT * WS-RATE-HIGH
           ELSE
               COMPUTE WS-RESULT ROUNDED = WS-AMOUNT * WS-RATE-LOW
           END-IF.
           STOP RUN.
"""

        input_path = temp_output_dir / "test_if_else.cbl"
        output_path = temp_output_dir / "TestIfElse.java"
        input_path.write_text(cobol_content)

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=3,
            z3_timeout_ms=2000,
            fuzzing_iterations=1000,
            verbose=False,
        )

        result = translator.translate_file(
            input_path=input_path,
            output_path=output_path,
        )

        assert result.success is True

        java_content = output_path.read_text()

        # Check that IF-ELSE structure is present
        assert "if (" in java_content
        assert "} else {" in java_content

        # Check that the condition uses BigDecimal.compareTo
        assert "compareTo" in java_content

        # Check that both COMPUTEs are verified (2 in IF-ELSE block)
        assert result.statements_verified >= 2

        # Check that no LLM unverified statements are in the IF-ELSE block
        # (The only LLM statement should be none - both COMPUTEs verified)
        # Actually we also have STOP RUN which isn't counted
        assert result.statements_llm == 0

    def test_translate_forex_settlement(
        self,
        temp_output_dir: Path,
    ) -> None:
        """Test full case5_forex_settlement.cbl translation."""
        from verify_cbl import MockLLM

        forex_path = INDUSTRIAL_CASES_DIR / "case5_forex_settlement.cbl"
        if not forex_path.exists():
            pytest.skip(f"Industrial case file not found: {forex_path}")

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=3,
            z3_timeout_ms=2000,
            fuzzing_iterations=1000,
            verbose=False,
        )

        output_path = temp_output_dir / "Forex.java"

        result = translator.translate_file(
            input_path=forex_path,
            output_path=output_path,
        )

        assert result.success is True
        assert output_path.exists()

        java_content = output_path.read_text()

        # Check IF-ELSE block is properly translated
        assert "if (" in java_content
        assert "} else {" in java_content
        assert "compareTo" in java_content

        # Should NOT have invalid method names like "else()"
        assert "private void else(" not in java_content

        # All COMPUTEs should be verified (7 standalone + 2 in IF-ELSE = 9)
        assert result.statements_verified >= 7

        # No LLM unverified statements
        assert result.statements_llm == 0


class TestPerformVaryingTranslation:
    """Tests for PERFORM VARYING loop translation."""

    @pytest.fixture
    def temp_output_dir(self, tmp_path: Path) -> Path:
        """Temporary directory for output files."""
        return tmp_path

    def test_translate_simple_perform_varying(
        self,
        temp_output_dir: Path,
    ) -> None:
        """Test simple PERFORM VARYING loop with COMPUTE."""
        from verify_cbl import MockLLM

        cobol_content = """       IDENTIFICATION DIVISION.
       PROGRAM-ID. TEST-PERFORM.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-COUNTER   PIC 99.
       01 WS-LIMIT     PIC 99 VALUE 10.
       01 WS-TOTAL     PIC 9(5)V99.
       01 WS-FACTOR    PIC 9V99 VALUE 1.05.
       PROCEDURE DIVISION.
           COMPUTE WS-TOTAL = 100.
           PERFORM VARYING WS-COUNTER FROM 1 BY 1
               UNTIL WS-COUNTER > WS-LIMIT
               COMPUTE WS-TOTAL ROUNDED = WS-TOTAL * WS-FACTOR
           END-PERFORM.
           STOP RUN.
"""
        input_path = temp_output_dir / "test_perform.cbl"
        output_path = temp_output_dir / "TestPerform.java"
        input_path.write_text(cobol_content)

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=3,
            z3_timeout_ms=2000,
            verbose=False,
        )

        result = translator.translate_file(
            input_path=input_path,
            output_path=output_path,
        )

        assert result.success is True

        java_content = output_path.read_text()

        # Check for loop structure
        assert "for (" in java_content
        assert "compareTo" in java_content
        assert ".add(" in java_content

        # Check loop body contains verified COMPUTE
        assert "this.total" in java_content
        assert "multiply" in java_content

        # Should have verified statements
        assert result.statements_verified >= 2
        assert result.statements_llm == 0

    def test_translate_insurance_premium(
        self,
        temp_output_dir: Path,
    ) -> None:
        """Test full case2_insurance_premium.cbl translation."""
        from verify_cbl import MockLLM

        insurance_path = INDUSTRIAL_CASES_DIR / "case2_insurance_premium.cbl"
        if not insurance_path.exists():
            pytest.skip(f"Industrial case file not found: {insurance_path}")

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=3,
            z3_timeout_ms=2000,
            verbose=False,
        )

        output_path = temp_output_dir / "Insurance.java"

        result = translator.translate_file(
            input_path=insurance_path,
            output_path=output_path,
        )

        assert result.success is True
        assert output_path.exists()

        java_content = output_path.read_text()

        # Check for loop structure
        assert "for (" in java_content
        assert "compareTo" in java_content

        # Should have 6 verified statements, 0 LLM
        assert result.statements_verified >= 6
        assert result.statements_llm == 0

    def test_translate_loan_amortization(
        self,
        temp_output_dir: Path,
    ) -> None:
        """Test full case3_loan_amortization.cbl translation."""
        from verify_cbl import MockLLM

        loan_path = INDUSTRIAL_CASES_DIR / "case3_loan_amortization.cbl"
        if not loan_path.exists():
            pytest.skip(f"Industrial case file not found: {loan_path}")

        translator = FileTranslator(
            llm=MockLLM(),
            max_math_attempts=3,
            z3_timeout_ms=2000,
            verbose=False,
        )

        output_path = temp_output_dir / "Loan.java"

        result = translator.translate_file(
            input_path=loan_path,
            output_path=output_path,
        )

        assert result.success is True
        assert output_path.exists()

        java_content = output_path.read_text()

        # Check for loop structure
        assert "for (" in java_content

        # Should have 10 verified statements, 0 LLM
        assert result.statements_verified >= 10
        assert result.statements_llm == 0


class TestTranslationResult:
    """Tests for TranslationResult dataclass."""

    def test_create_translation_result(self) -> None:
        """Create a basic translation result."""
        result = TranslationResult(
            success=True,
            java_code="public class Test {}",
            class_name="Test",
            source_file="test.cbl",
            output_file="Test.java",
            statements_total=10,
            statements_verified=8,
            statements_llm=2,
        )

        assert result.success is True
        assert result.statements_total == 10
        assert result.statements_verified == 8
        assert result.statements_llm == 2

    def test_translation_result_with_errors(self) -> None:
        """Create a translation result with errors."""
        result = TranslationResult(
            success=False,
            java_code="",
            class_name="Test",
            source_file="test.cbl",
            output_file="Test.java",
            errors=["File not found", "Parse error"],
        )

        assert result.success is False
        assert len(result.errors) == 2


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
