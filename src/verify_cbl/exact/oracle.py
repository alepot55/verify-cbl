"""Runs the two languages for real: GnuCOBOL (`cobc`) and a JVM (`java`, 17 or later).

This is the check on everything else in this package: a rule written in `cobol.py` or `java.py`
counts only as far as a compiler agrees with it.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from verify_cbl.exact.cobol import Field
from verify_cbl.exact.terms import decimal_text

Row = Mapping[str, Fraction]


class NoCompiler(Exception):
    """`cobc` or `java` is not installed."""


class DidNotRun(Exception):
    """A compiler refused the source, or the program stopped."""


def cobc() -> str | None:
    """The COBOL compiler: `COBC` in the environment, or the one on the path."""
    return os.environ.get("COBC") or shutil.which("cobc")


def java() -> str | None:
    return shutil.which("java")


@dataclass(frozen=True)
class CobolCase:
    """A statement, its fields, the inputs to try, and the fields to read at the end."""

    statement: str
    fields: tuple[Field, ...]
    rows: tuple[Row, ...]
    outputs: tuple[str, ...]


def picture(f: Field) -> str:
    whole = f"9({f.whole})" if f.whole else ""
    return ("S" if f.signed else "") + whole + (f"V9({f.decimals})" if f.decimals else "")


def _run(command: Sequence[str], folder: str, seconds: int) -> str:
    done = subprocess.run(
        command, cwd=folder, capture_output=True, text=True, timeout=seconds, check=False
    )
    if done.returncode:
        said = "\n".join(
            x for x in (done.stderr or done.stdout).splitlines() if not x.startswith("Picked up ")
        ).strip()
        raise DidNotRun(f"{Path(command[0]).name} stopped: {said[:800]}")
    return done.stdout


def run_cobol(
    cases: Sequence[CobolCase], options: Sequence[str] = (), usage: str = "", seconds: int = 120
) -> list[list[dict[str, Fraction]]]:
    """For each case and each row, the value of the outputs after the statement."""
    compiler = cobc()
    if compiler is None:
        raise NoCompiler("cobc is not installed: GnuCOBOL is needed to run COBOL")
    data, code = [], []
    for c, case in enumerate(cases):
        names = {f.name: f"V{c}-{n}" for n, f in enumerate(case.fields)}
        for f in case.fields:
            data.append(f"01 {names[f.name]} PIC {picture(f)}{' ' + usage if usage else ''}.")
        # The longest names first, so that A does not change A-B.
        pattern = "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True))
        body = re.sub(
            rf"(?<!\w)(?<!\w-)({pattern})(?![\w-])",
            lambda m, names=names: names[m.group().upper()],  # type: ignore[misc]
            case.statement.strip().rstrip("."),
            flags=re.IGNORECASE,
        )
        code.append(f"CASE-{c}.\n    {body}.")
        for row in case.rows:
            code.append(f"RUN-{c}-{len(code)}.")
            for f in case.fields:
                code.append(f"    MOVE {decimal_text(Fraction(row[f.name]))} TO {names[f.name]}.")
            code.append(f"    PERFORM CASE-{c}.")
            for name in case.outputs:
                code.append(f'    DISPLAY "{c} {name} " {names[name.upper()]}.')
    # The bodies come first in the source and must not run on their own.
    bodies = [x for x in code if x.startswith("CASE-")]
    runs = [x for x in code if not x.startswith("CASE-")]
    source = "\n".join(
        ["IDENTIFICATION DIVISION.", "PROGRAM-ID. CHECKER.", "DATA DIVISION."]
        + ["WORKING-STORAGE SECTION.", *data, "PROCEDURE DIVISION.", *runs, "STOP RUN."]
        + bodies
    )
    source = "\n".join(piece for line in source.split("\n") for piece in _short(line)) + "\n"
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "checker.cob").write_text(source)
        _run([compiler, "-x", "-free", *options, "-o", "checker", "checker.cob"], folder, seconds)
        printed = _run([str(Path(folder, "checker"))], folder, seconds)
    lines = iter(printed.splitlines())
    out: list[list[dict[str, Fraction]]] = []
    for c, case in enumerate(cases):
        rows = []
        for _ in case.rows:
            found = {}
            for name in case.outputs:
                number, shown, value = next(lines).split()
                if (number, shown) != (str(c), name):
                    raise DidNotRun("the program printed something else")
                found[name] = Fraction(value)
            rows.append(found)
        out.append(rows)
    return out


def _short(line: str) -> list[str]:
    """Break a line at a blank before column 200: free format has a limit too."""
    out = []
    while len(line) > 200:
        at = line.rfind(" ", 0, 200)
        out.append(line[:at])
        line = "    " + line[at:]
    return [*out, line]


@dataclass(frozen=True)
class JavaCase:
    """A line that computes a value, the types of its names, and the inputs to try."""

    line: str
    types: tuple[tuple[str, str, int], ...]
    """Name, Java type and number of decimals."""
    rows: tuple[Row, ...]


def _java_literal(value: Fraction, kind: str, scale: int) -> str:
    if kind == "BigDecimal":
        text = decimal_text(value)
        whole, _, digits = text.partition(".")
        digits = digits.ljust(scale, "0")
        return f'new BigDecimal("{whole}{"." + digits if digits else ""}")'
    if kind == "double":
        return f"{decimal_text(value)}{'' if '.' in decimal_text(value) else '.0'}"
    return f"{decimal_text(value)}{'L' if kind == 'long' else ''}"


def run_java(cases: Sequence[JavaCase], seconds: int = 120) -> list[list[Fraction | None]]:
    """For each case and each row, the value of the line. `None` when it throws."""
    runtime = java()
    if runtime is None:
        raise NoCompiler("java is not installed: a JDK, 17 or later, is needed to run Java")
    parts, calls = [], []
    for c, case in enumerate(cases):
        line = case.line.strip().rstrip(";").replace("this.", "")
        declared = re.match(r"(?:final\s+)?([A-Za-z]\w*)\s+([A-Za-z_]\w*)\s*=(?!=)", line)
        plain = re.match(r"([A-Za-z_]\w*)\s*=(?!=)", line)
        if declared:
            body = f"{line}; return {declared.group(2)};"
        else:
            body = f"return {line[plain.end():] if plain else line};"
        listed = ", ".join(f"{kind} {name}" for name, kind, _ in case.types)
        parts.append(f"static Object c{c}({listed}) {{ {body} }}")
        calls.append(f"static void r{c}() {{")
        for row in case.rows:
            values = ", ".join(_java_literal(Fraction(row[n]), k, s) for n, k, s in case.types)
            calls.append(
                f"try {{ show(c{c}({values})); }} catch (ArithmeticException | NumberFormatException e) {{ show(null); }}"
            )
        calls.append("}")
    source = "\n".join(
        ["import java.math.*;", "public class Checker {"]
        + ["static void show(Object o) { System.out.println(o == null ? \"-\" :"]
        + ["  o instanceof BigDecimal b ? b.toPlainString() :"]
        + ["  o instanceof Double d && (d.isNaN() || d.isInfinite()) ? \"-\" :"]
        + ["  o instanceof Double d ? new BigDecimal(d).toPlainString() : o.toString()); }"]
        + [*parts, *calls, "public static void main(String[] args) {"]
        + [f"r{c}();" for c in range(len(cases))]
        + ["} }"]
    )
    with tempfile.TemporaryDirectory() as folder:
        Path(folder, "Checker.java").write_text(source)
        printed = _run([runtime, "-Xshare:auto", "Checker.java"], folder, seconds)
    lines = iter(printed.split())
    return [
        [None if (x := next(lines)) == "-" else Fraction(x) for _ in case.rows] for case in cases
    ]
