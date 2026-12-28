"""Lines that used to pass, or to be cut, although nobody had checked them."""

from __future__ import annotations

from decimal import Decimal

import pytest
from typer.testing import CliRunner

from verify_cbl.agent import MigrationAgent
from verify_cbl.cli import app
from verify_cbl.ir import RoundingMode
from verify_cbl.parsers import JavaMathParser, JavaParseError, find_computes, read_java
from verify_cbl.translator import FileTranslator
from verify_cbl.utils.naming import cobol_to_java_name

runner = CliRunner()


class FixedLLM:
    """Always gives the same line."""

    def __init__(self, line: str) -> None:
        self.line = line

    def generate(self, prompt: str, context: dict | None = None) -> str:
        return self.line

    def reset(self) -> None:
        pass


def check(cobol: str, variables: str, java: str, *options: str):
    return runner.invoke(
        app,
        ["check", "--cobol", cobol, "--cobol-vars", variables, "--java", java, *options],
    )


TAX = "COMPUTE TAX ROUNDED = AMOUNT * 0.22."
TAX_VARS = "AMOUNT:9(5)V99,TAX:9(5)V99"


class TestJavaReader:
    def test_the_line_says_how_it_rounds(self) -> None:
        line = 'BigDecimal tax = this.amount.multiply(new BigDecimal("0.22")).setScale(3, RoundingMode.HALF_UP);'
        reading = read_java(line, RoundingMode.DOWN)
        assert (reading.rounding, reading.scale) == (RoundingMode.HALF_UP, 3)
        assert "0.22" in reading.code and "this" not in reading.code

    def test_a_last_divide_rounds_too(self) -> None:
        reading = read_java("total.divide(count, 2, RoundingMode.HALF_UP);", RoundingMode.DOWN)
        assert (reading.rounding, reading.scale) == (RoundingMode.HALF_UP, 2)

    def test_plain_arithmetic_takes_the_default(self) -> None:
        reading = read_java("double tax = amount * 0.22;", RoundingMode.DOWN)
        assert (reading.code, reading.rounding) == ("tax = amount * 0.22;", RoundingMode.DOWN)

    @pytest.mark.parametrize(
        "line",
        [
            'total.divide(new BigDecimal("3")).setScale(2, RoundingMode.HALF_UP)',
            "total.divide(count).setScale(2, RoundingMode.HALF_UP)",
            "a.multiply(b).setScale(2, RoundingMode.DOWN).multiply(c).setScale(2, RoundingMode.DOWN)",
            "a.divide(b, 2, RoundingMode.HALF_UP).multiply(c).setScale(2, RoundingMode.HALF_UP)",
            "c.multiply(a.divide(b, 2, RoundingMode.HALF_UP)).setScale(2, RoundingMode.HALF_UP)",
            "a.multiply(b).setScale(2)",
            "a.multiply(b).setScale(2, RoundingMode.HALF_DOWN)",
        ],
    )
    def test_refuses_a_rounding_it_cannot_follow(self, line: str) -> None:
        with pytest.raises(JavaParseError):
            read_java(line, RoundingMode.DOWN)

    @pytest.mark.parametrize(
        "line",
        [
            'a.divide(new BigDecimal("100")).setScale(2, RoundingMode.DOWN)',
            "a.divide(b, 20, RoundingMode.HALF_UP).setScale(2, RoundingMode.DOWN)",
        ],
    )
    def test_accepts_a_division_that_is_exact_or_long(self, line: str) -> None:
        assert read_java(line, None).rounding is RoundingMode.DOWN

    def test_the_parser_reads_the_whole_line_or_none(self) -> None:
        with pytest.raises(JavaParseError):
            JavaMathParser(auto_declare=True).parse("amount.multiply(rate)")


class TestCheck:
    def test_reads_bigdecimal(self) -> None:
        java = 'BigDecimal tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.{});'
        options = ("--java-vars", "amount:60:61", "--hybrid")
        assert check(TAX, TAX_VARS, java.format("HALF_UP"), *options).exit_code == 0
        assert check(TAX, TAX_VARS, java.format("DOWN"), *options).exit_code == 1


class TestAgent:
    def test_a_cent_of_difference_never_passes(self) -> None:
        """Three WS- variables and two operators used to be let through below 5 cents."""
        line = (
            "BigDecimal interest = amount.multiply(rate).multiply(days)"
            '.divide(new BigDecimal("364.99"), 20, RoundingMode.HALF_UP).setScale(2, RoundingMode.HALF_UP);'
        )
        result = MigrationAgent(llm=FixedLLM(line), max_attempts=1).translate(
            "COMPUTE WS-INTEREST ROUNDED = WS-AMOUNT * WS-RATE * WS-DAYS / 365.",
            "WS-INTEREST:9(3)V99,WS-AMOUNT:9(3)V99,WS-RATE:9V99,WS-DAYS:9",
        )
        found = result.attempts[0].verification_result
        assert found is not None and found.counter_example is not None
        assert abs(found.counter_example.difference) < Decimal("0.05")
        assert not result.success

    def test_a_division_that_can_throw_does_not_pass(self) -> None:
        line = 'BigDecimal share = total.divide(new BigDecimal("3")).setScale(2, RoundingMode.HALF_UP);'
        result = MigrationAgent(llm=FixedLLM(line), max_attempts=1).translate(
            "COMPUTE WS-SHARE ROUNDED = WS-TOTAL / 3.", "WS-SHARE:9(5)V99,WS-TOTAL:9(5)V99"
        )
        assert not result.success
        assert "ArithmeticException" in (result.error_message or "")


class TestFindComputes:
    def test_the_period_in_a_number_does_not_end_the_statement(self) -> None:
        assert find_computes("    COMPUTE TAX ROUNDED = AMOUNT * 0.22.") == [
            ("COMPUTE TAX ROUNDED = AMOUNT * 0.22.", 1)
        ]

    def test_more_lines_comments_and_no_period(self) -> None:
        source = "\n".join(
            [
                "000100* COMPUTE OLD = A * 1.",
                "000200     IF A > B",
                "000300         COMPUTE WS-X (I) = A",
                "000400             * 0.5  *> half",
                "000500         MOVE A TO B",
                "000600     END-IF.",
                "           COMPUTE Y ROUNDED = A / 3",
            ]
        )
        assert find_computes(source) == [
            ("COMPUTE WS-X (I) = A * 0.5.", 3),
            ("COMPUTE Y ROUNDED = A / 3.", 7),
        ]

    def test_batch_finds_the_difference(self, tmp_path) -> None:
        source = tmp_path / "a.cbl"
        source.write_text(f"           {TAX}\n")
        report = tmp_path / "r.json"
        runner.invoke(app, ["batch", str(source), "-o", str(report)])
        assert '"drift_detected": 1' in report.read_text()


PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOOP.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-I       PIC 9(3).
       01 WS-LIMIT   PIC 9(3).
       01 WS-FINAL   PIC 9(5)V99.
       01 WS-LAST    PIC 9(5)V99.
       01 WS-RATE    PIC 9V99.
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM VARYING WS-I FROM 1 BY 1 UNTIL WS-I >= WS-LIMIT
               MOVE WS-FINAL TO WS-LAST
               COMPUTE WS-FINAL ROUNDED = WS-LAST * WS-RATE
               {extra}
           END-PERFORM.
           STOP RUN.
"""


class TestTranslate:
    def translate(self, tmp_path, extra: str = "", llm=None):
        source = tmp_path / "Loop.cbl"
        source.write_text(PROGRAM.format(extra=extra))
        translator = FileTranslator(llm=llm) if llm else FileTranslator()
        return translator.translate_file(str(source), str(tmp_path / "Loop.java"))

    def test_a_move_in_a_loop_is_kept(self, tmp_path) -> None:
        result = self.translate(tmp_path)
        assert "this.last = this.final_;" in result.java_code
        assert "this.i.compareTo(this.limit) < 0" in result.java_code
        assert not result.verification_failures

    def test_what_is_left_out_of_a_loop_is_said(self, tmp_path) -> None:
        result = self.translate(tmp_path, extra="DISPLAY WS-FINAL")
        assert "TODO, not translated: DISPLAY" in result.java_code
        assert result.verification_failures

    def test_a_failed_line_in_a_loop_keeps_its_warning(self, tmp_path) -> None:
        wrong = FixedLLM("BigDecimal x = last.add(rate).setScale(2, RoundingMode.HALF_UP);")
        assert "NOT verified" in self.translate(tmp_path, llm=wrong).java_code

    def test_the_command_fails_when_a_line_is_not_verified(self, tmp_path) -> None:
        source, out = tmp_path / "Loop.cbl", str(tmp_path / "Loop.java")
        for extra, code in [("", 0), ("DISPLAY WS-FINAL", 1)]:
            source.write_text(PROGRAM.format(extra=extra))
            assert runner.invoke(app, ["translate", "-s", str(source), "-o", out]).exit_code == code

    def test_a_model_must_be_named(self, tmp_path) -> None:
        source = tmp_path / "Loop.cbl"
        source.write_text(PROGRAM.format(extra=""))
        command = ["translate", "-s", str(source), "-o", str(tmp_path / "L.java"), "--llm", "openai"]
        result = runner.invoke(app, command)
        assert result.exit_code == 1


def test_a_java_keyword_is_not_used_as_a_name() -> None:
    assert cobol_to_java_name("WS-FINAL") == "final_"
    assert cobol_to_java_name("WS-FINAL-PRICE") == "finalPrice"
