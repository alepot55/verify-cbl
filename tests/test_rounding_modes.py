"""Every rounding mode gives the number that Java gives, in the proof and in the random search."""

from __future__ import annotations

from decimal import Decimal

import pytest
import z3
from typer.testing import CliRunner

from verify_cbl.agent import MigrationAgent
from verify_cbl.cli import app
from verify_cbl.engine.fuzzing import _compile_expr_decimal, _compile_expr_float
from verify_cbl.engine.strategies import DecimalStrategy, Float64Strategy
from verify_cbl.ir import FunctionCall, NumericType, RoundingMode, RoundingOp, Variable
from verify_cbl.parsers import JavaParseError, read_java

VALUES = ["-2.5", "-1.5", "-1.25", "-1", "-0.75", "-0.5", "0", "0.5", "1.25", "1.5", "2.5", "3"]

# The table of java.math.RoundingMode, and Math.round for HALF_CEILING.
EXPECTED = {
    RoundingMode.HALF_UP: [-3, -2, -1, -1, -1, -1, 0, 1, 1, 2, 3, 3],
    RoundingMode.HALF_EVEN: [-2, -2, -1, -1, -1, 0, 0, 0, 1, 2, 2, 3],
    RoundingMode.HALF_CEILING: [-2, -1, -1, -1, -1, 0, 0, 1, 1, 2, 3, 3],
    RoundingMode.DOWN: [-2, -1, -1, -1, 0, 0, 0, 0, 1, 1, 2, 3],
    RoundingMode.UP: [-3, -2, -2, -1, -1, -1, 0, 1, 2, 2, 3, 3],
    RoundingMode.FLOOR: [-3, -2, -2, -1, -1, -1, 0, 0, 1, 1, 2, 3],
    RoundingMode.CEILING: [-2, -1, -1, -1, 0, 0, 0, 1, 2, 2, 3, 3],
}


@pytest.mark.parametrize("mode", list(RoundingMode))
class TestEveryMode:
    @pytest.mark.parametrize("strategy", [DecimalStrategy(), Float64Strategy()])
    def test_in_the_proof(self, mode: RoundingMode, strategy) -> None:
        found = [
            z3.simplify(
                strategy.to_real(
                    strategy.apply_rounding(strategy.create_constant(Decimal(value)), 0, mode)
                )
            ).as_fraction()
            for value in VALUES
        ]
        assert found == EXPECTED[mode]

    @pytest.mark.parametrize(
        ("compile_", "number"), [(_compile_expr_decimal, Decimal), (_compile_expr_float, float)]
    )
    def test_in_the_random_search(self, mode: RoundingMode, compile_, number) -> None:
        x = Variable(name="X", type_=NumericType.DECIMAL)
        rounded = compile_(RoundingOp(operand=x, scale=0, mode=mode))
        assert [rounded({"X": number(value)}) for value in VALUES] == EXPECTED[mode]
        cents = compile_(RoundingOp(operand=x, scale=2, mode=mode))
        assert cents({"X": number("0.25")}) == number("0.25")


@pytest.mark.parametrize(
    ("compile_", "number"), [(_compile_expr_decimal, Decimal), (_compile_expr_float, float)]
)
def test_function_integer_is_the_floor(compile_, number) -> None:
    x = Variable(name="X", type_=NumericType.DECIMAL)
    integer = compile_(FunctionCall(function_name="INTEGER", arguments=(x,)))
    assert [integer({"X": number(value)}) for value in VALUES] == EXPECTED[RoundingMode.FLOOR]


def check(cobol: str, variables: str, java: str, *options: str) -> int:
    arguments = ["check", "--cobol", cobol, "--cobol-vars", variables, "--java", java, *options]
    return CliRunner().invoke(app, arguments).exit_code


class TestNoFalseProof:
    @pytest.mark.parametrize("options", [(), ("--hybrid",)])
    @pytest.mark.parametrize("mode", ["HALF_EVEN", "UP", "DOWN", "FLOOR", "CEILING"])
    def test_rounded_is_only_half_up(self, mode: str, options: tuple[str, ...]) -> None:
        """60.75 * 0.22 is 13.365: COBOL gives 13.37 and HALF_EVEN 13.36."""
        java = f'tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.{mode});'
        cobol, variables = "COMPUTE TAX ROUNDED = AMOUNT * 0.22.", "AMOUNT:9(5)V99,TAX:9(5)V99"
        assert check(cobol, variables, java, "--java-vars", "amount:60:61", *options) == 1
        good = java.replace(mode, "HALF_UP")
        assert check(cobol, variables, good, "--java-vars", "amount:60:61", *options) == 0

    def test_math_round_differs_below_zero(self) -> None:
        cobol, variables = "COMPUTE R ROUNDED = A * 0.5.", "A:S9(3),R:S9(3)"
        java = "r = Math.round(a * 0.5);"
        assert check(cobol, variables, java, "--java-vars", "a:-10:-1") == 1
        assert check(cobol, variables, java, "--java-vars", "a:1:10") == 0

    def test_half_ceiling_is_not_a_java_mode(self) -> None:
        with pytest.raises(JavaParseError):
            read_java("a.multiply(b).setScale(2, RoundingMode.HALF_CEILING)", None)

    @pytest.mark.parametrize(
        ("mode", "passes"),
        [("DOWN", True), ("HALF_EVEN", False), ("UP", False), ("HALF_DOWN", False)],
    )
    def test_the_agent_reads_the_mode(self, mode: str, passes: bool) -> None:
        """A mode it did not know used to count as DOWN."""

        class FixedLLM:
            def generate(self, prompt: str, context: dict | None = None) -> str:
                return (
                    'BigDecimal tax = amount.multiply(new BigDecimal("0.22"))'
                    f".setScale(2, RoundingMode.{mode});"
                )

            def reset(self) -> None:
                pass

        result = MigrationAgent(llm=FixedLLM(), max_attempts=1).translate(
            "COMPUTE WS-TAX = WS-AMOUNT * 0.22.", "WS-TAX:9(5)V99,WS-AMOUNT:9(5)V99"
        )
        assert result.success is passes
