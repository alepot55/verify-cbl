"""Seeds rounding and precision faults in Java that is right, and counts who finds them.

    python -m benchmarks.seeded            # needs GnuCOBOL and a JVM, about two minutes
    python -m benchmarks.seeded --old DIR  # also asks the version of verify-cbl in DIR

The COBOL is the 42 formulas of `cases.py` and every other COMPUTE of the programs in `tests`. For
each, `write_java` writes a line that is proved the same. Then one thing in the line is changed, in
the ways people and models get it wrong. A change can also make no difference: that is a proof, not
a miss. Every difference that is found is run for real, on GnuCOBOL and on the JVM.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
from collections import Counter
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from benchmarks.cases import BENCHMARK_CASES
from verify_cbl.exact import UNREAD, Answer, Field, check_statement, fields_from, fields_of
from verify_cbl.exact import cobol as C
from verify_cbl.exact import java as J
from verify_cbl.exact import terms as T
from verify_cbl.exact.check import NOISE, owners
from verify_cbl.exact.fast import compile_terms
from verify_cbl.exact.oracle import CobolCase, JavaCase, picture, run_cobol, run_java
from verify_cbl.exact.write import write_java
from verify_cbl.parsers import find_computes
from verify_cbl.scanners import DataDivisionScanner

ROOT = Path(__file__).parent.parent
TESTS = 10_000
"""How many random inputs the plain test tries for each fault."""

Fields = dict[str, Field]


@dataclass
class Seeded:
    fault: str
    cobol: str
    fields: Fields
    java: str
    answer: str = ""
    how: str = ""
    seconds: float = 0.0
    inputs: dict[str, Fraction] | None = None
    amounts: tuple[Fraction, Fraction | None] | None = None
    double: bool = False
    first_test: int | None = None
    """The first random input that shows the fault."""

    @property
    def tested(self) -> bool:
        """The random tests leave out powers: most inputs overflow, and each takes milliseconds."""
        return "**" not in self.cobol


def statements() -> Iterator[tuple[str, Fields]]:
    seen = set()
    for case in BENCHMARK_CASES:
        seen.add(case["cobol"])
        yield case["cobol"], fields_from(case["vars"])
    for path in sorted(ROOT.glob("tests/*/*.cbl")):
        source = path.read_text()
        fields = fields_of(DataDivisionScanner().scan_content(source).symbol_table)
        for text, _ in find_computes(source):
            if text not in seen:
                seen.add(text)
                yield text, fields


def faults(java: str) -> Iterator[tuple[str, str]]:
    """The line with one thing changed."""
    last = re.search(r"\.setScale\((\d+), RoundingMode\.(\w+)\);$", java)
    assert last
    right = last[2]
    for mode in ("HALF_UP", "DOWN", "HALF_EVEN"):
        if mode != right:
            yield f"rounds {mode} at the end", java[: last.start(2)] + mode + ");"
    divide = re.compile(r", (\d\d+), RoundingMode\.DOWN\)")
    if divide.search(java):
        for digits, mode in ((20, "HALF_UP"), (10, "HALF_UP"), (4, "HALF_UP"), (6, "DOWN")):
            yield f"divides to {digits} decimals, {mode}", divide.sub(f", {digits}, RoundingMode.{mode})", java)
        yield "divides with DECIMAL64", divide.sub(", MathContext.DECIMAL64)", java)
        yield "divides with DECIMAL32", divide.sub(", MathContext.DECIMAL32)", java)
    first = re.search(r"\.(?:multiply|divide)\((?:[^()]|\([^()]*\))*\)(?=\.(?!setScale))", java)
    if first:
        cut = f".setScale({last[1]}, RoundingMode.HALF_UP)"
        yield "rounds in the middle too", java[: first.end()] + cut + java[first.end() :]
    body = java[: last.start()].partition(" = ")[2]
    if plain := _as_double(body):
        start = java.partition(" = ")[0]
        name = start.split()[-1]
        big, double = ("BigDecimal ", "double ") if " " in start else ("", "")
        tens = "1" + "0" * int(last[1])
        yield "double, Math.round", f"{double}{name} = Math.round({plain} * {tens}.0) / {tens}.0;"
        yield (
            "double, then BigDecimal.valueOf",
            f"{big}{name} = BigDecimal.valueOf({plain}).setScale({last[1]}, RoundingMode.{right});",
        )


def _as_double(text: str) -> str | None:
    """The same formula with + - * / on doubles."""
    e = J.read_line(text).value

    def write(n: object) -> str:
        if isinstance(n, J.Id):
            return n.name
        if isinstance(n, J.New):
            digits = n.arguments[0]
            assert isinstance(digits, J.Text)
            return digits.value if "." in digits.value else digits.value + ".0"
        if isinstance(n, J.Method):
            signs = {"add": "+", "subtract": "-", "multiply": "*", "divide": "/"}
            if n.name in signs:
                return f"({write(n.of)} {signs[n.name]} {write(n.arguments[0])})"
            if n.name == "negate":
                return f"(-{write(n.of)})"
        raise ValueError(n)

    try:
        return write(e)
    except ValueError:
        return None


def judge(s: Seeded) -> Seeded:
    """The answer of verify-cbl, and how many random inputs a plain test needs."""
    started = time.perf_counter()
    check = check_statement(s.cobol, s.java, s.fields)
    s.seconds = time.perf_counter() - started
    v = check.verdict
    s.answer, s.how, s.double = v.answer.value, v.how.value, check.double
    if v.answer is Answer.DIFFERENT and v.inputs is not None and v.left is not None:
        s.inputs, s.amounts = v.inputs, (v.left, v.right)
    if s.tested:
        s.first_test = _plain_test(s)
    return s


def _plain_test(s: Seeded) -> int | None:
    """Random inputs over the whole PIC, none of them chosen."""
    machine = C.Machine(s.fields)
    machine.run([C.read_statement(s.cobol)])
    line = J.read_line(s.java)
    names = J.names_of(line.value)
    owned = owners(names | {line.name}, s.fields)
    target = owned[line.name]
    value, java = J.line_value(
        s.java, {n: (T.var(owned[n]), s.fields[owned[n]].decimals) for n in names}
    )
    left = machine.load(target)
    ignored = T.either(machine.undefined, machine.overflow)
    tests = (ignored, java.throws, left, value.term)
    used = sorted(T.variables(*tests))
    run = compile_terms(tests, used, [s.fields[n].decimals for n in used])
    slack = NOISE / 10 ** s.fields[target].decimals if value.type == "double" else 0
    r = random.Random(1)
    done = 0
    for _ in range(TESTS * 20):
        point = tuple(r.randint(s.fields[n].domain.low, s.fields[n].domain.high) for n in used)
        skip, throws, a, b = run(point)
        if skip:
            continue
        done += 1
        if throws or abs(Fraction(*a) - Fraction(*b)) > slack:
            return done
        if done == TESTS:
            break
    return None


def confirm(found: list[Seeded]) -> int:
    """Runs each difference on GnuCOBOL and on the JVM. Returns how many are there for real."""
    cobol, java = [], []
    for s in found:
        assert s.inputs is not None
        machine = C.Machine(s.fields)
        statement = C.read_statement(s.cobol)
        machine.run([statement])
        named = sorted(C.names_of(statement))
        line = J.read_line(s.java)
        target = owners([line.name], s.fields)[line.name]
        row = {n: s.inputs.get(n, Fraction(0)) for n in named}
        cobol.append(CobolCase(s.cobol, tuple(s.fields[n] for n in named), (row,), (target,)))
        owned = owners(J.names_of(line.value), s.fields)
        kind = "double" if s.double or "valueOf" in s.java else "BigDecimal"
        types = tuple((n, kind, s.fields[f].decimals) for n, f in owned.items())
        java.append(JavaCase(s.java, types, ({n: s.inputs.get(f, Fraction(0)) for n, f in owned.items()},)))
    count = 0
    for s, ((left,),), ((right,),) in zip(
        found, ((x,) for x in run_cobol(cobol)), ((x,) for x in run_java(java)), strict=True
    ):
        assert s.amounts is not None
        target = next(iter(left))
        slack = NOISE / 10 ** s.fields[target].decimals if s.double else 0
        if (left[target], right) != s.amounts:
            print(f"  not as said: {s.cobol} {s.java} {s.inputs}: {left[target]}, {right}")
        elif right is None or abs(left[target] - right) > slack:
            count += 1
    return count


_OLD = """
import json, sys
from verify_cbl.agent import MigrationAgent
class Fixed:
    line = ""
    def generate(self, prompt, context=None): return self.line
    def reset(self): pass
model = Fixed()
agent = MigrationAgent(llm=model, max_attempts=1, verbose=False)
for text in sys.stdin:
    cobol, fields, model.line = json.loads(text)
    found = agent.translate(cobol, fields)
    result = found.attempts[-1].verification_result if found.attempts else None
    print(json.dumps("equal" if found.success and "".join((found.java_code or "").split()) == "".join(model.line.split()) else "another line" if found.success else "different" if result and result.counter_example else "refused"), flush=True)
"""


def ask_old(folder: str, seeded: list[Seeded]) -> list[str]:
    """The answers of another version, through its agent, which reads only BigDecimal."""
    lines = [
        json.dumps([s.cobol, ",".join(f"{n}:{picture(s.fields[n])}" for n in _used(s)), s.java]) + "\n"
        for s in seeded
    ]
    env = {**os.environ, "PYTHONPATH": str(Path(folder, "src"))}

    def ask(part: list[str]) -> list[str]:
        done = subprocess.run(
            [sys.executable, "-c", _OLD], input="".join(part), capture_output=True, text=True,
            check=True, env=env,
        )  # fmt: skip
        return [json.loads(x) for x in done.stdout.splitlines()]

    many = os.cpu_count() or 1
    with ThreadPoolExecutor(many) as pool:
        parts = list(pool.map(ask, [lines[at::many] for at in range(many)]))
    return [parts[n % many][n // many] for n in range(len(lines))]


def _used(s: Seeded) -> list[str]:
    return sorted(C.names_of(C.read_statement(s.cobol)))


def seed_all() -> tuple[int, list[Seeded]]:
    lines, seeded = 0, []
    for cobol, fields in statements():
        try:
            written = write_java(cobol, fields)
        except UNREAD:
            continue
        if written is None or written.check.assumed:
            continue
        lines += 1
        seeded += [Seeded(what, cobol, fields, java) for what, java in faults(written.java)]
    return lines, seeded


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", help="A checkout of another version of verify-cbl.")
    parser.add_argument("--json", type=Path, help="Where to save the counts.")
    asked = parser.parse_args()
    lines, seeded = seed_all()
    with ProcessPoolExecutor() as pool:
        judged = list(pool.map(judge, seeded, chunksize=4))
    different = [s for s in judged if s.answer == "different"]
    tried = [s for s in different if s.tested]
    late = [s for s in judged if s.answer != "different" and s.first_test is not None]
    times = sorted(s.seconds for s in judged)
    counts: dict[str, object] = {
        "statements": lines,
        "faults": len(judged),
        "answers": dict(Counter(s.answer for s in judged)),
        "proved_by": dict(Counter(s.how for s in judged if s.answer == "equal")),
        "differences_confirmed_by_the_compilers": confirm(different),
        "differences_a_random_test_shows_and_verify_cbl_does_not": len(late),
        "missed_by_random_tests": {
            str(n): sum(s.first_test is None or s.first_test > n for s in tried)
            for n in (100, 1000, TESTS)
        },
        "differences_tried_with_random_tests": len(tried),
        "median_ms": round(times[len(times) // 2] * 1000, 1),
        "slowest_ms": round(times[-1] * 1000),
    }
    for fault in dict.fromkeys(s.fault for s in judged):
        rows = [s for s in judged if s.fault == fault]
        found = [s for s in rows if s.answer == "different"]
        hidden = sum(s.tested and s.first_test is None for s in found)
        print(f"{fault:36} {len(rows):4} seeded {len(found):4} differ {hidden:4} hidden from {TESTS:,} tests")
    for s in judged:
        if s.answer == "unknown":
            print("not decided:", s.cobol, s.java)
    if asked.old:
        big = [s for s in judged if not s.fault.startswith("double")]
        old = ask_old(asked.old, big)
        truth = Counter((a, s.answer) for a, s in zip(old, big, strict=True))
        counts["old"] = {f"{a}, in fact {b}": n for (a, b), n in sorted(truth.items())}
    print(json.dumps(counts, indent=2))
    if asked.json:
        asked.json.write_text(json.dumps(counts, indent=2) + "\n")


if __name__ == "__main__":
    main()
