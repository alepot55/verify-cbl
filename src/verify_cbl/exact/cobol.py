"""Reads COBOL arithmetic and says what it computes, as a `Term`.

Two sets of rules for the results in the middle of a formula:

- `gnucobol`: sums, products and whole powers are exact, a quotient keeps 38 decimals or more.
  Read in the source of GnuCOBOL 3.2 (`libcob/numeric.c`), and run against 3.1.2 and 3.2.
- `ibm` and `ibm-extend`: the table of *Fixed-point data and intermediate results*, in the
  Enterprise COBOL for z/OS 6.4 Programming Guide, with 30 digits (`ARITH(COMPAT)`, the
  default there) or 31 (`ARITH(EXTEND)`). Written from the manual: nobody ran it on a mainframe.

What is not read is refused with `CobolUnread`, never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from fractions import Fraction

from verify_cbl.exact import terms as T
from verify_cbl.exact.terms import Domain, Term

GNUCOBOL = "gnucobol"
IBM = "ibm"
IBM_EXTEND = "ibm-extend"
DIALECTS = (GNUCOBOL, IBM, IBM_EXTEND)

_MAX_DIGITS = 38  # COB_MAX_DIGITS


class CobolUnread(Exception):
    """A piece of COBOL whose result this module does not know."""


# --- fields


@dataclass(frozen=True)
class Field:
    """A numeric item of the DATA DIVISION."""

    name: str
    whole: int
    decimals: int
    signed: bool = False

    @staticmethod
    def from_picture(name: str, picture: str) -> Field:
        text = re.sub(r"\s+", "", picture.upper())
        spread = re.sub(r"(.)\((\d+)\)", lambda m: m.group(1) * int(m.group(2)), text)
        match = re.fullmatch(r"(S?)(9*)(?:V(9*))?", spread)
        if match is None or not (match.group(2) or match.group(3)):
            raise CobolUnread(f"PIC {picture} of {name}: only S, 9 and V are read")
        whole, decimals = len(match.group(2)), len(match.group(3) or "")
        if whole + decimals > _MAX_DIGITS:
            raise CobolUnread(f"PIC {picture} of {name} has more than {_MAX_DIGITS} digits")
        return Field(name.upper(), whole, decimals, match.group(1) == "S")

    @property
    def domain(self) -> Domain:
        top = 10 ** (self.whole + self.decimals) - 1
        return Domain(-top if self.signed else 0, top, self.decimals)

    @property
    def limit(self) -> int:
        """The first whole number that no longer fits."""
        return 10**self.whole


# --- the tree of the source


@dataclass(frozen=True)
class Number:
    text: str


@dataclass(frozen=True)
class Name:
    text: str  # with its subscript, if any: "RATE(I)"


@dataclass(frozen=True)
class Operation:
    op: str  # + - * / **
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Minus:
    of: Expr


@dataclass(frozen=True)
class Call:
    function: str
    arguments: tuple[Expr, ...]


Expr = Number | Name | Operation | Minus | Call


@dataclass(frozen=True)
class Relation:
    op: str  # < = <=
    left: Expr
    right: Expr


@dataclass(frozen=True)
class Not:
    of: Condition


@dataclass(frozen=True)
class Both:
    left: Condition
    right: Condition


@dataclass(frozen=True)
class Flag:
    """A level 88 name."""

    name: str


Condition = Relation | Not | Both | Flag


@dataclass(frozen=True)
class Assign:
    """`COMPUTE`, and the other verbs written as one. `targets` go with their rounding mode."""

    targets: tuple[tuple[str, str], ...]
    value: Expr
    on_error: tuple[Statement, ...] | None = None
    not_on_error: tuple[Statement, ...] = ()
    with_phrase: bool = False
    line: int = 0


@dataclass(frozen=True)
class Remainder:
    """`DIVIDE a BY b GIVING q REMAINDER r`."""

    dividend: Expr
    divisor: Expr
    quotient: tuple[str, str]
    target: str
    line: int = 0


@dataclass(frozen=True)
class Move:
    value: Expr
    targets: tuple[str, ...]
    line: int = 0


@dataclass(frozen=True)
class If:
    condition: Condition
    then: tuple[Statement, ...]
    otherwise: tuple[Statement, ...]
    line: int = 0


@dataclass(frozen=True)
class Repeat:
    """`PERFORM n TIMES`, or `VARYING` between numbers known before it starts."""

    body: tuple[Statement, ...]
    times: int | None = None
    counter: str | None = None
    start: Expr | None = None
    step: Expr | None = None
    until: Condition | None = None
    line: int = 0


@dataclass(frozen=True)
class Perform:
    paragraph: str
    line: int = 0


@dataclass(frozen=True)
class Skip:
    """A statement that changes no number, such as `DISPLAY`."""

    verb: str
    line: int = 0


Statement = Assign | Remainder | Move | If | Repeat | Perform | Skip


# --- reading


@dataclass(frozen=True)
class _Token:
    kind: str  # word number text symbol end
    text: str
    line: int


_TOKEN = re.compile(
    r"""(?P<space>\s+)
      | (?P<comment>\*>[^\n]*)
      | (?P<number>(?:\d+\.\d+|\.\d+|\d+)(?![A-Za-z0-9-]*[A-Za-z]))
      | (?P<word>[A-Za-z0-9][A-Za-z0-9_-]*)
      | (?P<text>"[^"\n]*"|'[^'\n]*')
      | (?P<symbol>\*\*|<=|>=|<>|[-+*/()=<>.,;:])""",
    re.VERBOSE,
)


def _tokens(source: str) -> list[_Token]:
    out, at, line = [], 0, 1
    while at < len(source):
        match = _TOKEN.match(source, at)
        if match is None:
            raise CobolUnread(f"line {line}: cannot read {source[at : at + 12]!r}")
        kind, text = str(match.lastgroup), match.group()
        if kind == "word":
            out.append(_Token(kind, text.upper().rstrip("-"), line))
        elif kind not in ("space", "comment") and text not in (",", ";"):
            out.append(_Token(kind, text, line))
        line += text.count("\n")
        at = match.end()
    out.append(_Token("end", "", line))
    return out


def clean_source(source: str) -> str:
    """Drop the columns that are not code from a fixed-format source. Lines keep their number."""
    lines = source.expandtabs(8).splitlines()
    fixed = [ln for ln in lines if len(ln) > 7 and ln[6] in "*/-" or re.match(r"^\d{6}[ *]", ln)]
    area_b = [ln for ln in lines if re.match(r"^ {7}\S", ln)]
    if not fixed and not area_b:
        return "\n".join("" if ln.lstrip().startswith("*") else ln for ln in lines)
    out = []
    for ln in lines:
        mark = ln[6:7]
        out.append("" if mark in ("*", "/") else " " * 7 + ln[7:72] if mark != "-" else ln[7:72])
    return "\n".join(out)


_MODES = {
    "NEAREST-AWAY-FROM-ZERO": T.HALF_UP,
    "NEAREST-EVEN": T.HALF_EVEN,
    "NEAREST-TOWARD-ZERO": T.HALF_DOWN,
    "AWAY-FROM-ZERO": T.UP,
    "TOWARD-GREATER": T.CEILING,
    "TOWARD-LESSER": T.FLOOR,
    "TRUNCATION": T.DOWN,
}
_VERBS = (
    "COMPUTE ADD SUBTRACT MULTIPLY DIVIDE MOVE IF EVALUATE PERFORM CONTINUE DISPLAY EXIT GOBACK "
    "STOP NEXT INITIALIZE SET CALL READ WRITE REWRITE OPEN CLOSE GO STRING UNSTRING INSPECT "
    "ACCEPT EXEC SEARCH START DELETE SORT RETURN RELEASE MERGE ALTER CANCEL"
).split()
_ZERO = ("ZERO", "ZEROS", "ZEROES")
_ENDS = ("ELSE", "WHEN", "ON", "NOT", "SIZE")


class Reader:
    """Statements of a PROCEDURE DIVISION, one at a time."""

    def __init__(self, source: str) -> None:
        self._all = _tokens(source)
        self._at = 0

    # tokens

    @property
    def now(self) -> _Token:
        return self._all[self._at]

    def ahead(self, n: int = 1) -> _Token:
        return self._all[min(self._at + n, len(self._all) - 1)]

    def step(self) -> _Token:
        token = self.now
        if token.kind != "end":
            self._at += 1
        return token

    def at(self, *words: str) -> bool:
        return self.now.text in words and self.now.kind in ("word", "symbol")

    def take(self, *words: str) -> str | None:
        return self.step().text if self.at(*words) else None

    def need(self, *words: str) -> str:
        found = self.take(*words)
        if found is None:
            raise self.unread(f"expected {' or '.join(words)}")
        return found

    def unread(self, why: str) -> CobolUnread:
        return CobolUnread(f"line {self.now.line}: {why}, found {self.now.text or 'the end'!r}")

    # statements

    def single(self) -> Statement:
        """One statement, then nothing but its period."""
        statement = self.statement()
        self.take(".")
        if self.now.kind != "end":
            raise self.unread("expected the end of the statement")
        return statement

    def block(self) -> tuple[Statement, ...]:
        """Statements up to an `ELSE`, an `END-...`, a `WHEN` or a period."""
        out: list[Statement] = []
        while self.now.kind == "word" and self.now.text in _VERBS:
            out.append(self.statement())
        return tuple(out)

    def statement(self) -> Statement:
        line, verb = self.now.line, self.now.text
        if self.now.kind != "word" or verb not in _VERBS:
            raise self.unread("expected a statement")
        method: Callable[[int], Statement] | None = getattr(self, f"_{verb.lower()}", None)
        if method is None:
            raise CobolUnread(f"line {line}: {verb} is not read")
        self.step()
        return method(line)

    def _compute(self, line: int) -> Statement:
        targets = self._targets()
        self.need("=", "EQUAL")
        return self._finish("COMPUTE", targets, self.expression(), line)

    def _add(self, line: int) -> Statement:
        terms = self._operands("TO", "GIVING")
        if self.take("TO"):
            if self._giving_follows():
                terms.append(self.primary())
            else:
                return self._update("ADD", "+", terms, line)
        self.need("GIVING")
        return self._finish("ADD", self._targets(), _chain("+", terms), line)

    def _subtract(self, line: int) -> Statement:
        terms = self._operands("FROM")
        self.need("FROM")
        if not self._giving_follows():
            return self._update("SUBTRACT", "-", terms, line)
        start = self.primary()
        self.need("GIVING")
        value = Operation("-", start, _chain("+", terms))
        return self._finish("SUBTRACT", self._targets(), value, line)

    def _multiply(self, line: int) -> Statement:
        first = self.primary()
        self.need("BY")
        if not self._giving_follows():
            return self._update("MULTIPLY", "*", [first], line)
        second = self.primary()
        self.need("GIVING")
        return self._finish("MULTIPLY", self._targets(), Operation("*", first, second), line)

    def _divide(self, line: int) -> Statement:
        first = self.primary()
        if self.need("INTO", "BY") == "BY":
            dividend, divisor = first, self.primary()
        elif self._giving_follows():
            dividend, divisor = self.primary(), first
        else:
            return self._update("DIVIDE", "/", [first], line)
        self.need("GIVING")
        targets = self._targets()
        if self.take("REMAINDER"):
            if len(targets) != 1:
                raise self.unread("REMAINDER goes with one quotient")
            rest = self.name()
            statement = Remainder(dividend, divisor, targets[0], rest, line)
            if self.at("ON", "SIZE", "NOT"):
                raise self.unread("REMAINDER with SIZE ERROR is not read")
            self.take("END-DIVIDE")
            return statement
        return self._finish("DIVIDE", targets, Operation("/", dividend, divisor), line)

    def _update(self, verb: str, op: str, terms: list[Expr], line: int) -> Statement:
        """`ADD a b TO c d`: every target is also an operand."""
        targets = self._targets()
        if len(targets) > 1:
            raise CobolUnread(f"line {line}: {verb} with more than one target is not read")
        target = targets[0]
        value = Operation(op, Name(target[0]), _chain("+", terms))
        return self._finish(verb, targets, value, line)

    def _finish(
        self, verb: str, targets: tuple[tuple[str, str], ...], value: Expr, line: int
    ) -> Statement:
        on_error: tuple[Statement, ...] | None = None
        not_on_error: tuple[Statement, ...] = ()
        phrase = False
        if self.at("ON", "SIZE"):
            self.take("ON")
            self.need("SIZE")
            self.need("ERROR")
            on_error, phrase = self.block(), True
        if self.at("NOT"):
            self.step()
            self.take("ON")
            self.need("SIZE")
            self.need("ERROR")
            not_on_error, phrase = self.block(), True
        self.take(f"END-{verb}")
        return Assign(targets, value, on_error, not_on_error, phrase, line)

    def _move(self, line: int) -> Statement:
        if self.take("CORRESPONDING", "CORR"):
            raise self.unread("MOVE CORRESPONDING is not read")
        value = self.primary()
        self.need("TO")
        targets = [self.name()]
        while self.now.kind == "word" and self.now.text not in _VERBS and not self._closing():
            targets.append(self.name())
        return Move(value, tuple(targets), line)

    def _if(self, line: int) -> Statement:
        condition = self.condition()
        self.take("THEN")
        then = self.block()
        otherwise = self.block() if self.take("ELSE") else ()
        if not self.take("END-IF") and not self.at("."):
            raise self.unread("expected END-IF")
        return If(condition, then, otherwise, line)

    def _evaluate(self, line: int) -> Statement:
        truth = self.take("TRUE") is not None
        subject = None if truth else self.expression()
        if self.at("ALSO"):
            raise self.unread("EVALUATE ... ALSO is not read")
        arms: list[tuple[Condition | None, tuple[Statement, ...]]] = []
        while self.take("WHEN"):
            tests: list[Condition] = []
            last = False
            while True:
                if self.take("OTHER"):
                    last = True
                elif subject is None:
                    tests.append(self.condition())
                else:
                    opposite = self.take("NOT") is not None
                    low = self.expression()
                    test: Condition = Relation("=", subject, low)
                    if self.take("THRU", "THROUGH"):
                        high = self.expression()
                        test = Both(Relation("<=", low, subject), Relation("<=", subject, high))
                    tests.append(Not(test) if opposite else test)
                if not self.take("WHEN"):
                    break
            arms.append((None if last else _any(tests), self.block()))
        self.take("END-EVALUATE")
        out: tuple[Statement, ...] = ()
        for arm, body in reversed(arms):
            out = body if arm is None else (If(arm, body, out, line),)
        if len(out) == 1:
            return out[0]
        return If(Relation("=", Number("0"), Number("0")), out, (), line)

    def _perform(self, line: int) -> Statement:
        if self.now.kind == "word" and self.ahead().text == "TIMES" or self.now.kind == "number":
            count = self.step()
            self.need("TIMES")
            if count.kind != "number":
                raise CobolUnread(f"line {line}: PERFORM {count.text} TIMES needs a number")
            body = self.block()
            self.need("END-PERFORM")
            return Repeat(body, times=int(count.text), line=line)
        if self.take("VARYING"):
            counter = self.name()
            self.need("FROM")
            start = self.primary()
            self.need("BY")
            step = self.primary()
            self.need("UNTIL")
            until = self.condition()
            body = self.block()
            self.need("END-PERFORM")
            return Repeat(body, None, counter, start, step, until, line)
        if self.at("UNTIL", "WITH", "TEST"):
            if not self.take("UNTIL"):
                raise self.unread("PERFORM WITH TEST is not read")
            until = self.condition()
            body = self.block()
            self.need("END-PERFORM")
            return Repeat(body, until=until, line=line)
        name = self.step().text
        if self.at("THRU", "THROUGH", "UNTIL", "VARYING", "TIMES", "WITH"):
            raise self.unread(f"PERFORM {name} is read only on its own")
        return Perform(name, line)

    def _continue(self, line: int) -> Statement:
        return Skip("CONTINUE", line)

    def _display(self, line: int) -> Statement:
        while self.now.kind != "end" and not self.at(".") and not self._closing():
            if self.now.kind == "word" and self.now.text in _VERBS:
                break
            self.step()
        self.take("END-DISPLAY")
        return Skip("DISPLAY", line)

    def _exit(self, line: int) -> Statement:
        if not self.at(".") and self.now.kind != "end":
            raise self.unread("EXIT is read only on its own")
        return Skip("EXIT", line)

    # pieces

    def _closing(self) -> bool:
        word = self.now.text
        return self.now.kind == "word" and (word.startswith("END-") or word in _ENDS)

    def _giving_follows(self) -> bool:
        depth, n = 0, 0
        while True:
            token = self.ahead(n)
            depth += (token.text == "(") - (token.text == ")")
            if token.text == "GIVING":
                return True
            if token.kind == "end" or depth == 0 and n and (
                token.text == "." or token.text in _VERBS or token.text.startswith("END-")
                or token.text in _ENDS or token.text == "ROUNDED"
            ):
                return False
            n += 1

    def _operands(self, *stops: str) -> list[Expr]:
        out = [self.primary()]
        while not self.at(*stops):
            out.append(self.primary())
        return out

    def _targets(self) -> tuple[tuple[str, str], ...]:
        out = []
        while True:
            name, mode = self.name(), T.DOWN
            if self.take("ROUNDED"):
                mode = T.HALF_UP
                if self.take("MODE"):
                    self.take("IS")
                    word = self.step().text
                    if word not in _MODES:
                        raise self.unread(f"ROUNDED MODE {word} is not read")
                    mode = _MODES[word]
            out.append((name, mode))
            more = self.now.kind == "word" and self.now.text not in _VERBS
            if not more or self._closing() or self.at("EQUAL", "GIVING", "REMAINDER"):
                return tuple(out)

    def name(self) -> str:
        token = self.now
        if token.kind != "word":
            raise self.unread("expected a name")
        self.step()
        if self.at("OF", "IN"):
            self.step()
            return f"{token.text} OF {self.name()}"
        if not self.at("("):
            return token.text
        inside, depth = "", 0
        while True:
            part = self.step()
            if part.kind == "end":
                raise self.unread("expected )")
            depth += (part.text == "(") - (part.text == ")")
            inside += (" " if part.kind != "symbol" and inside[-1:].isalnum() else "") + part.text
            if part.text == ":":
                raise self.unread("a part of a field is not read")
            if depth == 0:
                return token.text + inside

    def expression(self) -> Expr:
        left = self._product()
        while op := self.take("+", "-"):
            left = Operation(op, left, self._product())
        return left

    def _product(self) -> Expr:
        left = self._power()
        while op := self.take("*", "/"):
            left = Operation(op, left, self._power())
        return left

    def _power(self) -> Expr:
        # A minus sign binds tighter than ** : -A ** 2 is (-A) ** 2. Powers go left to right.
        left = self._signed()
        while self.take("**"):
            left = Operation("**", left, self._signed())
        return left

    def _signed(self) -> Expr:
        if self.take("-"):
            return Minus(self._signed())
        if self.take("+"):
            return self._signed()
        return self.primary()

    def primary(self) -> Expr:
        token = self.now
        if token.kind == "number":
            return Number(self.step().text)
        if self.at("+", "-") and self.ahead().kind == "number":
            sign = self.step().text
            number = Number(self.step().text)
            return Minus(number) if sign == "-" else number
        if self.take("("):
            inner = self.expression()
            self.need(")")
            return inner
        if self.take("FUNCTION"):
            return self._function()
        if self.take(*_ZERO):
            return Number("0")
        if token.kind == "word" and token.text not in _VERBS and not self._closing():
            return Name(self.name())
        raise self.unread("expected a number or a name")

    def _function(self) -> Expr:
        name = self.step().text
        arguments = []
        if self.take("("):
            while not self.take(")"):
                arguments.append(self.expression())
        return Call(name, tuple(arguments))

    # conditions

    def condition(self) -> Condition:
        left = self._conjunction()
        while self.take("OR"):
            left = Not(Both(Not(left), Not(self._conjunction())))
        return left

    def _conjunction(self) -> Condition:
        left = self._test()
        while self.take("AND"):
            left = Both(left, self._test())
        return left

    def _test(self) -> Condition:
        if self.take("NOT"):
            return Not(self._test())
        if self.at("("):
            # Either a condition in brackets or a formula: try the first.
            start = self._at
            try:
                self.step()
                inner = self.condition()
                self.need(")")
                if not self.at(*"+-*/<>=", "**", "<=", ">=", "<>", "IS", "GREATER", "LESS", "EQUAL"):
                    return inner
            except CobolUnread:
                pass
            self._at = start
        left = self.expression()
        self.take("IS")
        opposite = self.take("NOT") is not None
        test = self._relation(left)
        if test is None:
            if isinstance(left, Name) and not opposite:
                return Flag(left.text)
            raise self.unread("expected a comparison")
        return Not(test) if opposite else test

    def _relation(self, left: Expr) -> Condition | None:
        zero = Number("0")
        if self.take(*_ZERO):
            return Relation("=", left, zero)
        if self.take("POSITIVE"):
            return Relation("<", zero, left)
        if self.take("NEGATIVE"):
            return Relation("<", left, zero)
        op = self.take("=", "<", ">", "<=", ">=", "<>", "EQUAL", "GREATER", "LESS", "EQUALS")
        if op is None:
            return None
        self.take("THAN", "TO")
        if op in ("GREATER", "LESS") and self.at("OR") and self.ahead().text == "EQUAL":
            self.step()
            self.step()
            self.take("TO")
            op += "="
        right = self.expression()
        op = {"GREATER": ">", "LESS": "<", "GREATER=": ">=", "LESS=": "<="}.get(op, op)
        if self.at("OR", "AND") and not self._full_test_follows():
            raise self.unread("a shortened comparison, such as A = 1 OR 2, is not read")
        if op in ("=", "EQUAL", "EQUALS"):
            return Relation("=", left, right)
        if op == "<>":
            return Not(Relation("=", left, right))
        if op in ("<", "<="):
            return Relation(op, left, right)
        return Relation(op.replace(">", "<"), right, left)

    def _full_test_follows(self) -> bool:
        """After `AND` or `OR`: a comparison of its own, or a level 88 name."""
        n = 1
        if self.ahead(n).kind == "symbol" and self.ahead(n).text in ("=", "<", ">", "<=", ">="):
            return False
        while self.ahead(n).text in ("NOT", "("):
            n += 1
        if self.ahead(n).kind == "number":
            following = self.ahead(n + 1).text
            return following not in ("OR", "AND", "", ".", "THEN", ")") and following not in _VERBS
        return True


def _chain(op: str, terms: list[Expr]) -> Expr:
    out = terms[0]
    for term in terms[1:]:
        out = Operation(op, out, term)
    return out


def _any(tests: list[Condition]) -> Condition:
    out = tests[0]
    for test in tests[1:]:
        out = Not(Both(Not(out), Not(test)))
    return out


def read_statement(source: str) -> Statement:
    return Reader(source).single()


# --- names


def names_of(node: Expr | Condition | Statement | Iterable[Statement]) -> set[str]:
    """Every field a piece of source reads or writes."""
    if isinstance(node, Name):
        return {node.text}
    if isinstance(node, Assign):
        out = names_of(node.value) | {name for name, _ in node.targets}
        return out | names_of(node.on_error or ()) | names_of(node.not_on_error)
    if isinstance(node, Remainder):
        used = names_of(node.dividend) | names_of(node.divisor)
        return used | {node.quotient[0], node.target}
    if isinstance(node, Move):
        return names_of(node.value) | set(node.targets)
    if isinstance(node, (tuple, list)):
        return set().union(*(names_of(n) for n in node)) if node else set()
    if isinstance(node, Repeat):
        out = names_of(node.body) | ({node.counter} if node.counter else set())
        for part in (node.start, node.step, node.until):
            out |= names_of(part) if part is not None else set()
        return out
    found: set[str] = set()
    for value in vars(node).values() if hasattr(node, "__dict__") else ():
        if isinstance(value, (Number, Name, Operation, Minus, Call, Relation, Not, Both, Flag, tuple)):
            found |= names_of(value)  # type: ignore[arg-type]
    return found


# --- meaning


@dataclass(frozen=True)
class _Value:
    """A result in the middle of a formula: its digits before and after the point."""

    term: Term
    whole: int
    decimals: int


@dataclass
class Machine:
    """Runs statements on symbols. `state` says what each field holds, as a `Term`."""

    fields: dict[str, Field]
    dialect: str = GNUCOBOL
    flags: dict[str, Condition] = field(default_factory=dict)
    paragraphs: dict[str, tuple[Statement, ...]] = field(default_factory=dict)
    state: dict[str, Term] = field(default_factory=dict)
    overflow: Term = T.FALSE
    """The inputs on which a result did not fit its field, and COBOL dropped the first digits."""
    skipped: list[str] = field(default_factory=list)
    unroll: int = 64
    rounding_digit: bool = True
    """IBM may keep one more decimal in the middle when the result is ROUNDED. Its manual does not
    say when, so a proof with the rules of IBM has to hold with it and without it."""

    def __post_init__(self) -> None:
        if self.dialect not in DIALECTS:
            raise CobolUnread(f"unknown dialect {self.dialect!r}: {', '.join(DIALECTS)}")
        self._path = T.TRUE
        self._errors: list[Term] = []
        self._failed = T.FALSE
        self._unclear = T.FALSE
        self._calls: list[str] = []

    @property
    def undefined(self) -> Term:
        """The inputs on which COBOL has no result: a division by zero, a digit lost on the left."""
        return T.either(self._failed, self._unclear)

    # fields

    def field_of(self, name: str) -> Field:
        found = self.fields.get(name) or self.fields.get(name.split("(")[0])
        if found is None:
            raise CobolUnread(f"{name} has no PIC")
        return found

    def load(self, name: str) -> Term:
        self.field_of(name)
        return self.state.setdefault(name, T.var(name))

    def _keep(self, name: str, value: Term) -> None:
        self.state[name] = T.ite(self._path, value, self.load(name))

    # formulas

    def value(self, expr: Expr, dmax: int = 0) -> _Value:
        if isinstance(expr, Number):
            whole, _, decimals = expr.text.partition(".")
            return _Value(T.const(Fraction(expr.text)), len(whole.lstrip("0")), len(decimals))
        if isinstance(expr, Name):
            f = self.field_of(expr.text)
            return _Value(self.load(expr.text), f.whole, f.decimals)
        if isinstance(expr, Minus):
            inner = self.value(expr.of, dmax)
            return replace(inner, term=T.neg(inner.term))
        if isinstance(expr, Call):
            return self._call(expr, dmax)
        left = self.value(expr.left, dmax)
        if expr.op == "**":
            return self._power(left, expr.right, dmax)
        right = self.value(expr.right, dmax)
        if expr.op in "+-":
            term = (T.add if expr.op == "+" else T.sub)(left.term, right.term)
            whole = max(left.whole, right.whole) + 1
            return self._carry(term, whole, max(left.decimals, right.decimals), dmax)
        if expr.op == "*":
            term = T.mul(left.term, right.term)
            return self._carry(term, left.whole + right.whole, left.decimals + right.decimals, dmax)
        self._cannot(T.equal(right.term, T.ZERO))
        quotient = T.div(left.term, right.term)
        extra = left.decimals - right.decimals
        if self.dialect == GNUCOBOL:
            decimals = _MAX_DIGITS + max(extra, 0)
            cut = T.rounded(quotient, decimals, T.DOWN)
            return _Value(cut, left.whole + right.decimals, decimals)
        decimals = max(extra, dmax)
        cut = T.rounded(quotient, decimals, T.DOWN)
        return self._carry(cut, left.whole + right.decimals, decimals, dmax)

    def _no_answer(self, when: Term) -> None:
        """0 ** 0: GnuCOBOL gives 1, and calls it a size error or not depending on what follows."""
        self._unclear = T.either(self._unclear, T.both(self._path, when))

    def _cannot(self, when: Term) -> None:
        self._failed = T.either(self._failed, T.both(self._path, when))
        self._errors.append(when)

    def _carry(self, term: Term, whole: int, decimals: int, dmax: int) -> _Value:
        """IBM keeps 30 or 31 digits of a result in the middle. GnuCOBOL keeps them all."""
        if self.dialect == GNUCOBOL:
            return _Value(term, whole, decimals)
        top = 30 if self.dialect == IBM else 31
        if whole + decimals <= top:
            return _Value(term, whole, decimals)
        if decimals <= dmax:
            kept, places = top - decimals, decimals
        elif whole + dmax <= top:
            kept, places = whole, top - whole
        else:
            kept, places = top - dmax, dmax
        if kept < whole:
            self._cannot(T.at_most(T.const(10**kept), T.absolute(term)))
        return _Value(T.rounded(term, places, T.DOWN), kept, places)

    def _power(self, base: _Value, exponent: Expr, dmax: int) -> _Value:
        if self.dialect != GNUCOBOL:
            raise CobolUnread("** follows rules of its own on IBM, which are not read")
        n = self.value(exponent)
        if n.term.op == "const":
            if n.term.data.denominator != 1:
                raise CobolUnread("** with a number that is not whole is not read")
            times = int(n.term.data)
            size = abs(times)
            if size > 10_000:
                raise CobolUnread("** with a number above 10000 is not read")
        elif isinstance(exponent, Name) and n.decimals == 0:
            f = self.field_of(exponent.text)
            if f.signed or f.whole > 4:
                raise CobolUnread("** needs a whole number, not negative, of 4 digits at most")
            self._no_answer(T.both(T.equal(base.term, T.ZERO), T.equal(n.term, T.ZERO)))
            return _Value(T.power(base.term, n.term), base.whole * f.limit, base.decimals)
        else:
            raise CobolUnread("** needs a whole number or a whole field")
        raised = T.power(base.term, T.const(size))
        if times < 0:
            # GnuCOBOL 3.1.2 and 3.2 write over a constant exponent below zero: A ** -2 is right the
            # first time the statement runs, and something else from the second time on.
            raise CobolUnread("** with a number below zero is not read: divide by the power")
        if times > 0:
            return _Value(raised, base.whole * size, base.decimals * size)
        self._no_answer(T.equal(base.term, T.ZERO))
        return _Value(T.ONE, 1, 0)

    def _call(self, call: Call, dmax: int) -> _Value:
        if self.dialect != GNUCOBOL:
            raise CobolUnread("FUNCTION is read only with the rules of GnuCOBOL")
        args = [self.value(a, dmax) for a in call.arguments]
        name = call.function
        if name == "ABS" and len(args) == 1:
            return replace(args[0], term=T.absolute(args[0].term))
        if name in ("INTEGER", "INTEGER-PART") and len(args) == 1:
            mode = T.FLOOR if name == "INTEGER" else T.DOWN
            return _Value(T.rounded(args[0].term, 0, mode), args[0].whole + 1, 0)
        if name in ("MAX", "MIN") and args:
            out = args[0]
            for arg in args[1:]:
                first = T.less(out.term, arg.term)
                a, b = (arg.term, out.term) if name == "MAX" else (out.term, arg.term)
                out = _Value(
                    T.ite(first, a, b), max(out.whole, arg.whole), max(out.decimals, arg.decimals)
                )
            return out
        if name in ("MOD", "REM") and len(args) == 2:
            a, b = args
            self._cannot(T.equal(b.term, T.ZERO))
            whole = T.rounded(T.div(a.term, b.term), 0, T.FLOOR if name == "MOD" else T.DOWN)
            return _Value(
                T.sub(a.term, T.mul(b.term, whole)), max(a.whole, b.whole), max(a.decimals, b.decimals)
            )
        raise CobolUnread(f"FUNCTION {name} is not read")

    # storing

    def store(self, name: str, mode: str, value: Term, phrase: bool, bad: Term) -> Term:
        """Puts a result in a field. Returns when it is a size error."""
        f = self.field_of(name)
        kept = T.rounded(value, f.decimals, mode)
        limit = T.const(f.limit)
        size = T.absolute(kept)
        too_big = T.either(T.at_most(limit, kept), T.at_most(kept, T.neg(limit)))
        if phrase:
            wrong = T.either(bad, too_big)
            self._keep(name, T.ite(wrong, self.load(name), self._signed_as(f, kept, size)))
            return wrong
        cut = T.sub(kept, T.mul(limit, T.rounded(T.mul(kept, T.const(Fraction(1, f.limit))), 0, T.DOWN)))
        self.overflow = T.either(self.overflow, T.both(self._path, too_big))
        if not f.signed:
            self.overflow = T.either(self.overflow, T.both(self._path, T.less(kept, T.ZERO)))
        stored = T.ite(too_big, self._signed_as(f, cut, T.absolute(cut)), self._signed_as(f, kept, size))
        self._keep(name, stored)
        return bad

    @staticmethod
    def _signed_as(f: Field, value: Term, size: Term) -> Term:
        return value if f.signed else size

    def _dmax(self, exprs: Iterable[Expr], targets: Iterable[tuple[str, str]] = ()) -> int:
        """IBM: the most decimals of the results and of the operands that divide nothing."""
        exprs = tuple(exprs)
        last = len(exprs) == 1 and isinstance(exprs[0], Operation) and exprs[0].op == "/"
        most = [
            # A quotient that is the result itself needs the digit: there is nothing else to round.
            self.field_of(n).decimals + ((self.rounding_digit or last) and mode != T.DOWN)
            for n, mode in targets
        ]

        def look(e: Expr, divides: bool) -> None:
            if isinstance(e, Number) and not divides:
                most.append(len(e.text.partition(".")[2]))
            elif isinstance(e, Name) and not divides:
                most.append(self.field_of(e.text).decimals)
            elif isinstance(e, Minus):
                look(e.of, divides)
            elif isinstance(e, Operation):
                look(e.left, False)
                look(e.right, e.op in ("/", "**"))

        for e in exprs:
            look(e, False)
        return max(most, default=0)

    # conditions

    def test(self, c: Condition) -> Term:
        if isinstance(c, Not):
            return T.negate(self.test(c.of))
        if isinstance(c, Both):
            return T.both(self.test(c.left), self.test(c.right))
        if isinstance(c, Flag):
            if c.name not in self.flags:
                raise CobolUnread(f"{c.name} is not a level 88 name")
            return self.test(self.flags[c.name])
        dmax = self._dmax((c.left, c.right))
        left, right = self.value(c.left, dmax).term, self.value(c.right, dmax).term
        if c.op == "=":
            return T.equal(left, right)
        return T.less(left, right) if c.op == "<" else T.at_most(left, right)

    # statements

    def run(self, statements: Iterable[Statement]) -> None:
        for statement in statements:
            self._run(statement)

    def _under(self, when: Term, body: Iterable[Statement]) -> None:
        before = self._path
        self._path = T.both(before, when)
        if self._path is not T.FALSE:
            self.run(body)
        self._path = before

    def _run(self, s: Statement) -> None:
        if isinstance(s, Assign):
            self._assign(s)
        elif isinstance(s, Move):
            # The value is read once, before the first target changes.
            value = self.value(s.value).term
            for target in s.targets:
                self.store(target, T.DOWN, value, False, T.FALSE)
        elif isinstance(s, If):
            when = self.test(s.condition)
            self._under(when, s.then)
            self._under(T.negate(when), s.otherwise)
        elif isinstance(s, Remainder):
            self._remainder(s)
        elif isinstance(s, Perform):
            body = self.paragraphs.get(s.paragraph)
            if body is None:
                raise CobolUnread(f"line {s.line}: paragraph {s.paragraph} not found")
            if s.paragraph in self._calls:
                raise CobolUnread(f"line {s.line}: {s.paragraph} performs itself")
            self._calls.append(s.paragraph)
            self.run(body)
            self._calls.pop()
        elif isinstance(s, Repeat):
            self._repeat(s)
        else:
            self.skipped.append(f"line {s.line}: {s.verb}")

    def _assign(self, s: Assign) -> None:
        self._errors = []
        failed = self._failed
        value = self.value(s.value, self._dmax((s.value,), s.targets)).term
        bad = T.either(*self._errors) if self._errors else T.FALSE
        if s.with_phrase:
            self._failed = failed  # the statement says what happens
        wrong = T.FALSE
        for name, mode in s.targets:
            wrong = T.either(wrong, self.store(name, mode, value, s.with_phrase, bad))
        if s.on_error:
            self._under(wrong, s.on_error)
        if s.not_on_error:
            self._under(T.negate(wrong), s.not_on_error)

    def _remainder(self, s: Remainder) -> None:
        """The remainder comes from the quotient cut to the decimals of its field."""
        name, mode = s.quotient
        pair = (s.dividend, s.divisor)
        dividend, divisor = (self.value(e).term for e in pair)
        quotient = self.value(Operation("/", *pair), self._dmax(pair, (s.quotient,))).term
        cut = T.rounded(quotient, self.field_of(name).decimals, T.DOWN)
        self.store(name, mode, quotient, False, T.FALSE)
        self.store(s.target, T.DOWN, T.sub(dividend, T.mul(cut, divisor)), False, T.FALSE)

    def _repeat(self, s: Repeat) -> None:
        if s.times is not None:
            if s.times > self.unroll:
                raise CobolUnread(f"line {s.line}: a loop of more than {self.unroll} turns is not read")
            for _ in range(s.times):
                self.run(s.body)
            return
        if s.counter and s.start and s.step:
            self._run(Move(s.start, (s.counter,), s.line))
        assert s.until is not None
        before = self._path
        for _ in range(self.unroll + 1):
            stop = self.test(s.until)
            self._path = T.both(self._path, T.negate(stop))
            if self._path is T.FALSE:
                break
            self.run(s.body)
            if s.counter and s.step:
                plus = Operation("+", Name(s.counter), s.step)
                self._run(Assign(((s.counter, T.DOWN),), plus, line=s.line))
        else:
            raise CobolUnread(
                f"line {s.line}: the number of turns of this loop is not known, or is above {self.unroll}"
            )
        self._path = before
