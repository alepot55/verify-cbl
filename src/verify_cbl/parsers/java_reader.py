"""Reads a line of Java before it is parsed: its arithmetic and its last rounding.

`JavaMathParser` knows `+ - * /`. A line written with `BigDecimal` calls is first turned
into that notation. What the notation cannot say, a rounding in the middle of the formula
or a division that can throw, is refused: a check must not pass on a line it did not read.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from verify_cbl.ir import RoundingMode
from verify_cbl.parsers.bigdecimal_simplifier import BigDecimalSimplifier
from verify_cbl.parsers.java import JavaParseError

_BIGDECIMAL = re.compile(
    r"\bBigDecimal\b|\.\s*(?:add|subtract|multiply|divide|pow|setScale)\s*\("
)
_ROUNDS = re.compile(r"\.\s*(divide|setScale)\s*\(")
_TYPES = re.compile(r"\b(?:double|float|Double|Float|BigDecimal)\s+(?=[A-Za-z_]\w*\s*=)")

ENOUGH_DECIMALS = 10
"""From this many decimals on, a division in the middle counts as exact."""


@dataclass(frozen=True)
class JavaReading:
    """A line of Java, ready for `JavaMathParser`."""

    code: str
    rounding: RoundingMode | None
    scale: int


@dataclass(frozen=True)
class _Call:
    method: str
    arguments: list[str]
    is_last: bool


def _split_arguments(text: str) -> list[str]:
    arguments, depth, current = [], 0, ""
    for char in text:
        depth += (char == "(") - (char == ")")
        if char == "," and depth == 0:
            arguments.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip():
        arguments.append(current.strip())
    return arguments


def _rounding_calls(code: str) -> Iterator[_Call]:
    """Every `divide` and `setScale`, and whether it is the last thing the line does."""
    for match in _ROUNDS.finditer(code):
        depth, end = 1, match.end()
        while end < len(code) and depth:
            depth += (code[end] == "(") - (code[end] == ")")
            end += 1
        before = code[: match.start()]
        yield _Call(
            method=match.group(1),
            arguments=_split_arguments(code[match.end() : end - 1]),
            is_last=before.count("(") == before.count(")")
            and re.fullmatch(r"\s*;?\s*", code[end:]) is not None,
        )


def _mode(argument: str) -> RoundingMode | None:
    name = re.sub(r"^(?:RoundingMode\.|BigDecimal\.ROUND_)", "", argument)
    if name == RoundingMode.HALF_CEILING.name:  # Math.round, not a java.math.RoundingMode
        return None
    return RoundingMode.__members__.get(name)


def _always_ends(divisor: str) -> bool:
    """Whether dividing by this always gives a finite number of decimals: 100 yes, 3 no."""
    literal = re.fullmatch(r'new\s+BigDecimal\s*\(\s*"?([\d.]+)"?\s*\)', divisor)
    if divisor in ("BigDecimal.ONE", "BigDecimal.TEN"):
        return True
    if literal is None:
        return False
    try:
        number = int(Decimal(literal.group(1)).normalize().scaleb(20))
    except InvalidOperation:
        return False
    while number and number % 2 == 0:
        number //= 2
    while number and number % 5 == 0:
        number //= 5
    return number == 1


def unread_rounding(code: str) -> str | None:
    """Why the rounding of this line cannot be checked, or None if it can."""
    for call in _rounding_calls(code):
        arguments = call.arguments
        if call.method == "setScale":
            if len(arguments) != 2 or not arguments[0].isdigit() or _mode(arguments[1]) is None:
                return f"setScale({', '.join(arguments)}) needs a number and a known RoundingMode"
            if not call.is_last:
                return "a setScale in the middle of the formula rounds twice: only the last is read"
        elif len(arguments) == 1:
            if not _always_ends(arguments[0]):
                return (
                    f"divide({arguments[0]}) without a scale throws ArithmeticException "
                    "when the decimals do not end"
                )
        elif len(arguments) == 2:
            if arguments[1] != "MathContext.DECIMAL128":
                return f"divide(..., {arguments[1]}) is not read: give a scale and a RoundingMode"
        elif not arguments[1].isdigit() or _mode(arguments[2]) is None:
            return f"divide(..., {', '.join(arguments[1:])}) needs a number and a known RoundingMode"
        elif int(arguments[1]) < ENOUGH_DECIMALS and not call.is_last:
            return (
                f"a divide with {arguments[1]} decimals in the middle of the formula rounds twice: "
                f"use {ENOUGH_DECIMALS} or more"
            )
    return None


def read_java(code: str, rounding: RoundingMode | None, scale: int = 2) -> JavaReading:
    """Turn a line of Java into plain arithmetic and its last rounding.

    Args:
        code: The line, with `double` or with `BigDecimal`.
        rounding: What to assume when the line itself does not round.
        scale: The decimals that go with it.

    Raises:
        JavaParseError: If the line rounds in a way that cannot be checked.
    """
    code = _TYPES.sub("", code.replace("this.", "").strip())
    if not _BIGDECIMAL.search(code):
        return JavaReading(code, rounding, scale)

    if reason := unread_rounding(code):
        raise JavaParseError(reason)

    for call in _rounding_calls(code):
        if call.is_last and len(call.arguments) > 1:
            *_, decimals, mode = call.arguments
            if decimals.isdigit():
                rounding, scale = _mode(mode), int(decimals)

    return JavaReading(BigDecimalSimplifier().simplify(code).simplified_code, rounding, scale)
