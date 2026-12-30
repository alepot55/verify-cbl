"""Writes the line of Java that a COBOL statement asks for, and proves it."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from verify_cbl.exact import cobol as C
from verify_cbl.exact import terms as T
from verify_cbl.exact.check import Check, _complete, check_statement, fields_from
from verify_cbl.exact.cobol import GNUCOBOL, CobolUnread, Field
from verify_cbl.exact.prove import Limits
from verify_cbl.utils.naming import cobol_to_java_name

_MODES = {
    T.DOWN: "DOWN", T.UP: "UP", T.FLOOR: "FLOOR", T.CEILING: "CEILING",
    T.HALF_UP: "HALF_UP", T.HALF_DOWN: "HALF_DOWN", T.HALF_EVEN: "HALF_EVEN",
}  # fmt: skip
_METHODS = {"+": "add", "-": "subtract", "*": "multiply"}


@dataclass(frozen=True)
class Written:
    """A line of Java, and what the check found about it."""

    java: str
    check: Check


def write_java(
    cobol: str,
    fields: Mapping[str, Field] | str = "",
    *,
    dialect: str = GNUCOBOL,
    drop_digits: bool = False,
    name: Callable[[str], str] = cobol_to_java_name,
    limits: Limits | None = None,
) -> Written | None:
    """The `BigDecimal` line for a COMPUTE, or `None` when no line was proved.

    Args:
        cobol: One COMPUTE, ADD, SUBTRACT, MULTIPLY, DIVIDE or MOVE with one result.
        fields: The PIC of the fields.
        dialect: As in `check_statement`.
        drop_digits: Whether the Java drops the first digits of a result that is too long for its
            field, as COBOL does. Without it the line is right wherever the result fits.
        name: The Java name of a field.
        limits: How long to look.

    Raises:
        CobolUnread: If the statement is not read, or has no single line in Java.
    """
    given = fields_from(fields) if isinstance(fields, str) else dict(fields)
    statement = C.read_statement(cobol)
    known, _ = _complete(given, C.names_of(statement))
    for drops in (False, True) if drop_digits else (False,):
        java = _line(statement, C.Machine(known, dialect), name, drops)
        check = check_statement(cobol, java, known, dialect=dialect, limits=limits)
        if check.same or (check.same_when_it_fits and not drop_digits):
            return Written(java, check)
    return None


def _line(s: C.Statement, machine: C.Machine, name: Callable[[str], str], drop_digits: bool) -> str:
    if isinstance(s, C.Move) and len(s.targets) == 1:
        target, mode, value = s.targets[0], T.DOWN, s.value
        dmax = 0
    elif isinstance(s, C.Assign) and len(s.targets) == 1 and not s.with_phrase:
        (target, mode), value = s.targets[0], s.value
        dmax = machine._dmax((value,), s.targets)
    else:
        raise CobolUnread("only a statement with one result has a line of Java")
    f = machine.field_of(target)
    text = f"{_expr(value, machine, name, dmax)}.setScale({f.decimals}, RoundingMode.{_MODES[mode]})"
    if drop_digits:
        text += f'.remainder(new BigDecimal("{f.limit}"))'
    if drop_digits and not f.signed:
        text += ".abs()"
    result = _name(target, name)
    # A field that is also an input is there already: Java refuses to declare it twice.
    known = _reads(value, target)
    return f"{'' if known else 'BigDecimal '}{result} = {text};"


def _reads(e: C.Expr, field: str) -> bool:
    if isinstance(e, C.Name):
        return e.text == field
    if isinstance(e, C.Minus):
        return _reads(e.of, field)
    if isinstance(e, C.Call):
        return any(_reads(a, field) for a in e.arguments)
    return not isinstance(e, C.Number) and (_reads(e.left, field) or _reads(e.right, field))


def _name(field: str, name: Callable[[str], str]) -> str:
    if "(" in field:
        raise CobolUnread("a field with a subscript has no line of Java")
    return name(field)


def _expr(e: C.Expr, machine: C.Machine, name: Callable[[str], str], dmax: int) -> str:
    def inner(x: C.Expr) -> str:
        return _expr(x, machine, name, dmax)

    if isinstance(e, C.Number):
        return f'new BigDecimal("{e.text}")'
    if isinstance(e, C.Name):
        return _name(e.text, name)
    if isinstance(e, C.Minus):
        return f"{inner(e.of)}.negate()"
    if isinstance(e, C.Call):
        args = [inner(a) for a in e.arguments]
        if e.function == "ABS":
            return f"{args[0]}.abs()"
        if e.function in ("INTEGER", "INTEGER-PART"):
            mode = "FLOOR" if e.function == "INTEGER" else "DOWN"
            return f"{args[0]}.setScale(0, RoundingMode.{mode})"
        if e.function in ("MAX", "MIN"):
            return args[0] + "".join(f".{e.function.lower()}({a})" for a in args[1:])
        raise CobolUnread(f"FUNCTION {e.function} has no line of Java")
    if e.op == "**":
        power = e.right.text if isinstance(e.right, (C.Number, C.Name)) else ""
        if not re.fullmatch(r"\d+", power):
            power = f"{inner(e.right)}.intValue()"
        return f"{inner(e.left)}.pow({power})"
    if e.op != "/":
        return f"{inner(e.left)}.{_METHODS[e.op]}({inner(e.right)})"
    left, right = machine.value(e.left, dmax), machine.value(e.right, dmax)
    extra = left.decimals - right.decimals
    decimals = C._MAX_DIGITS + max(extra, 0) if machine.dialect == GNUCOBOL else max(extra, dmax)
    return f"{inner(e.left)}.divide({inner(e.right)}, {decimals}, RoundingMode.DOWN)"


