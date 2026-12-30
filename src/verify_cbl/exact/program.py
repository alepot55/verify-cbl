"""A paragraph of a COBOL program against a method of a Java class."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from fractions import Fraction

from verify_cbl.exact import cobol as C
from verify_cbl.exact import java as J
from verify_cbl.exact import terms as T
from verify_cbl.exact.check import (
    Check,
    CheckError,
    _compare,
    _domains,
    _other_ibm,
    owners,
)
from verify_cbl.exact.cobol import GNUCOBOL, CobolUnread, Condition, Field, Statement
from verify_cbl.exact.java import JavaUnread
from verify_cbl.exact.prove import Limits
from verify_cbl.exact.terms import Term


@dataclass
class Program:
    """What a source declares, and its paragraphs."""

    fields: dict[str, Field] = field(default_factory=dict)
    values: dict[str, Fraction] = field(default_factory=dict)
    """The VALUE of a field."""
    flags: dict[str, Condition] = field(default_factory=dict)
    """Level 88 names."""
    paragraphs: dict[str, tuple[Statement, ...]] = field(default_factory=dict)
    unread: dict[str, str] = field(default_factory=dict)
    """Paragraphs that hold something this package does not read, and what."""
    changed: set[str] = field(default_factory=set)
    """Fields that some statement may write."""

    @property
    def constants(self) -> dict[str, Fraction]:
        """Fields with a VALUE that nothing in the source changes."""
        return {n: v for n, v in self.values.items() if n not in self.changed}


_ITEM = re.compile(r"^(?P<level>\d{1,2})\s+(?P<name>[A-Za-z0-9][\w-]*)\b(?P<rest>.*)$", re.DOTALL)
_HEADER = re.compile(
    r"^[ \t]*(?P<name>[A-Za-z0-9][\w-]*)(?:[ \t]+SECTION)?[ \t]*\.[ \t]*$", re.MULTILINE | re.IGNORECASE
)
_NUMBER = r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)"


def read_program(source: str) -> Program:
    """The fields and the paragraphs of a source. A copybook is not opened."""
    text = re.sub(r"\*>[^\n]*", "", C.clean_source(source))
    parts = re.split(r"\bPROCEDURE\s+DIVISION\b[^.]*\.", text, maxsplit=1, flags=re.IGNORECASE)
    out = Program()
    data = re.split(r"\bDATA\s+DIVISION\s*\.", parts[0], maxsplit=1, flags=re.IGNORECASE)[-1]
    below = _read_data(data, out)
    if len(parts) > 1:
        _read_paragraphs(parts[1], out)
    # A MOVE to a group changes every field in it.
    for name in list(out.changed):
        out.changed |= below.get(name, set())
    return out


def _read_data(text: str, out: Program) -> dict[str, set[str]]:
    below: dict[str, set[str]] = {}
    parents: list[tuple[int, str]] = []
    twice: set[str] = set()
    seen: set[str] = set()
    last: str | None = None
    for item in re.split(r"\.(?=\s|$)", text):
        match = _ITEM.match(item.strip())
        if match is None:
            continue
        level, name, rest = int(match["level"]), match["name"].upper(), match["rest"]
        if level == 88:
            if last is not None:
                _read_flag(name, last, rest, out)
            continue
        parents = [(n, p) for n, p in parents if n < level]
        for _, parent in parents:
            below.setdefault(parent, set()).add(name)
        parents.append((level, name))
        if name in seen:
            twice.add(name)
        seen.add(name)
        last = None
        picture = re.search(r"\bPIC(?:TURE)?\s+(?:IS\s+)?(\S+)", rest, re.IGNORECASE)
        if picture is None or re.search(r"\bREDEFINES\b", rest, re.IGNORECASE):
            continue
        try:
            out.fields[name] = Field.from_picture(name, picture[1])
        except CobolUnread:
            continue  # letters, or a number for print: not an amount to compute with
        last = name
        value = re.search(rf"\bVALUES?\s+(?:IS\s+)?({_NUMBER}|ZEROE?S?)(?!\S)", rest, re.IGNORECASE)
        if value is not None:
            number = value[1].upper()
            out.values[name] = Fraction(0) if number.startswith("ZERO") else Fraction(number)
    for name in twice:  # only `A OF B` could tell them apart
        out.fields.pop(name, None)
        out.values.pop(name, None)
    return below


def _read_flag(name: str, of: str, rest: str, out: Program) -> None:
    values = re.search(r"\bVALUES?\s+(?:IS\s+|ARE\s+)?(.+)$", rest, re.IGNORECASE | re.DOTALL)
    pieces = re.findall(
        rf"({_NUMBER})(?:\s+(?:THRU|THROUGH)\s+({_NUMBER}))?", values[1] if values else "", re.IGNORECASE
    )
    if not pieces or re.search(r"['\"]", rest):
        return
    tests: list[Condition] = []
    for low, high in pieces:
        subject = C.Name(of)
        if high:
            tests.append(
                C.Both(
                    C.Relation("<=", _number(low), subject), C.Relation("<=", subject, _number(high))
                )
            )
        else:
            tests.append(C.Relation("=", subject, _number(low)))
    out.flags[name] = C._any(tests)


def _number(text: str) -> C.Expr:
    size = C.Number(text.lstrip("+-"))
    return C.Minus(size) if text.startswith("-") else size


def _read_paragraphs(text: str, out: Program) -> None:
    headers = [
        m
        for m in _HEADER.finditer(text)
        if m["name"].upper() not in C._VERBS and not m["name"].upper().startswith("END-")
    ]
    pieces = [("", text[: headers[0].start()] if headers else text)]
    for n, m in enumerate(headers):
        end = headers[n + 1].start() if n + 1 < len(headers) else len(text)
        pieces.append((m["name"].upper(), text[m.end() : end]))
    for name, body in pieces:
        if not body.strip():
            continue
        try:
            out.paragraphs[name] = found = _sentences(body)
            out.changed |= _written(found)
        except CobolUnread as e:
            out.unread[name] = str(e)
            out.changed |= {w.upper() for w in re.findall(r"[A-Za-z0-9][\w-]*", body)}


def _sentences(text: str) -> tuple[Statement, ...]:
    # What ends a paragraph and nothing else: the amounts are ready by then.
    text = re.sub(r"\b(?:STOP\s+RUN|GOBACK|EXIT\s+PROGRAM)\s*\.?\s*$", "", text, flags=re.IGNORECASE)
    reader = C.Reader(text)
    out: list[Statement] = []
    while reader.now.kind != "end":
        out += reader.block()
        if reader.now.kind != "end":
            reader.need(".")
    return tuple(out)


def _written(node: object) -> set[str]:
    """The fields a statement writes, without their subscript."""
    names: Iterable[str] = ()
    if isinstance(node, (tuple, list)):
        return set().union(*(_written(n) for n in node)) if node else set()
    if isinstance(node, C.Assign):
        names = [n for n, _ in node.targets]
    elif isinstance(node, C.Remainder):
        names = [node.quotient[0], node.target]
    elif isinstance(node, C.Move):
        names = node.targets
    elif isinstance(node, C.Repeat):
        names = [node.counter] if node.counter else []
    elif not isinstance(node, C.If):
        return set()
    out = {n.split("(")[0] for n in names}
    for part in vars(node).values():
        if isinstance(part, tuple):
            out |= _written(part)
    return out


# --- against Java


_STATIC = re.compile(
    r"\b(?P<final>final\s+)?(?P<type>BigDecimal|double|int|long)\s+(?P<name>[A-Za-z_]\w*)\s*"
    r"(?:=(?P<value>[^;]+))?;"
)


def check_paragraph(
    cobol: str, java: str, method: str, *, paragraph: str | None = None, field_name: str | None = None,
    ranges: Mapping[str, tuple[Decimal, Decimal]] | None = None, dialect: str = GNUCOBOL,
    limits: Limits | None = None,
) -> Check:  # fmt: skip
    """Whether a Java method gives the amount a COBOL paragraph leaves in a field, on every input.

    Args:
        cobol: The whole source, with its DATA DIVISION.
        java: The whole class.
        method: The name of the method. Its parameters are matched to the fields by name.
        paragraph: The paragraph. The first one when it is not given.
        field_name: The field to compare. It can be left out when the name of the method, or of the
            variable it returns, says it, or when the paragraph changes one field.
        ranges: As in `check_statement`.
        dialect: As in `check_statement`.
        limits: How long to look.
    """
    program = read_program(cobol)
    chosen = _paragraph(program, paragraph)
    body = program.paragraphs[chosen]
    paragraphs = {n: b for n, b in program.paragraphs.items() if n}
    start: dict[str, Term] = {n: T.const(v) for n, v in program.constants.items()}
    machine = C.Machine(program.fields, dialect, program.flags, paragraphs)
    machine.state.update(start)
    try:
        machine.run(body)
    except CobolUnread as e:
        missing = [n for n in program.unread if f"paragraph {n} not found" in str(e)]
        raise CobolUnread(program.unread[missing[0]]) if missing else e from None

    source = J.read_method(java, method)
    java_machine, owned = _run_java(java, source, program, start)
    written = sorted(n for n, t in machine.state.items() if t is not start.get(n, T.var(n)))
    target = _pick(field_name, source, owned, written, program)
    if source.type == "void":
        mine = [j for j, c in owned.items() if c == target]
        if not mine:
            raise CheckError(f"{method} returns nothing and has no field for {target}")
        value = java_machine.state[mine[0]]
    else:
        value = java_machine.result()
        if value.type != source.type:
            value = java_machine.assign(value, source.type)
    notes = []
    if used := sorted(n for n in start if n in C.names_of(_reached(body, paragraphs))):
        listed = ", ".join(f"{n} = {T.decimal_text(program.values[n])}" for n in used)
        notes.append(f"Taken as constants, since nothing in the source changes them: {listed}.")
    if machine.skipped:
        notes.append(f"Not looked at: {', '.join(machine.skipped)}.")
    return _compare(
        machine, target, value, java_machine.throws, _domains(machine, ranges), limits, notes=notes,
        again=lambda: _other_ibm(
            program.fields, dialect, body, program.flags, paragraphs, target, start
        ),
    )  # fmt: skip


def _reached(
    body: tuple[Statement, ...], paragraphs: Mapping[str, tuple[Statement, ...]]
) -> tuple[Statement, ...]:
    """A body and every paragraph it performs."""
    out, waiting, seen = list(body), [body], set()

    def performed(node: object) -> Iterable[str]:
        if isinstance(node, (tuple, list)):
            for n in node:
                yield from performed(n)
        elif isinstance(node, C.Perform):
            yield node.paragraph
        elif isinstance(node, (C.If, C.Repeat, C.Assign)):
            for part in vars(node).values():
                if isinstance(part, tuple):
                    yield from performed(part)

    while waiting:
        for name in performed(waiting.pop()):
            if name not in seen and name in paragraphs:
                seen.add(name)
                waiting.append(paragraphs[name])
                out += paragraphs[name]
    return tuple(out)


def _paragraph(program: Program, name: str | None) -> str:
    if name is None:
        if program.paragraphs:
            return next(iter(program.paragraphs))
        why = next(iter(program.unread.values()), "this source has no paragraph")
        raise CobolUnread(why)
    name = name.upper()
    if name in program.unread:
        raise CobolUnread(program.unread[name])
    if name not in program.paragraphs:
        there = ", ".join(n for n in (*program.paragraphs, *program.unread) if n) or "none"
        raise CheckError(f"no paragraph is called {name}: found {there}")
    return name


def _run_java(
    text: str, method: J.MethodSource, program: Program, start: Mapping[str, Term]
) -> tuple[J.Machine, dict[str, str]]:
    machine = J.Machine()
    outside = _outside(text)
    parameters = {name: kind for kind, name in method.parameters}
    owned = owners({*outside, *parameters}, program.fields)
    for name, (kind, value) in outside.items():
        if name in parameters:
            continue
        if value is not None:
            try:
                machine.state[name] = machine.assign(machine.value(value), kind)
                owned.pop(name, None)
            except JavaUnread:
                continue  # an error only if the method uses it, and then it is not known
        elif name in owned:
            machine.state[name] = _input(owned[name], kind, name, program, start)
    for name, kind in parameters.items():
        if name not in owned:
            raise CheckError(f"no COBOL field is called {name}")
        machine.state[name] = _input(owned[name], kind, name, program, start)
    machine.run(method.body)
    return machine, owned


def _input(cobol: str, kind: str, name: str, program: Program, start: Mapping[str, Term]) -> J.Value:
    return J.typed(start.get(cobol, T.var(cobol)), program.fields[cobol].decimals, kind, name)


def _outside(text: str) -> dict[str, tuple[str, J.Node | None]]:
    """The fields of the class: their type, and their value when they are `final`."""
    text = re.sub(r"//[^\n]*|/\*.*?\*/", " ", text, flags=re.DOTALL)
    depth, kept = 0, []
    for piece in re.split(r"([{}])", text):
        depth += (piece == "{") - (piece == "}")
        if depth == 1 and piece not in "{}":
            kept.append(piece)
    out: dict[str, tuple[str, J.Node | None]] = {}
    for m in _STATIC.finditer(" ".join(kept)):
        value = None
        if m["final"] and m["value"]:
            try:
                value = J.read_line(m["value"]).value
            except JavaUnread:
                continue
        out[m["name"]] = (m["type"], value)
    return out


def _pick(
    asked: str | None, method: J.MethodSource, owned: Mapping[str, str], written: list[str],
    program: Program,
) -> str:  # fmt: skip
    if asked:
        found = asked.upper()
        if found not in written:
            raise CheckError(f"the paragraph does not change {found}: it changes {', '.join(written)}")
        return found
    names = [re.sub(r"^(?:calculate|compute|calc|get)(?=[A-Z])", "", method.name)]
    last = method.body[-1] if method.body else None
    if isinstance(last, J.Return) and isinstance(last.value, J.Id):
        names.insert(0, last.value.name)
    for name in names:
        found_owner = owners([name], written).get(name)
        if found_owner:
            return found_owner
    if len(written) == 1:
        return written[0]
    raise CheckError(f"which field is the result of {method.name}? One of {', '.join(written)}")
