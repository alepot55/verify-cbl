"""COBOL against Java: the one door every command, the API, the agent and the translator use."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
from fractions import Fraction

from verify_cbl.exact import cobol as C
from verify_cbl.exact import java as J
from verify_cbl.exact import terms as T
from verify_cbl.exact.cobol import GNUCOBOL, Field
from verify_cbl.exact.java import JavaUnread
from verify_cbl.exact.prove import Answer, How, Limits, Question, Verdict, decide
from verify_cbl.exact.terms import Domain, Term
from verify_cbl.parsers.cobol import SymbolTable
from verify_cbl.reporting import CounterExample, VerificationResult

USUAL_PICTURE = "9(7)V99"
"""What a field is taken for when nobody gave its PIC."""

NOISE = Fraction(1, 1000)
"""A `double` never holds 0.10. It counts as the same amount within this part of the last decimal."""

_PREFIX = re.compile(r"^(?:WS|WK|W|LS|LK)-")


class CheckError(ValueError):
    """The two sides cannot be compared: a name with no owner, or two owners."""


@dataclass(frozen=True)
class Check:
    """What was found about one amount."""

    target: str
    verdict: Verdict
    """On the inputs where the COBOL result fits its field."""
    overflow: Verdict | None = None
    """An input where COBOL drops the first digits and Java does not. `None` when there is none."""
    dialect: str = GNUCOBOL
    assumed: tuple[str, ...] = ()
    """Fields nobody gave a PIC for."""
    notes: tuple[str, ...] = ()
    double: bool = False
    """Whether the Java result is a `double`, which prints as the shortest number that names it."""

    @property
    def same(self) -> bool:
        """The same amount on every input, those that do not fit included."""
        return self.verdict.answer is Answer.EQUAL and self.overflow is None

    @property
    def same_when_it_fits(self) -> bool:
        return self.verdict.answer is Answer.EQUAL

    @property
    def shown(self) -> Verdict:
        """The verdict to show: a difference, when there is one."""
        if self.verdict.answer is Answer.EQUAL and self.overflow is not None:
            return self.overflow
        return self.verdict

    @property
    def only_tried(self) -> bool:
        """No proof, and no difference on the inputs that were tried."""
        return self.verdict.answer is Answer.UNKNOWN and self.verdict.tried > 0

    def _java(self, x: Fraction) -> Decimal:
        return _shortest(x) if self.double else to_decimal(x)

    def result(self, assume_fits: bool = False) -> VerificationResult:
        """The same answer, in the shape of `verify_cbl.reporting`."""
        v = self.verdict if assume_fits else self.shown
        ms = v.seconds * 1000
        stats = {"how": v.how.value, "inputs_tried": v.tried}
        if v.answer is Answer.EQUAL:
            return VerificationResult.equivalent(time_ms=ms, stats=stats)
        if v.answer is Answer.UNKNOWN:
            return VerificationResult.unknown(time_ms=ms, stats=stats)
        assert v.inputs is not None and v.left is not None
        example = CounterExample(
            inputs={n: to_decimal(x) for n, x in v.inputs.items()},
            output_a=to_decimal(v.left),
            output_b=None if v.right is None else self._java(v.right),
        )
        return VerificationResult.divergent(example, time_ms=ms, stats=stats)


def _shortest(x: Fraction) -> Decimal:
    return Decimal(repr(float(x)))


def to_decimal(x: Fraction) -> Decimal:
    """Exact when its decimals end within reason, else 30 digits."""
    text = T.decimal_text(x)
    if "..." not in text and len(text) < 40:
        return Decimal(text)
    return Decimal(x.numerator) / Decimal(x.denominator)


def ranges_from(text: str) -> dict[str, tuple[Decimal, Decimal]]:
    """`"amount:0.01:1000"` as the lowest and highest value of each name."""
    out = {}
    for item in re.split(r"[,\s]+", text.strip()):
        if not item:
            continue
        name, *ends = item.split(":")
        if not ends:
            continue  # only a name: its whole PIC
        try:
            low, high = (Decimal(e) for e in ends)
        except (ValueError, ArithmeticError):
            raise CheckError(f"{item!r} is not name:min:max, such as amount:0.01:1000") from None
        out[name] = (low, high)
    return out


# --- fields and names


def fields_from(text: str) -> dict[str, Field]:
    """`"AMOUNT:9(5)V99, RATE:9V9(4)"` as fields."""
    out: dict[str, Field] = {}
    for item in re.split(r"[,\s]+(?=[A-Za-z][\w-]*\s*:)", text.strip()):
        if not item.strip(" ,"):
            continue
        name, colon, picture = item.strip(" ,").partition(":")
        if not colon:
            raise CheckError(f"{item.strip()!r} is not NAME:PIC, such as AMOUNT:9(5)V99")
        picture = re.sub(r"^\s*PIC(?:TURE)?\s+(?:IS\s+)?", "", picture, flags=re.IGNORECASE)
        name = name.strip().upper()
        if name in out:
            raise CheckError(f"{name} is given twice")
        out[name] = Field.from_picture(name, picture.strip().rstrip("."))
    return out


def fields_of(symbols: SymbolTable) -> dict[str, Field]:
    """The fields of a scanned DATA DIVISION."""
    return {
        name: Field(name, info.integer_digits, info.decimal_digits, info.signed)
        for name, info in symbols._variables.items()
    }


def _plain(name: str) -> str:
    return re.sub(r"[^a-z0-9(),]", "", name.lower())


def owners(java_names: Iterable[str], cobol_names: Iterable[str]) -> dict[str, str]:
    """The COBOL field each Java name stands for: `amountDue` is `WS-AMOUNT-DUE`.

    Raises:
        CheckError: If a name could be two fields.
    """
    whole: dict[str, set[str]] = {}
    short: dict[str, set[str]] = {}
    for name in cobol_names:
        whole.setdefault(_plain(name), set()).add(name)
        short.setdefault(_plain(_PREFIX.sub("", name.upper())), set()).add(name)
    out = {}
    for name in java_names:
        found = whole.get(_plain(name)) or short.get(_plain(name)) or set()
        if len(found) > 1:
            raise CheckError(f"{name} could be {' or '.join(sorted(found))}")
        if found:
            out[name] = next(iter(found))
    return out


# --- one line


def check_statement(
    cobol: str,
    java: str,
    fields: Mapping[str, Field] | str = "",
    *,
    ranges: Mapping[str, tuple[Decimal, Decimal]] | None = None,
    dialect: str = GNUCOBOL,
    java_types: Mapping[str, str] | None = None,
    java_rounding: str | None = None,
    java_scale: int | None = None,
    guess: bool = True,
    limits: Limits | None = None,
) -> Check:
    """Whether a line of Java gives the amount of a COBOL statement, on every input.

    Args:
        cobol: One statement: COMPUTE, ADD, SUBTRACT, MULTIPLY, DIVIDE, MOVE, or an IF of these.
        java: One line, such as `double tax = amount * 0.22;`.
        fields: The PIC of the fields. A field without one is read as 9(7)V99, and is in `assumed`.
        ranges: The lowest and highest value of a field, when they are less than its PIC allows.
        dialect: `gnucobol`, `ibm` or `ibm-extend`: how many digits a result in the middle keeps.
        java_types: The type of a Java name. Otherwise a name is a `BigDecimal` when the line uses it
            as one, else a `double`.
        java_rounding: A rounding the program does later, for a line that has none.
        java_scale: Its decimals. The decimals of the COBOL field when it is not given.
        guess: Whether a field without a PIC gets the usual one. If not, it is an error.
        limits: How long to look.

    Raises:
        CobolUnread, JavaUnread, CheckError: If a side is not read. Never an answer in that case.
    """
    given = fields_from(fields) if isinstance(fields, str) else dict(fields)
    statement = C.read_statement(cobol)
    line = J.read_line(java)
    known, assumed = _complete(given, C.names_of(statement))
    if assumed and not guess:
        raise CheckError(f"no PIC is known for {', '.join(assumed)}")
    machine = C.Machine(known, dialect)
    machine.run([statement])

    names = J.names_of(line.value)
    owned = owners(names | ({line.name} if line.name else set()), {*C.names_of(statement), *known})
    if lost := sorted(names - owned.keys()):
        raise CheckError(f"no COBOL field is called {', '.join(lost)}")
    target = _target(machine, owned.get(line.name or ""))
    variables = {n: (T.var(owned[n]), machine.field_of(owned[n]).decimals) for n in names}
    value, java_machine = J.line_value(java, variables, java_types)
    decimals = machine.field_of(target).decimals
    term = value.term
    if java_rounding and java_rounding.lower() != "none" and not java_machine.rounds:
        mode = _MODES.get(java_rounding.lower())
        if mode is None:
            raise CheckError(f"unknown rounding {java_rounding!r}: {', '.join(sorted(_MODES))}")
        term = T.shortest(term) if value.type == "double" else term
        term = T.rounded(term, decimals if java_scale is None else java_scale, mode)
        value = replace(value, type="BigDecimal", term=term)
    return _compare(
        machine, target, value, java_machine.throws, _domains(machine, ranges), limits,
        assumed=assumed,
        again=lambda: _other_ibm(known, dialect, [statement], {}, {}, target),
    )  # fmt: skip


_MODES = {
    "down": T.DOWN, "up": T.UP, "floor": T.FLOOR, "ceil": T.CEILING, "ceiling": T.CEILING,
    "half_up": T.HALF_UP, "half_down": T.HALF_DOWN, "half_even": T.HALF_EVEN,
}  # fmt: skip


def _complete(given: Mapping[str, Field], names: Iterable[str]) -> tuple[dict[str, Field], list[str]]:
    known, assumed = dict(given), []
    for name in sorted(names):
        base = name.split("(")[0]
        if name not in known and base not in known:
            known[base] = Field.from_picture(base, USUAL_PICTURE)
            assumed.append(base)
    return known, assumed


def _target(machine: C.Machine, named: str | None) -> str:
    """The field that is compared with the Java value."""
    written = [n for n, t in machine.state.items() if t is not T.var(n)]
    if named in written:
        assert named is not None
        return named
    if len(written) == 1:
        return written[0]
    if not written:
        raise CheckError("this COBOL changes no field")
    raise CheckError(f"which of {', '.join(sorted(written))} is the Java value? Name it: `x = ...`")


def _domains(
    machine: C.Machine, ranges: Mapping[str, tuple[Decimal, Decimal]] | None
) -> dict[str, Domain]:
    asked = {k.upper(): v for k, v in (ranges or {}).items()}
    owned = owners(asked, machine.fields)
    out: dict[str, Domain] = {}
    for name, (low, high) in asked.items():
        if name not in owned:
            raise CheckError(f"no COBOL field is called {name}")
        f = machine.fields[owned[name]]
        full, tens = f.domain, 10**f.decimals
        first = max(full.low, (Fraction(low) * tens).__ceil__())
        last = min(full.high, (Fraction(high) * tens).__floor__())
        if first > last:
            raise CheckError(f"{f.name} has no value between {low} and {high}")
        out[f.name] = Domain(first, last, f.decimals)
    return _Domains(machine, out)


class _Domains(dict[str, Domain]):
    """The values of each field, found when they are asked for: `RATE(1)` is made on the way."""

    def __init__(self, machine: C.Machine, narrow: Mapping[str, Domain]) -> None:
        super().__init__(narrow)
        self._machine = machine

    def __missing__(self, name: str) -> Domain:
        narrow = self.get(name.split("(")[0])
        self[name] = narrow or self._machine.field_of(name).domain
        return self[name]


def _other_ibm(
    known: dict[str, Field], dialect: str, body: Sequence[C.Statement],
    flags: dict[str, C.Condition], paragraphs: dict[str, tuple[C.Statement, ...]], target: str,
    start: Mapping[str, Term] | None = None,
) -> C.Machine | None:  # fmt: skip
    """The same program without the decimal that IBM may keep for ROUNDED."""
    if dialect == GNUCOBOL:
        return None
    other = C.Machine(known, dialect, flags, paragraphs, rounding_digit=False)
    other.state.update(start or {})
    other.run(body)
    return other


def _compare(  # noqa: PLR0913
    machine: C.Machine, target: str, value: J.Value, throws: Term, domains: dict[str, Domain],
    limits: Limits | None, *, assumed: Sequence[str] = (), notes: Sequence[str] = (),
    again: object = None,
) -> Check:  # fmt: skip
    decimals = machine.field_of(target).decimals
    slack = NOISE / 10**decimals if value.type == "double" else Fraction(0)
    if value.type not in ("BigDecimal", "double", "int", "long", "short", "byte"):
        raise JavaUnread(f"a {value.type} is not an amount")
    names = T.variables(
        machine.load(target), value.term, machine.undefined, machine.overflow, throws
    )
    known = {n: domains[n] for n in names}

    def ask(m: C.Machine, ignored: Term) -> Verdict:
        q = Question(m.load(target), value.term, known, ignored, throws, slack)
        return decide(q, limits)

    notes = list(notes)
    verdict = ask(machine, T.either(machine.undefined, machine.overflow))
    other = again() if callable(again) else None
    if other is not None and other.load(target) is not machine.load(target):
        second = ask(other, T.either(other.undefined, other.overflow))
        if second.answer is not verdict.answer:
            verdict = Verdict(Answer.UNKNOWN, How.TRIED)  # one of the two may well differ
            notes.append(
                "It depends on one more decimal that IBM may keep in the middle for ROUNDED: "
                "the manual does not say when."
            )
    overflow = None
    if verdict.answer is Answer.EQUAL and machine.overflow is not T.FALSE:
        full = ask(machine, machine.undefined)
        if full.answer is not Answer.EQUAL:
            overflow = full
    if machine.undefined is not T.FALSE:
        notes.append("Inputs that divide by zero are left out: COBOL gives no amount there.")
    if slack and verdict.answer is Answer.EQUAL:
        notes.append(
            "The Java result is a double: the same amount within a thousandth of its last decimal."
        )
    return Check(target, verdict, overflow, machine.dialect, tuple(assumed), tuple(notes), value.type == "double")


# --- COBOL against itself


def check_cobol(
    left: str, right: str, fields: Mapping[str, Field] | str = "", *,
    dialects: tuple[str, str] = (GNUCOBOL, GNUCOBOL), limits: Limits | None = None,
) -> Check:  # fmt: skip
    """Whether two COBOL statements, or one under two sets of rules, give the same amount."""
    given = fields_from(fields) if isinstance(fields, str) else dict(fields)
    one, two = C.read_statement(left), C.read_statement(right)
    known, assumed = _complete(given, C.names_of(one) | C.names_of(two))
    first, second = C.Machine(known, dialects[0]), C.Machine(known, dialects[1])
    first.run([one])
    second.run([two])
    target = _target(first, None)
    value = J.Value("BigDecimal", second.load(target))
    ignored = T.either(second.undefined, second.overflow)
    first._unclear = T.either(first._unclear, ignored)
    return _compare(
        first, target, value, T.FALSE, _domains(first, None), limits, assumed=assumed
    )
