"""COBOL and Java read as they compute, and compared on every input."""

from __future__ import annotations

import random
from decimal import Decimal
from fractions import Fraction

import pytest
from typer.testing import CliRunner

from benchmarks.cases import BENCHMARK_CASES
from tests import random_lines
from verify_cbl.audit import audit_source
from verify_cbl.cli import app
from verify_cbl.exact import terms as T
from verify_cbl.exact import (
    Answer,
    CheckError,
    CobolUnread,
    JavaUnread,
    check_paragraph,
    check_statement,
    fields_from,
    ranges_from,
)
from verify_cbl.exact.oracle import CobolCase, JavaCase, cobc, java, run_cobol, run_java
from verify_cbl.exact.write import write_java

needs_cobol = pytest.mark.skipif(cobc() is None, reason="GnuCOBOL is not installed")
needs_java = pytest.mark.skipif(java() is None, reason="java is not installed")

TAX = "COMPUTE TAX ROUNDED = AMOUNT * 0.22."
SHARE = "COMPUTE TAX ROUNDED = AMOUNT / COUNT * 0.22."
FIELDS = "AMOUNT:9(5)V99,COUNT:9(3),TAX:9(5)V99"


class TestAgainstTheCompilers:
    @needs_cobol
    @pytest.mark.parametrize("usage", ["", "COMP-3", "BINARY"])
    def test_cobol_is_read_as_gnucobol_runs_it(self, usage: str) -> None:
        found = random_lines.check_cobol_reader(len(usage), 60, usage)
        assert found.compared > 1500
        assert not found.wrong, found.wrong[0]

    @needs_java
    def test_java_is_read_as_the_jvm_runs_it(self) -> None:
        found = random_lines.check_java_reader(5, 150)
        assert found.compared > 1000
        assert not found.wrong, found.wrong[0]

    @needs_cobol
    @needs_java
    def test_the_java_it_writes_gives_the_amounts_of_the_cobol(self) -> None:
        r, cobol_cases, java_cases = random.Random(3), [], []
        for case in BENCHMARK_CASES:
            fields = fields_from(case["vars"])
            written = write_java(case["cobol"], fields)
            assert written is not None, case["cobol"]
            fields |= fields_from(",".join(f"{n}:9(7)V99" for n in written.check.assumed))
            target = fields[written.check.target]
            inputs = [f for f in fields.values() if f is not target]
            rows = []
            for _ in range(12):
                rows.append({f.name: f.domain.value(r.randint(1, f.domain.high)) for f in inputs})
            zero = {target.name: Fraction(0)}
            cobol_cases.append(
                CobolCase(
                    case["cobol"], (*inputs, target), tuple(x | zero for x in rows), (target.name,)
                )
            )
            names = {f.name: _java_name(f.name) for f in inputs}
            types = tuple((names[f.name], "BigDecimal", f.decimals) for f in inputs)
            java_cases.append(
                JavaCase(
                    written.java, types, tuple({names[k]: v for k, v in x.items()} for x in rows)
                )
            )
        compared = 0
        for case, one, two in zip(cobol_cases, run_cobol(cobol_cases), run_java(java_cases), strict=True):
            target = case.fields[-1]
            for a, b in zip(one, two, strict=True):
                if b is not None and 0 <= b < target.limit:  # what fits the field
                    compared += 1
                    assert a[target.name] == b, case.statement
        assert compared > 250


def _java_name(field: str) -> str:
    from verify_cbl.utils.naming import cobol_to_java_name

    return cobol_to_java_name(field)


class TestProofs:
    @pytest.mark.parametrize("seed", [101, 102])
    def test_what_is_called_equal_is_equal_on_every_input(self, seed: int) -> None:
        found = random_lines.check_proofs(seed, 120)
        assert found.compared > 100_000
        assert not found.wrong, found.wrong[0]


class TestStatement:
    def test_the_whole_range_of_the_pic_is_proved(self) -> None:
        line = 'tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);'
        assert check_statement(TAX, line, FIELDS).same

    def test_a_target_that_is_also_an_input_is_not_declared_again(self) -> None:
        written = write_java("COMPUTE WS-A ROUNDED = WS-A * 1.05.", "WS-A:9(5)V99")
        assert written is not None and written.java.startswith("a = a.multiply(")

    def test_a_power_too_long_to_print_is_still_a_number(self) -> None:
        for n in (0, 1, 9, 10, 99, 100, 2**64, 10**40 - 1, 10**40):
            assert T.digits_of(n) == len(str(n))
        assert T.digits_of(10**6000) == 6001
        assert T.digits_of(-(10**6000) + 1) == 6000

    def test_a_line_can_start_with_new(self) -> None:
        line = 'new BigDecimal("0.22").multiply(amount).setScale(2, RoundingMode.HALF_UP)'
        assert check_statement(TAX, line, FIELDS).same

    def test_rounding_in_the_middle_is_seen(self) -> None:
        """2829 / 44 * 0.22 is 14.145, but COBOL cuts the quotient first and gives 14.14."""
        line = (
            "tax = amount.divide(count, 20, RoundingMode.{})"
            '.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);'
        )
        found = check_statement(SHARE, line.format("HALF_UP"), FIELDS)
        assert found.verdict.answer is Answer.DIFFERENT
        only = {"amount": (Decimal(2829), Decimal(2829)), "count": (Decimal(44), Decimal(44))}
        example = check_statement(SHARE, line.format("HALF_UP"), FIELDS, ranges=only).verdict
        assert (example.left, example.right) == (Fraction("14.14"), Fraction("14.15"))
        assert check_statement(SHARE, line.format("DOWN"), FIELDS).same_when_it_fits

    def test_ibm_keeps_fewer_decimals_in_the_middle(self) -> None:
        line = (
            "tax = amount.divide(count, 40, RoundingMode.DOWN)"
            '.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);'
        )
        assert check_statement(SHARE, line, FIELDS).same_when_it_fits
        assert not check_statement(SHARE, line, FIELDS, dialect="ibm").same_when_it_fits

    def test_a_double_is_a_double(self) -> None:
        """0.22 is not a double: 73.25 * 0.22 is a little less than 16.115."""
        line = "double tax = Math.round(amount * 0.22 * 100.0) / 100.0;"
        only = {"amount": (Decimal("73.25"), Decimal("73.25"))}
        verdict = check_statement(TAX, line, FIELDS, ranges=only).result().counter_example
        assert verdict is not None
        assert (verdict.output_a, verdict.output_b) == (Decimal("16.12"), Decimal("16.11"))

    def test_a_result_too_long_for_its_field(self) -> None:
        cobol, fields = "COMPUTE R = A * B.", "A:9(3),B:9(3),R:9(4)"
        found = check_statement(cobol, "r = a.multiply(b);", fields)
        assert found.same_when_it_fits and not found.same
        example = found.result().counter_example
        assert example is not None and example.output_a == example.output_b % 10_000
        assert found.result(assume_fits=True).is_equivalent
        wraps = 'r = a.multiply(b).remainder(new BigDecimal("10000"));'
        assert check_statement(cobol, wraps, fields).same

    def test_a_sign_the_field_does_not_have(self) -> None:
        fields = "A:9(3),B:9(3),R:9(3)"
        found = check_statement("COMPUTE R = A - B.", "r = a.subtract(b);", fields)
        assert not found.same
        assert check_statement("COMPUTE R = A - B.", "r = a.subtract(b).abs();", fields).same

    def test_an_exception_is_a_difference(self) -> None:
        found = check_statement("COMPUTE R = A / 3.", "r = a.divide(new BigDecimal(\"3\"));", "A:9(3),R:9(3)")
        example = found.result().counter_example
        assert example is not None and example.output_b is None

    def test_on_size_error(self) -> None:
        cobol = "COMPUTE R = A / B ON SIZE ERROR MOVE 0 TO R END-COMPUTE."
        line = (
            "r = b.signum() == 0 ? BigDecimal.ZERO : a.divide(b, 40, RoundingMode.DOWN)"
            ".setScale(0, RoundingMode.DOWN);"
        )
        assert check_statement(cobol, line, "A:9(3),B:9(3),R:9(3)").same

    @pytest.mark.parametrize(
        ("cobol", "line", "error"),
        [
            ("COMPUTE TAX = FUNCTION RANDOM.", "tax = amount;", CobolUnread),
            (TAX, "tax = amount.sqrt(MathContext.DECIMAL128);", JavaUnread),
            (TAX, "tax = amount.multiply(rate);", CheckError),
            ("COMPUTE TAX = WS-A + LS-A.", "tax = a.add(a);", CheckError),
        ],
    )
    def test_what_is_not_read_has_no_answer(self, cobol: str, line: str, error: type) -> None:
        with pytest.raises(error):
            check_statement(cobol, line, "AMOUNT:9(5)V99,TAX:9(5)V99,WS-A:9(3),LS-A:9(3)")

    def test_ranges(self) -> None:
        assert ranges_from("a:1:2, b") == {"a": (Decimal(1), Decimal(2))}
        with pytest.raises(CheckError):
            ranges_from("a:1")
        with pytest.raises(CheckError):
            check_statement(TAX, "tax = amount;", FIELDS, ranges={"nobody": (Decimal(1), Decimal(2))})


PROGRAM = """\
       IDENTIFICATION DIVISION.
       PROGRAM-ID. TAXES.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-INCOME   PIC 9(6)V99.
       01 WS-LIMIT    PIC 9(5) VALUE 28000.
       01 WS-GROSS    PIC 9(6)V99.
       01 WS-TAX      PIC 9(6)V99.
       PROCEDURE DIVISION.
       CALC-TAX.
           IF WS-INCOME > WS-LIMIT
               COMPUTE WS-GROSS ROUNDED = WS-LIMIT * 0.23
               COMPUTE WS-TAX ROUNDED =
                   WS-GROSS + (WS-INCOME - WS-LIMIT) * 0.35
           ELSE
               COMPUTE WS-TAX ROUNDED = WS-INCOME * 0.23
           END-IF.
"""
CLASS = """\
class Taxes {{
    private static final BigDecimal LIMIT = new BigDecimal("28000");

    static BigDecimal calculateTax(BigDecimal income) {{
        if (income.compareTo(LIMIT) {sign} 0) {{
            BigDecimal gross = LIMIT.multiply(new BigDecimal("0.23"));
            return gross.add(income.subtract(LIMIT).multiply(new BigDecimal("0.35")))
                .setScale(2, RoundingMode.{mode});
        }}
        return income.multiply(new BigDecimal("0.23")).setScale(2, RoundingMode.HALF_UP);
    }}
}}
"""


class TestParagraph:
    def test_a_paragraph_against_a_method(self) -> None:
        found = check_paragraph(PROGRAM, CLASS.format(sign=">", mode="HALF_UP"), "calculateTax")
        assert found.same and found.target == "WS-TAX"
        assert "WS-LIMIT = 28000" in found.notes[0]

    def test_a_branch_that_makes_no_difference(self) -> None:
        java_class = CLASS.format(sign=">=", mode="HALF_UP")
        assert check_paragraph(PROGRAM, java_class, "calculateTax").same

    def test_a_wrong_rounding_in_one_branch(self) -> None:
        found = check_paragraph(PROGRAM, CLASS.format(sign=">", mode="HALF_EVEN"), "calculateTax")
        assert found.verdict.answer is Answer.DIFFERENT
        assert found.verdict.inputs is not None
        assert found.verdict.inputs["WS-INCOME"] > 28000

    def test_the_command(self, tmp_path) -> None:
        cobol, java_file = tmp_path / "taxes.cbl", tmp_path / "Taxes.java"
        cobol.write_text(PROGRAM)
        command = ["check-method", "-c", str(cobol), "-j", str(java_file), "-m", "calculateTax"]
        for mode, code in [("HALF_UP", 0), ("DOWN", 1)]:
            java_file.write_text(CLASS.format(sign=">", mode=mode))
            assert CliRunner().invoke(app, command).exit_code == code


class TestWrite:
    @pytest.mark.parametrize("case", BENCHMARK_CASES, ids=lambda c: c["cobol"][:40])
    def test_a_line_is_proved_for_every_benchmark(self, case) -> None:
        written = write_java(case["cobol"], case["vars"])
        assert written is not None and written.check.same_when_it_fits

    def test_the_loan_payment(self) -> None:
        """A power with a field as its exponent, above and below the line."""
        written = write_java(
            "COMPUTE PMT ROUNDED = P * R * (1 + R) ** N / ((1 + R) ** N - 1).",
            "P:9(7)V99,R:9V9(8),N:9(3),PMT:9(6)V99",
        )
        assert written is not None

    def test_the_digits_cobol_drops(self) -> None:
        written = write_java("COMPUTE R = A * B.", "A:9(3),B:9(3),R:9(4)", drop_digits=True)
        assert written is not None and written.check.same
        assert "remainder" in written.java


def test_the_audit_of_a_source() -> None:
    source = PROGRAM + "           COMPUTE WS-GROSS ROUNDED = WS-INCOME / WS-LIMIT * 0.22.\n"
    report = audit_source(source)
    last = report["results"][-1]
    assert last["ibm_differs"] is not None and last["drift_detected"]
    assert "divide" in last["java"]
    assert report["summary"]["total_statements"] == 4
