"""Random COBOL, Java and formulas, checked against the real compilers and against every input.

The tests run a small number of them. To run more, each time with other lines:

    python -m tests.random_lines cobol 1 2 3      # against GnuCOBOL
    python -m tests.random_lines java 1 2 3       # against the JVM
    python -m tests.random_lines proofs 1 2 3     # each proof tried on every input
"""

from __future__ import annotations

import itertools
import random
import sys
from collections import Counter
from dataclasses import dataclass, field
from fractions import Fraction

from verify_cbl.exact import cobol as C
from verify_cbl.exact import java as J
from verify_cbl.exact import terms as T
from verify_cbl.exact.fast import compile_terms
from verify_cbl.exact.oracle import CobolCase, JavaCase, run_cobol, run_java
from verify_cbl.exact.prove import Answer, Limits, Question, decide


@dataclass
class Tally:
    compared: int = 0
    left_out: int = 0
    """Inputs on which there is no amount, such as a division by zero."""
    wrong: list[str] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=Counter)


# --- COBOL

PICTURES = ["9(3)", "9(5)V99", "S9(5)V99", "V9(4)", "S9(2)V9(3)", "9(4)V9", "S9(7)", "9(2)"]
ROUNDED = [
    "", "ROUNDED", "ROUNDED MODE NEAREST-EVEN", "ROUNDED MODE AWAY-FROM-ZERO",
    "ROUNDED MODE TOWARD-GREATER", "ROUNDED MODE TOWARD-LESSER",
    "ROUNDED MODE NEAREST-TOWARD-ZERO", "ROUNDED MODE TRUNCATION",
]  # fmt: skip
NUMBERS = ["0.22", "3", "7", "100", "1.5", ".05", "12", "365", "0.333", "0"]
OTHER_STATEMENTS = [
    "MOVE AA TO RR",
    "MOVE -12345.678 TO RR",
    "ADD 1 TO RR",
    "DIVIDE AA BY BB GIVING RR REMAINDER CC",
    "IF AA > BB AND NOT CC = 0 COMPUTE RR = AA - CC ELSE MOVE BB TO RR END-IF",
    "EVALUATE TRUE WHEN AA > 100 MOVE 1 TO RR WHEN AA < BB OR CC = 5 MOVE CC TO RR "
    "WHEN OTHER COMPUTE RR = AA / 3 END-EVALUATE",
    "PERFORM 3 TIMES COMPUTE RR ROUNDED = RR * 1.1 + AA END-PERFORM",
]


def _cobol_formula(r: random.Random, depth: int) -> str:
    if depth == 0 or r.random() < 0.15:
        return r.choice(["AA", "BB", "CC"]) if r.random() < 0.75 else r.choice(NUMBERS)
    left = _cobol_formula(r, depth - 1)
    if r.randrange(9) == 8:
        return f"({left}) ** {r.choice('2304')}"
    return f"({left} {r.choice('+-*/*/')} {_cobol_formula(r, depth - 1)})"


def _cobol_statement(r: random.Random) -> str:
    formula = _cobol_formula(r, r.randrange(1, 4))
    mode = r.choice(ROUNDED[:2] * 3 + ROUNDED)
    kind = r.randrange(12)
    if kind == 10:
        return r.choice(OTHER_STATEMENTS)
    if kind == 11:
        return (
            f"IF {formula} >= BB COMPUTE RR {mode} = AA * 1.5 ELSE SUBTRACT 1 FROM RR END-IF"
        )
    plain = {
        6: f"ADD AA BB TO RR {mode}",
        7: f"SUBTRACT AA BB FROM CC GIVING RR {mode}",
        8: f"MULTIPLY AA BY RR {mode}",
        9: f"DIVIDE AA INTO RR {mode}",
    }.get(kind, f"COMPUTE RR {mode} = {formula}")
    if r.random() < 0.35:
        plain += " ON SIZE ERROR " + r.choice(["MOVE 7 TO CC", "CONTINUE"])
        plain += r.choice(["", " NOT ON SIZE ERROR MOVE 5 TO AA"])
        plain += f" END-{plain.split()[0]}"
    return plain


def _row(r: random.Random, fields: tuple[C.Field, ...]) -> dict[str, Fraction]:
    out = {}
    for f in fields:
        d, chance = f.domain, r.random()
        if chance < 0.25:
            step = r.choice([d.low, d.high, 0, 1, 5])
        elif chance < 0.6:
            step = r.randint(max(d.low, -3000), min(d.high, 3000))
        else:
            step = r.randint(d.low, d.high)
        out[f.name] = d.value(step)
    return out


def check_cobol_reader(seed: int, statements: int, usage: str = "") -> Tally:
    """What `cobol.py` says a statement leaves in its fields, against GnuCOBOL."""
    r, out = random.Random(seed), Tally()
    cases = []
    for _ in range(statements):
        fields = tuple(C.Field.from_picture(n, r.choice(PICTURES)) for n in ("AA", "BB", "CC", "RR"))
        rows = tuple(_row(r, fields) for _ in range(12))
        cases.append(CobolCase(_cobol_statement(r), fields, rows, ("RR", "CC", "AA")))
    for case, printed in zip(cases, run_cobol(cases, usage=usage), strict=True):
        machine = C.Machine({f.name: f for f in case.fields})
        machine.run([C.read_statement(case.statement)])
        for row, real in zip(case.rows, printed, strict=True):
            if T.evaluate(machine.undefined, row):
                out.left_out += 1
                continue
            for name in case.outputs:
                out.compared += 1
                mine = T.evaluate(machine.load(name), row)
                if mine != real[name]:
                    out.wrong.append(f"{case} {row} {name}: {mine}, GnuCOBOL {real[name]}")
    return out


# --- Java

MODES = ["HALF_UP", "HALF_DOWN", "HALF_EVEN", "DOWN", "UP", "FLOOR", "CEILING"]
BIG = [
    'new BigDecimal("0.22")', 'new BigDecimal("3")', 'new BigDecimal("2.50")', "BigDecimal.ONE",
    'new BigDecimal("365")', "BigDecimal.TEN", "BigDecimal.valueOf(0.22)", "BigDecimal.valueOf(5)",
    "BigDecimal.valueOf(125, 2)", "new BigDecimal(0.22)",
]  # fmt: skip
PLAIN = ["0.22", "3", "100", "1.5", "100.0", "12", "0.1", "1e-3", "365"]


def _big(r: random.Random, depth: int) -> str:
    if depth == 0 or r.random() < 0.1:
        return r.choice("abc") if r.random() < 0.65 else r.choice(BIG)
    a, b, mode = _big(r, depth - 1), _big(r, depth - 1), f"RoundingMode.{r.choice(MODES)}"
    digits = r.choice(
        ["MathContext.DECIMAL32", "MathContext.DECIMAL64", "MathContext.DECIMAL128",
         f"new MathContext({r.randint(1, 20)})", f"new MathContext({r.randint(1, 12)}, {mode})"]
    )  # fmt: skip
    return r.choice(
        [f"{a}.add({b})", f"{a}.subtract({b})", f"{a}.multiply({b})", f"{a}.divide({b})",
         f"{a}.divide({b}, {r.randint(0, 12)}, {mode})", f"{a}.divide({b}, {digits})",
         f"{a}.divide({b}, {mode})", f"{a}.setScale({r.randint(0, 4)}, {mode})", f"{a}.negate()",
         f"{a}.abs()", f"{a}.pow({r.randint(0, 3)})", f"{a}.multiply({b}, {digits})",
         f"{a}.add({b}, {digits})", f"{a}.round({digits})", f"{a}.max({b})", f"{a}.min({b})",
         f"{a}.remainder({b})", f"{a}.movePointLeft(2)", f"{a}.divideToIntegralValue({b})",
         f"{a}.setScale(2)", f"{a}.stripTrailingZeros()", f"({a}.compareTo({b}) > 0 ? {a} : {b})"]
    )  # fmt: skip


def _primitive(r: random.Random, depth: int) -> str:
    if depth == 0 or r.random() < 0.1:
        return r.choice("abc") if r.random() < 0.7 else r.choice(PLAIN)
    a, b, kind = _primitive(r, depth - 1), _primitive(r, depth - 1), r.randrange(16)
    if kind < 11:
        return f"({a} {'+-*/*/+-*/%'[kind]} {b})"
    return [
        f"Math.round({a})", f"Math.floor({a})", f"Math.abs({a})", f"(long) ({a})",
        f"({a} > {b} ? {a} : {b})",
    ][kind - 11]  # fmt: skip


def _java_case(r: random.Random, big: bool) -> JavaCase:
    if big:
        types = (("a", "BigDecimal", 2), ("b", "BigDecimal", r.choice([0, 3])), ("c", "BigDecimal", 4))
        line = f"BigDecimal x = {_big(r, r.randint(1, 4))}"
    else:
        kind = r.choice(["int", "long", "double"])
        types = (("a", "double", 2), ("b", kind, 0), ("c", "double", r.choice([1, 4])))
        e, mode = _primitive(r, r.randint(1, 4)), r.choice(MODES)
        line = r.choice(
            [e, f"double x = {e}", f"double x = Math.round({e} * 100.0) / 100.0",
             f"BigDecimal x = BigDecimal.valueOf({e} * 1.0).setScale(2, RoundingMode.{mode})",
             f"BigDecimal x = new BigDecimal({e} * 1.0).setScale(2, RoundingMode.{mode})"]
        )  # fmt: skip
    rows = []
    for _ in range(12):
        row = {}
        for name, _, scale in types:
            most = r.choice([3, 1000, 10**6, 10**9])
            step = r.choice([0, 1, 5, r.randint(-most, most), r.randint(0, most)])
            row[name] = Fraction(step, 10**scale)
        rows.append(row)
    return JavaCase(line, types, tuple(rows))


def check_java_reader(seed: int, lines: int) -> Tally:
    """What `java.py` says a line gives, to the last bit of a `double`, against the JVM."""
    r, out = random.Random(seed), Tally()
    cases = [_java_case(r, big=bool(n % 2)) for n in range(lines)]
    for case, printed in zip(cases, run_java(cases), strict=True):
        variables = {n: (T.var(n), scale) for n, _, scale in case.types}
        try:
            value, machine = J.line_value(case.line, variables, {n: k for n, k, _ in case.types})
        except J.JavaUnread as e:
            out.counts[str(e)] += 1
            continue
        doubles = any(k == "double" for _, k, _ in case.types)
        for row, real in zip(case.rows, printed, strict=True):
            throws = T.evaluate(machine.throws, row)
            if throws and doubles:  # an infinity in the middle can end in a number
                out.left_out += 1
                continue
            out.compared += 1
            mine = None if throws else T.evaluate(value.term, row)
            if mine != real:
                out.wrong.append(f"{case.line} {case.types} {row}: {mine}, Java {real}")
    return out


# --- proofs


def _formula(r: random.Random, depth: int, names: list[T.Term]) -> T.Term:
    if depth == 0 or r.random() < 0.15:
        number = r.choice(["0.22", "3", "7", "100", "0.5", "12", "0.05", "1.1", "2", "0.333", "1", "44"])
        return r.choice(names) if r.random() < 0.7 else T.const(number)
    a, b, kind = _formula(r, depth - 1, names), _formula(r, depth - 1, names), r.randrange(10)
    if kind < 2:
        return T.add(a, b)
    if kind < 4:
        return T.sub(a, b)
    if kind < 6:
        return T.mul(a, b)
    if kind < 8:
        return T.rounded(
            T.div(a, b), r.choice([2, 3, 4, 20, 38, 38]), r.choice([T.DOWN, T.DOWN, T.HALF_UP])
        )
    if kind == 8:
        return T.power(a, r.choice([T.const(2), T.rounded(T.absolute(names[0]), -1, T.DOWN)]))
    return T.ite(T.less(a, b), _formula(r, depth - 1, names), b)


def _nearly(r: random.Random, t: T.Term) -> T.Term:
    """The same formula written another way, or one that is a little wrong."""
    if not t.args or t.op in ("lt", "eq", "not", "and", "pow"):
        return t
    a, chance = [_nearly(r, x) for x in t.args], r.random()
    if t.op in ("add", "mul"):
        join = T.add if t.op == "add" else T.mul
        out = join(a[1], a[0]) if chance < 0.4 else join(a[0], a[1])
        if t.op == "mul" and a[1].op == "add" and chance > 0.7:
            out = T.add(T.mul(a[0], a[1].args[0]), T.mul(a[0], a[1].args[1]))
        if chance > 0.93:
            return T.shortest(T.double(out))
        return T.double(out) if chance > 0.85 else out
    if t.op == "div":
        return T.div(*a)
    if t.op == "ite":
        return T.ite(t.args[0], a[1], a[2])
    if t.op != "round":
        return t
    scale, mode = t.data
    if scale > 10:
        if chance < 0.3:
            return a[0]
        if chance < 0.5:
            other = r.choice([T.DOWN, T.HALF_UP, T.HALF_EVEN])
            return T.rounded(a[0], r.choice([18, 20, 25, 30]), other)
        if chance < 0.7:
            return T.significant(a[0], r.choice([16, 34]), T.HALF_EVEN)
        if chance < 0.8:
            return T.double(a[0])
    elif scale >= 0 and chance < 0.15:
        return T.rounded(a[0], scale, r.choice(T.MODES))
    elif scale >= 0 and chance < 0.25:
        return T.rounded(T.rounded(a[0], scale + r.randint(1, 8), r.choice([T.DOWN, mode])), scale, mode)
    return T.rounded(a[0], scale, mode)


def check_proofs(seed: int, formulas: int) -> Tally:
    """Every "equal" of the prover, tried again on all the inputs, one by one."""
    r, out = random.Random(seed), Tally()
    for _ in range(formulas):
        domains = {}
        for name in "xyz"[: r.choice([1, 2, 2])]:
            size, low = r.choice([30, 200]), r.choice([0, 0, 1, -30])
            domains[name] = T.Domain(low, low + size, r.choice([0, 1, 2]))
        names = [T.var(n) for n in domains]
        scale, mode = r.choice([0, 1, 2]), r.choice([T.DOWN, T.HALF_UP, T.HALF_UP, *T.MODES])
        core = _formula(r, r.randint(1, 3), names)
        left = T.rounded(core, scale, mode)
        other = mode if r.random() < 0.85 else r.choice(T.MODES)
        right, slack = T.rounded(_nearly(r, core), scale, other), Fraction(0)
        if r.random() < 0.25:
            right, slack = T.double(right), Fraction(1, 1000 * 10**scale)
        ignored = T.less(names[0], T.const(3)) if r.random() < 0.2 else T.FALSE
        question = Question(left, right, domains, ignored, T.FALSE, slack)
        # Often no input is tried first: a wrong step of the proof has nobody to stop it.
        limits = Limits(
            tries=r.choice([0, 0, 30]), solver_seconds=0.2, every_input=r.choice([0, 0, 10**6]),
            seconds=2, cases=30,
        )  # fmt: skip
        verdict = decide(question, limits)
        out.counts[f"{verdict.answer.value}, {verdict.how.value}"] += 1
        if verdict.answer is not Answer.EQUAL or left is right:
            continue
        test = compile_terms(
            (ignored, question.same), list(domains), [d.scale for d in domains.values()]
        )
        for point in itertools.product(*(range(d.low, d.high + 1) for d in domains.values())):
            out.compared += 1
            skip, same = test(point)
            if not skip and not same:
                out.wrong.append(f"{verdict.how.value}: {left} is not {right} at {point}, {domains}")
                break
    return out


def main() -> None:
    kind, *seeds = sys.argv[1:]
    check = {"cobol": check_cobol_reader, "java": check_java_reader, "proofs": check_proofs}[kind]
    for seed in seeds:
        found = check(int(seed), {"cobol": 200, "java": 300, "proofs": 500}[kind])
        print(
            f"{kind} {seed}: {found.compared:,} compared, {found.left_out} left out, "
            f"{len(found.wrong)} wrong. {dict(found.counts)}"
        )
        for line in found.wrong[:10]:
            print("  ", line)


if __name__ == "__main__":
    main()
