"""Reads Java arithmetic and says what a JVM computes, as a `Term`.

`BigDecimal` keeps its scale, because `divide(b, mode)` uses it. A `double` is a real double:
every operation is rounded to the nearest IEEE 754 number, as Java 17 and later do. `int` and
`long` wrap around. What can throw is kept apart, in `throws`.

What is not read is refused with `JavaUnread`, never guessed.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction

from verify_cbl.exact import terms as T
from verify_cbl.exact.terms import Term


class JavaUnread(Exception):
    """A piece of Java whose result this module does not know."""


# --- the tree of the source


@dataclass(frozen=True)
class Literal:
    text: str
    type: str  # int long double boolean


@dataclass(frozen=True)
class Text:
    value: str


@dataclass(frozen=True)
class Id:
    name: str


@dataclass(frozen=True)
class Unary:
    op: str
    of: Node


@dataclass(frozen=True)
class Binary:
    op: str
    left: Node
    right: Node


@dataclass(frozen=True)
class Choice:
    test: Node
    then: Node
    otherwise: Node


@dataclass(frozen=True)
class Cast:
    type: str
    of: Node


@dataclass(frozen=True)
class New:
    type: str
    arguments: tuple[Node, ...]


@dataclass(frozen=True)
class Method:
    of: Node
    name: str
    arguments: tuple[Node, ...]


Node = Literal | Text | Id | Unary | Binary | Choice | Cast | New | Method


@dataclass(frozen=True)
class Set:
    """`type name = value;` or `name = value;`. `type` is empty for the second."""

    type: str
    name: str
    value: Node | None
    line: int = 0


@dataclass(frozen=True)
class Return:
    value: Node | None
    line: int = 0


@dataclass(frozen=True)
class IfElse:
    test: Node
    then: tuple[Stmt, ...]
    otherwise: tuple[Stmt, ...]
    line: int = 0


@dataclass(frozen=True)
class For:
    start: tuple[Stmt, ...]
    test: Node
    step: tuple[Stmt, ...]
    body: tuple[Stmt, ...]
    line: int = 0


Stmt = Set | Return | IfElse | For


@dataclass(frozen=True)
class MethodSource:
    name: str
    type: str
    parameters: tuple[tuple[str, str], ...]
    body: tuple[Stmt, ...]


# --- reading


@dataclass(frozen=True)
class _Token:
    kind: str
    text: str
    line: int


_TOKEN = re.compile(
    r"""(?P<space>\s+)
      | (?P<comment>//[^\n]*|/\*.*?\*/)
      | (?P<number>(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][-+]?\d+)?[lLdDfF]?)
      | (?P<word>[A-Za-z_$][\w$]*)
      | (?P<text>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
      | (?P<symbol>\+\+|--|[-+*/%]=|<=|>=|==|!=|&&|\|\||->|::|[-+*/%()=<>!?:;,.{}\[\]@&|^~])""",
    re.VERBOSE | re.DOTALL,
)


def _tokens(source: str) -> list[_Token]:
    out, at, line = [], 0, 1
    while at < len(source):
        match = _TOKEN.match(source, at)
        if match is None:
            raise JavaUnread(f"line {line}: cannot read {source[at : at + 12]!r}")
        kind = str(match.lastgroup)
        if kind not in ("space", "comment"):
            out.append(_Token(kind, match.group(), line))
        line += match.group().count("\n")
        at = match.end()
    out.append(_Token("end", "", line))
    return out


_NUMBERS = ("int", "long", "double", "short", "byte", "Integer", "Long", "Double", "BigDecimal")
_LEVELS = (("||",), ("&&",), ("==", "!="), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%"))


class Reader:
    """A line, or the body of a method."""

    def __init__(self, source: str) -> None:
        self._all = _tokens(source)
        self._at = 0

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

    def at(self, *texts: str) -> bool:
        return self.now.text in texts and self.now.kind in ("word", "symbol")

    def take(self, *texts: str) -> str | None:
        return self.step().text if self.at(*texts) else None

    def need(self, *texts: str) -> str:
        found = self.take(*texts)
        if found is None:
            raise self.unread(f"expected {' or '.join(texts)}")
        return found

    def unread(self, why: str) -> JavaUnread:
        return JavaUnread(f"line {self.now.line}: {why}, found {self.now.text or 'the end'!r}")

    def word(self) -> str:
        if self.now.kind != "word":
            raise self.unread("expected a name")
        return self.step().text

    # statements

    def line(self) -> Set:
        """`[type] name = value;`, or only the value."""
        statement = self._simple(alone=True)
        self.take(";")
        if self.now.kind != "end":
            raise self.unread("expected the end of the line")
        if isinstance(statement, Return):
            return Set("", "", statement.value, statement.line)
        return statement

    def _simple(self, alone: bool = False) -> Set | Return:
        line = self.now.line
        while self.take("final", "private", "public", "static", "protected"):
            pass
        if self.take("return"):
            return Return(None if self.at(";") else self.expression(), line)
        if self.now.kind == "word" and self.ahead().kind == "word" and not self.at("new"):
            kind = self.word()
            name = self.word()
            if kind in ("float", "Float"):
                raise JavaUnread(f"line {line}: float is not read")
            if kind not in (*_NUMBERS, "var", "boolean", "String"):
                raise JavaUnread(f"line {line}: the type {kind} is not read")
            value = self.expression() if self.take("=") else None
            return Set(kind, name, value, line)
        start = self._at
        if self.at("this") and self.ahead().text == ".":
            self.step()
            self.step()
        if self.now.kind == "word":
            name = self.word()
            op = self.take("=", "+=", "-=", "*=", "/=", "%=", "++", "--")
            if op == "=":
                return Set("", name, self.expression(), line)
            if op in ("++", "--"):
                return Set("", name, Binary(op[0], Id(name), Literal("1", "int")), line)
            if op is not None:
                # x op= y has a hidden cast to the type of x.
                return Set("", name, Cast(f"like {name}", Binary(op[0], Id(name), self.expression())), line)
        if not alone:
            raise self.unread("expected an assignment")
        self._at = start
        return Return(self.expression(), line)

    def block(self) -> tuple[Stmt, ...]:
        if not self.take("{"):
            return self._statement()
        out: list[Stmt] = []
        while not self.take("}"):
            if self.now.kind == "end":
                raise self.unread("expected }")
            out.extend(self._statement())
        return tuple(out)

    def _statement(self) -> tuple[Stmt, ...]:
        line = self.now.line
        if self.at("{"):
            return self.block()
        if self.take(";"):
            return ()
        if self.take("if"):
            self.need("(")
            test = self.expression()
            self.need(")")
            then = self.block()
            return (IfElse(test, then, self.block() if self.take("else") else (), line),)
        if self.take("for"):
            self.need("(")
            start = () if self.at(";") else (self._simple(),)
            self.need(";")
            test = self.expression()
            self.need(";")
            step = () if self.at(")") else (self._simple(),)
            self.need(")")
            return (For(start, test, step, self.block(), line),)
        if self.at("while", "do", "switch", "try", "throw", "break", "continue"):
            raise JavaUnread(f"line {line}: {self.now.text} is not read")
        if self.at("System"):
            while not self.take(";"):
                if self.step().kind == "end":
                    raise self.unread("expected ;")
            return ()
        statement = self._simple()
        self.need(";")
        return (statement,)

    # expressions

    def expression(self) -> Node:
        test = self._level(0)
        if not self.take("?"):
            return test
        then = self.expression()
        self.need(":")
        return Choice(test, then, self.expression())

    def _level(self, n: int) -> Node:
        if n == len(_LEVELS):
            return self._unary()
        left = self._level(n + 1)
        while op := self.take(*_LEVELS[n]):
            left = Binary(op, left, self._level(n + 1))
        return left

    def _unary(self) -> Node:
        if op := self.take("-", "+", "!"):
            return Unary(op, self._unary())
        if self.at("(") and self.ahead().text in (*_NUMBERS, "float") and self.ahead(2).text == ")":
            self.step()
            kind = self.word()
            self.step()
            return Cast(kind, self._unary())
        return self._after(self._primary())

    def _after(self, node: Node) -> Node:
        while self.take("."):
            name = self.word()
            if self.at("("):
                node = Method(node, name, self._arguments())
            elif isinstance(node, Id):
                node = Id(name) if node.name == "this" else Id(f"{node.name}.{name}")
            else:
                raise self.unread(f".{name} is not read")
        return node

    def _arguments(self) -> tuple[Node, ...]:
        self.need("(")
        out: list[Node] = []
        while not self.take(")"):
            out.append(self.expression())
            if not self.at(")"):
                self.need(",")
        return tuple(out)

    def _primary(self) -> Node:
        token = self.now
        if token.kind == "number":
            return _number(self.step())
        if token.kind == "text":
            return Text(self.step().text[1:-1])
        if self.take("("):
            inner = self.expression()
            self.need(")")
            return inner
        if self.take("new"):
            kind = self.word()
            while self.take("."):
                kind = self.word()
            return New(kind, self._arguments())
        if self.at("true", "false"):
            return Literal(self.step().text, "boolean")
        if token.kind == "word":
            name = self.word()
            if self.at("("):
                raise JavaUnread(f"line {token.line}: the method {name} is not read")
            return Id(name)
        raise self.unread("expected a value")


def _number(token: _Token) -> Literal:
    text = token.text.replace("_", "")
    last = text[-1].lower()
    if last == "f":
        raise JavaUnread(f"line {token.line}: float is not read")
    if last == "l":
        return Literal(text[:-1], "long")
    if last == "d" or any(c in text for c in ".eE"):
        return Literal(text.rstrip("dD"), "double")
    if len(text) > 1 and text[0] == "0":
        raise JavaUnread(f"line {token.line}: octal and hexadecimal numbers are not read")
    return Literal(text, "int")


def read_line(source: str) -> Set:
    """One line of Java. A last semicolon is not needed."""
    return Reader(source).line()


_METHOD = re.compile(
    r"(?:(?:public|private|protected|static|final|synchronized)\s+)*"
    r"(?P<type>[A-Za-z_][\w.<>]*)\s+(?P<name>[A-Za-z_]\w*)\s*\((?P<parameters>[^()]*)\)\s*"
    r"(?:throws\s+[\w.,\s]+)?(?=\{)"
)


def find_methods(source: str) -> dict[str, tuple[str, str, str, int]]:
    """Name, return type, parameters and place of each method of a file."""
    blank = re.sub(
        r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"',
        lambda m: re.sub(r"[^\n]", " ", m.group()),
        source,
        flags=re.DOTALL,
    )
    out: dict[str, tuple[str, str, str, int]] = {}
    for m in _METHOD.finditer(blank):
        if m.group("type") in ("new", "else", "return"):
            continue
        if m.group("name") in out:
            raise JavaUnread(f"more than one method is called {m.group('name')}")
        out[m.group("name")] = (m.group("name"), m.group("type"), m.group("parameters"), m.end())
    return out


def read_method(source: str, name: str) -> MethodSource:
    """One method of a file, whole."""
    methods = find_methods(source)
    if name not in methods:
        raise JavaUnread(f"no method is called {name}: found {', '.join(methods) or 'none'}")
    _, kind, listed, start = methods[name]
    depth, end = 0, start
    for token in re.finditer(r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|[{}]', source[start:], re.DOTALL):
        depth += (token.group() == "{") - (token.group() == "}")
        if depth == 0 and token.group() == "}":
            end = start + token.end()
            break
    reader = Reader("\n" * source[:start].count("\n") + source[start:end])
    parameters = []
    for item in filter(None, (p.strip() for p in listed.split(","))):
        words = [w for w in item.split() if w != "final" and not w.startswith("@")]
        if len(words) != 2:
            raise JavaUnread(f"the parameter {item!r} is not read")
        parameters.append((words[0], words[1]))
    return MethodSource(name, kind, tuple(parameters), reader.block())


_CLASSES = ("Math", "BigDecimal", "RoundingMode", "MathContext")


def names_of(node: object) -> set[str]:
    """Every plain name in a tree."""
    if isinstance(node, Id):
        return {node.name} if "." not in node.name and node.name not in _CLASSES else set()
    if isinstance(node, (tuple, list)):
        return set().union(*(names_of(n) for n in node)) if node else set()
    if isinstance(node, Set):
        return names_of(node.value) | ({node.name} if node.name else set())
    if hasattr(node, "__dataclass_fields__"):
        return set().union(set(), *(names_of(v) for v in vars(node).values()))
    return set()


# --- meaning


@dataclass(frozen=True)
class Value:
    """A Java value: its type, its number, and the scale of a `BigDecimal` when it is known."""

    type: str  # BigDecimal double int long boolean
    term: Term
    scale: int | None = None


_ROUNDING = {
    "UP": T.UP, "DOWN": T.DOWN, "CEILING": T.CEILING, "FLOOR": T.FLOOR,
    "HALF_UP": T.HALF_UP, "HALF_DOWN": T.HALF_DOWN, "HALF_EVEN": T.HALF_EVEN,
}  # fmt: skip
_CONTEXTS = {"DECIMAL32": 7, "DECIMAL64": 16, "DECIMAL128": 34}
_BITS = {"int": 32, "long": 64, "short": 16, "byte": 8}
_BIGDECIMAL_METHODS = (
    "add subtract multiply divide setScale negate abs pow remainder compareTo signum min max round "
    "movePointLeft movePointRight stripTrailingZeros intValue longValue intValueExact doubleValue "
    "divideToIntegralValue plus longValueExact scaleByPowerOfTen"
).split()


def guess_types(node: object) -> dict[str, str]:
    """The type of each name that a line uses without declaring it.

    A name is a `BigDecimal` when a method of `BigDecimal` is called on it or takes it, an `int`
    when it is the exponent of `pow`, and a `double` otherwise.
    """
    out: dict[str, str] = {}

    def look(n: object) -> None:
        if isinstance(n, Method) and not (isinstance(n.of, Id) and n.of.name in ("Math", "BigDecimal")):
            if isinstance(n.of, Id) and n.name in _BIGDECIMAL_METHODS:
                out[n.of.name] = "BigDecimal"
            for at, argument in enumerate(n.arguments):
                if isinstance(argument, Id) and "." not in argument.name:
                    whole = n.name in ("pow", "movePointLeft", "movePointRight") or at == 1
                    out.setdefault(argument.name, "int" if whole else "BigDecimal")
        for part in vars(n).values() if hasattr(n, "__dataclass_fields__") else ():
            for one in part if isinstance(part, tuple) else (part,):
                look(one)

    look(node)
    for name in names_of(node):
        out.setdefault(name, "double")
    return out


@dataclass
class Machine:
    """Runs Java on symbols. `state` says what each name holds."""

    state: dict[str, Value] = field(default_factory=dict)
    rounds: bool = False
    """Whether anything so far asked for a rounding."""
    unroll: int = 64

    def __post_init__(self) -> None:
        self.throws: Term = T.FALSE
        self.returned: Value | None = None
        self._path: Term = T.TRUE
        self._open: Term = T.TRUE  # the inputs that have not returned yet
        self._outputs: list[tuple[Term, Value]] = []

    def _throw(self, when: Term) -> None:
        self.throws = T.either(self.throws, T.both(self._path, when))

    # expressions

    def value(self, n: Node) -> Value:
        if isinstance(n, Literal):
            if n.type == "boolean":
                return Value("boolean", T.TRUE if n.text == "true" else T.FALSE)
            number = T.const(Fraction(n.text))
            if n.type == "double":
                return Value("double", T.double(number))
            if abs(number.data) >= 2 ** (_BITS[n.type] - 1):
                raise JavaUnread(f"{n.text} does not fit in {n.type}")
            return Value(n.type, number)
        if isinstance(n, Id):
            return self._name(n.name)
        if isinstance(n, Unary):
            return self._unary(n)
        if isinstance(n, Binary):
            return self._binary(n)
        if isinstance(n, Choice):
            return self._choice(n)
        if isinstance(n, Cast):
            of = self.value(n.of)
            kind = self.state[n.type[5:]].type if n.type.startswith("like ") else n.type
            return self.cast(of, kind)
        if isinstance(n, New):
            return self._new(n)
        if isinstance(n, Method):
            return self._method(n)
        raise JavaUnread(f"{n} is not read as a number")

    def _name(self, name: str) -> Value:
        if name in ("BigDecimal.ZERO", "BigDecimal.ONE", "BigDecimal.TWO", "BigDecimal.TEN"):
            number = {"ZERO": 0, "ONE": 1, "TWO": 2, "TEN": 10}[name[11:]]
            return Value("BigDecimal", T.const(number), 0)
        if name not in self.state:
            raise JavaUnread(f"{name} is not known")
        return self.state[name]

    def _unary(self, n: Unary) -> Value:
        of = self.value(n.of)
        if n.op == "!":
            return Value("boolean", T.negate(self._truth(of)))
        kind = self._primitive(of)
        if n.op == "+":
            return of
        return self._whole(kind, T.neg(of.term)) if kind != "double" else Value(kind, T.neg(of.term))

    @staticmethod
    def _truth(v: Value) -> Term:
        if v.type != "boolean":
            raise JavaUnread(f"a {v.type} is not a condition")
        return v.term

    @staticmethod
    def _primitive(v: Value) -> str:
        if v.type in ("BigDecimal", "boolean", "String"):
            raise JavaUnread(f"an operator on a {v.type} does not compile")
        return v.type

    def _binary(self, n: Binary) -> Value:
        if n.op in ("&&", "||"):
            left = self._truth(self.value(n.left))
            before = self._path
            self._path = T.both(before, left if n.op == "&&" else T.negate(left))
            right = self._truth(self.value(n.right))
            self._path = before
            return Value("boolean", (T.both if n.op == "&&" else T.either)(left, right))
        a, b = self.value(n.left), self.value(n.right)
        kinds = {self._primitive(a), self._primitive(b)}
        kind = "double" if "double" in kinds else "long" if "long" in kinds else "int"
        if kind == "double":
            a, b = self.cast(a, "double"), self.cast(b, "double")
        x, y = a.term, b.term
        if n.op in ("==", "!=", "<", ">", "<=", ">="):
            test = {
                "==": lambda: T.equal(x, y), "!=": lambda: T.negate(T.equal(x, y)),
                "<": lambda: T.less(x, y), ">": lambda: T.less(y, x),
                "<=": lambda: T.at_most(x, y), ">=": lambda: T.at_most(y, x),
            }[n.op]()  # fmt: skip
            return Value("boolean", test)
        if n.op in "/%":
            # Zero throws for whole numbers. For a double it gives Infinity or NaN, not an amount.
            self._throw(T.equal(y, T.ZERO))
        if n.op == "+":
            out = T.add(x, y)
        elif n.op == "-":
            out = T.sub(x, y)
        elif n.op == "*":
            out = T.mul(x, y)
        elif n.op == "/":
            out = T.div(x, y) if kind == "double" else T.rounded(T.div(x, y), 0, T.DOWN)
            self.rounds |= kind != "double"
        else:
            out = T.sub(x, T.mul(y, T.rounded(T.div(x, y), 0, T.DOWN)))
        return Value("double", T.double(out)) if kind == "double" else self._whole(kind, out)

    def _choice(self, n: Choice) -> Value:
        test = self._truth(self.value(n.test))
        before = self._path
        self._path = T.both(before, test)
        a = self.value(n.then)
        self._path = T.both(before, T.negate(test))
        b = self.value(n.otherwise)
        self._path = before
        return self._merge(test, a, b)

    def _merge(self, test: Term, a: Value, b: Value) -> Value:
        if a.type != b.type:
            order = ("byte", "short", "int", "long", "double")
            if a.type not in order or b.type not in order:
                raise JavaUnread(f"one side gives {a.type} and the other {b.type}")
            wide = max(a.type, b.type, key=order.index)
            a, b = self.cast(a, wide), self.cast(b, wide)
        scale = a.scale if a.scale == b.scale else None
        return Value(a.type, T.ite(test, a.term, b.term), scale)

    def _whole(self, kind: str, term: Term) -> Value:
        """Keep the last 32 or 64 bits."""
        kind = "int" if kind in ("short", "byte") else kind
        if term.op == "const" and -(2 ** (_BITS[kind] - 1)) <= term.data < 2 ** (_BITS[kind] - 1):
            return Value(kind, term)
        return Value(kind, wrap(term, _BITS[kind]))

    def cast(self, v: Value, kind: str) -> Value:
        kind = {"Integer": "int", "Long": "long", "Double": "double"}.get(kind, kind)
        if kind == v.type:
            return v
        source = self._primitive(v) if kind != "BigDecimal" else v.type
        if kind == "double":
            return Value("double", T.double(v.term))
        if kind in _BITS:
            term = v.term
            if source == "double":
                self.rounds = True
                term = T.rounded(term, 0, T.DOWN)
                bits = max(_BITS[kind], 32)
                term = _clamp(term, bits)
            return Value(kind, wrap(term, _BITS[kind]))
        raise JavaUnread(f"a {v.type} does not become a {kind}")

    def assign(self, v: Value, kind: str) -> Value:
        """What a variable of this type holds, when Java accepts the line."""
        kind = {"Integer": "int", "Long": "long", "Double": "double", "var": v.type}.get(kind, kind)
        order = ("byte", "short", "int", "long", "double")
        if kind == v.type:
            return v
        small = v.term.op == "const" and v.type == "int" and kind in ("byte", "short")
        if kind in order and v.type in order and (small or order.index(v.type) < order.index(kind)):
            return self.cast(v, kind)
        raise JavaUnread(f"a {v.type} cannot be put in a {kind} without a cast")

    # BigDecimal

    def _new(self, n: New) -> Value:
        if n.type != "BigDecimal" or not n.arguments:
            raise JavaUnread(f"new {n.type} is not read as a number")
        if isinstance(n.arguments[0], Text):
            if len(n.arguments) > 1:
                raise JavaUnread("new BigDecimal(text, context) is not read")
            return _decimal(n.arguments[0].value)
        of = self.value(n.arguments[0])
        kind = self._primitive(of)
        out = Value("BigDecimal", of.term, None if kind == "double" else 0)
        return self._context(out, n.arguments[1]) if len(n.arguments) == 2 else out

    def _big(self, n: Node) -> Value:
        v = self.value(n)
        if v.type != "BigDecimal":
            raise JavaUnread(f"a {v.type} does not compile where a BigDecimal is needed")
        return v

    def _constant(self, n: Node) -> int:
        v = self.value(n)
        if v.type != "int" or v.term.op != "const":
            raise JavaUnread("a scale or a precision must be a number")
        return int(v.term.data)

    @staticmethod
    def _mode(n: Node) -> str | None:
        if isinstance(n, Id):
            name = re.sub(r"^(RoundingMode\.|BigDecimal\.ROUND_)", "", n.name)
            if name == "UNNECESSARY":
                raise JavaUnread("RoundingMode.UNNECESSARY is not read")
            return _ROUNDING.get(name)
        return None

    def _context(self, v: Value, n: Node) -> Value:
        """Round to a `MathContext`."""
        digits, mode = 0, T.HALF_EVEN
        if isinstance(n, Id) and n.name.startswith("MathContext."):
            name = n.name[12:]
            if name == "UNLIMITED":
                return v
            if name not in _CONTEXTS:
                raise JavaUnread(f"{n.name} is not read")
            digits = _CONTEXTS[name]
        elif isinstance(n, New) and n.type == "MathContext" and n.arguments:
            digits, mode = self._constant(n.arguments[0]), T.HALF_UP
            if len(n.arguments) == 2:
                found = self._mode(n.arguments[1])
                if found is None:
                    raise JavaUnread("the rounding mode of the MathContext is not read")
                mode = found
        else:
            raise JavaUnread("expected a MathContext")
        return Value("BigDecimal", T.significant(v.term, digits, mode)) if digits else v

    def _method(self, n: Method) -> Value:
        if isinstance(n.of, Id) and n.of.name == "Math":
            return self._math(n)
        if isinstance(n.of, Id) and n.of.name == "BigDecimal":
            return self._value_of(n)
        me = self.value(n.of)
        if me.type != "BigDecimal":
            raise JavaUnread(f"a {me.type} has no method {n.name}")
        args = n.arguments
        method: Callable[[Value, tuple[Node, ...]], Value] | None = getattr(
            self, f"_m_{n.name}", None
        )
        if method is None:
            raise JavaUnread(f"BigDecimal.{n.name} is not read")
        return method(me, args)

    def _value_of(self, n: Method) -> Value:
        if n.name != "valueOf" or not n.arguments:
            raise JavaUnread(f"BigDecimal.{n.name} is not read")
        of = self.value(n.arguments[0])
        kind = self._primitive(of)
        if len(n.arguments) == 2:
            scale = self._constant(n.arguments[1])
            if kind == "double":
                raise JavaUnread("BigDecimal.valueOf(double, int) does not compile")
            return Value("BigDecimal", T.mul(of.term, T.const(Fraction(10) ** -scale)), scale)
        if kind == "double":
            return Value("BigDecimal", T.shortest(of.term))
        return Value("BigDecimal", of.term, 0)

    def _pair(self, me: Value, args: tuple[Node, ...]) -> tuple[Value, Value, Node | None]:
        if len(args) not in (1, 2):
            raise JavaUnread("wrong number of arguments")
        return me, self._big(args[0]), args[1] if len(args) == 2 else None

    def _m_add(self, me: Value, args: tuple[Node, ...]) -> Value:
        a, b, context = self._pair(me, args)
        scale = max(a.scale, b.scale) if a.scale is not None and b.scale is not None else None
        out = Value("BigDecimal", T.add(a.term, b.term), scale)
        return self._context(out, context) if context else out

    def _m_subtract(self, me: Value, args: tuple[Node, ...]) -> Value:
        a, b, context = self._pair(me, args)
        scale = max(a.scale, b.scale) if a.scale is not None and b.scale is not None else None
        out = Value("BigDecimal", T.sub(a.term, b.term), scale)
        return self._context(out, context) if context else out

    def _m_multiply(self, me: Value, args: tuple[Node, ...]) -> Value:
        a, b, context = self._pair(me, args)
        scale = a.scale + b.scale if a.scale is not None and b.scale is not None else None
        out = Value("BigDecimal", T.mul(a.term, b.term), scale)
        return self._context(out, context) if context else out

    def _m_divide(self, me: Value, args: tuple[Node, ...]) -> Value:
        by = self._big(args[0]) if args else None
        if by is None or len(args) > 3:
            raise JavaUnread("wrong number of arguments for divide")
        self._throw(T.equal(by.term, T.ZERO))
        quotient = T.div(me.term, by.term)
        if len(args) == 1:
            self._throw(T.negate(T.terminates(quotient)))
            return Value("BigDecimal", quotient)
        mode = self._mode(args[-1])
        if len(args) == 2 and mode is None:
            if isinstance(args[1], Id) and args[1].name == "MathContext.UNLIMITED":
                self._throw(T.negate(T.terminates(quotient)))
            return self._context(Value("BigDecimal", quotient), args[1])
        if mode is None:
            raise JavaUnread("the rounding mode of divide is not read")
        if len(args) == 2:
            if me.scale is None:
                raise JavaUnread("divide(b, mode) uses a scale that is not known here")
            scale = me.scale
        else:
            scale = self._constant(args[1])
        self.rounds = True
        return Value("BigDecimal", T.rounded(quotient, scale, mode), scale)

    def _m_setScale(self, me: Value, args: tuple[Node, ...]) -> Value:
        if len(args) not in (1, 2):
            raise JavaUnread("wrong number of arguments for setScale")
        scale = self._constant(args[0])
        mode = self._mode(args[1]) if len(args) == 2 else T.DOWN
        if mode is None:
            raise JavaUnread("the rounding mode of setScale is not read")
        self.rounds = True
        kept = T.rounded(me.term, scale, mode)
        if len(args) == 1:
            self._throw(T.negate(T.equal(kept, me.term)))
        return Value("BigDecimal", kept, scale)

    def _m_round(self, me: Value, args: tuple[Node, ...]) -> Value:
        return self._context(me, args[0])

    def _m_negate(self, me: Value, args: tuple[Node, ...]) -> Value:
        return Value("BigDecimal", T.neg(me.term), me.scale)

    def _m_plus(self, me: Value, args: tuple[Node, ...]) -> Value:
        return me

    def _m_abs(self, me: Value, args: tuple[Node, ...]) -> Value:
        return Value("BigDecimal", T.absolute(me.term), me.scale)

    def _m_stripTrailingZeros(self, me: Value, args: tuple[Node, ...]) -> Value:
        return Value("BigDecimal", me.term)

    def _m_pow(self, me: Value, args: tuple[Node, ...]) -> Value:
        if len(args) not in (1, 2):
            raise JavaUnread("wrong number of arguments for pow")
        n = self.value(args[0])
        if n.type != "int":
            raise JavaUnread(f"pow takes an int, not a {n.type}")
        if len(args) == 2:
            raise JavaUnread("pow(n, context) is not read")
        self._throw(T.less(n.term, T.ZERO))
        if n.term.op == "const":
            if not 0 <= n.term.data <= 10_000:
                raise JavaUnread("the exponent of pow must be between 0 and 10000")
            scale = me.scale * int(n.term.data) if me.scale is not None else None
            return Value("BigDecimal", T.power(me.term, n.term), scale)
        exponent = T.ite(T.less(n.term, T.ZERO), T.ZERO, n.term)
        plain = n.term.op == "var"
        return Value("BigDecimal", T.power(me.term, n.term if plain else exponent))

    def _m_remainder(self, me: Value, args: tuple[Node, ...]) -> Value:
        _, by, context = self._pair(me, args)
        if context:
            raise JavaUnread("remainder(b, context) is not read")
        self._throw(T.equal(by.term, T.ZERO))
        whole = T.rounded(T.div(me.term, by.term), 0, T.DOWN)
        return Value("BigDecimal", T.sub(me.term, T.mul(by.term, whole)))

    def _m_divideToIntegralValue(self, me: Value, args: tuple[Node, ...]) -> Value:
        _, by, context = self._pair(me, args)
        if context:
            raise JavaUnread("divideToIntegralValue(b, context) is not read")
        self._throw(T.equal(by.term, T.ZERO))
        self.rounds = True
        return Value("BigDecimal", T.rounded(T.div(me.term, by.term), 0, T.DOWN))

    def _m_min(self, me: Value, args: tuple[Node, ...]) -> Value:
        _, b, _ = self._pair(me, args)
        return self._merge(T.at_most(me.term, b.term), me, b)

    def _m_max(self, me: Value, args: tuple[Node, ...]) -> Value:
        _, b, _ = self._pair(me, args)
        return self._merge(T.at_most(b.term, me.term), me, b)

    def _m_compareTo(self, me: Value, args: tuple[Node, ...]) -> Value:
        _, b, _ = self._pair(me, args)
        return Value("int", _sign(T.less(me.term, b.term), T.equal(me.term, b.term)))

    def _m_signum(self, me: Value, args: tuple[Node, ...]) -> Value:
        return Value("int", _sign(T.less(me.term, T.ZERO), T.equal(me.term, T.ZERO)))

    def _moved(self, me: Value, args: tuple[Node, ...], sign: int) -> Value:
        by = sign * self._constant(args[0])
        scale = max(me.scale + by, 0) if me.scale is not None else None
        return Value("BigDecimal", T.mul(me.term, T.const(Fraction(10) ** -by)), scale)

    def _m_movePointLeft(self, me: Value, args: tuple[Node, ...]) -> Value:
        return self._moved(me, args, 1)

    def _m_movePointRight(self, me: Value, args: tuple[Node, ...]) -> Value:
        return self._moved(me, args, -1)

    def _m_scaleByPowerOfTen(self, me: Value, args: tuple[Node, ...]) -> Value:
        by = self._constant(args[0])
        scale = me.scale - by if me.scale is not None else None
        return Value("BigDecimal", T.mul(me.term, T.const(Fraction(10) ** by)), scale)

    def _m_doubleValue(self, me: Value, args: tuple[Node, ...]) -> Value:
        return Value("double", T.double(me.term))

    def _m_intValue(self, me: Value, args: tuple[Node, ...]) -> Value:
        self.rounds |= me.scale != 0
        return Value("int", wrap(T.rounded(me.term, 0, T.DOWN), 32))

    def _m_longValue(self, me: Value, args: tuple[Node, ...]) -> Value:
        self.rounds |= me.scale != 0
        return Value("long", wrap(T.rounded(me.term, 0, T.DOWN), 64))

    def _exact_whole(self, me: Value, kind: str) -> Value:
        out = wrap(T.rounded(me.term, 0, T.DOWN), _BITS[kind])
        self._throw(T.negate(T.equal(out, me.term)))
        return Value(kind, out)

    def _m_intValueExact(self, me: Value, args: tuple[Node, ...]) -> Value:
        return self._exact_whole(me, "int")

    def _m_longValueExact(self, me: Value, args: tuple[Node, ...]) -> Value:
        return self._exact_whole(me, "long")

    # Math

    def _math(self, n: Method) -> Value:
        args = [self.value(a) for a in n.arguments]
        kinds = [self._primitive(a) for a in args]
        if n.name == "round" and len(args) == 1:
            self.rounds = True
            if kinds[0] != "double":
                # Java picks round(float) for a whole number: above 16,777,216 it loses digits.
                return Value("int", _clamp(_as_float(args[0].term), 32))
            of = args[0].term
            return Value("long", _clamp(T.rounded(of, 0, T.HALF_CEILING), 64))
        if n.name in ("floor", "ceil", "rint") and len(args) == 1:
            self.rounds = True
            mode = {"floor": T.FLOOR, "ceil": T.CEILING, "rint": T.HALF_EVEN}[n.name]
            # A whole number next to a double is itself a double.
            return Value("double", T.rounded(self.cast(args[0], "double").term, 0, mode))
        if n.name == "abs" and len(args) == 1:
            absolute = T.absolute(args[0].term)
            return Value(kinds[0], absolute) if kinds[0] == "double" else self._whole(kinds[0], absolute)
        if n.name in ("min", "max") and len(args) == 2:
            order = ("byte", "short", "int", "long", "double")
            wide = max(kinds, key=order.index)
            a, b = (self.cast(v, wide) for v in args)
            first = T.at_most(a.term, b.term) if n.name == "min" else T.at_most(b.term, a.term)
            return self._merge(first, a, b)
        if n.name == "pow" and len(args) == 2 and all(a.term.op == "const" for a in args):
            base, exponent = (a.term.data for a in args)
            if exponent.denominator == 1 and abs(exponent) < 1000 and base:
                power = base ** int(exponent)
                if Fraction(T.to_double(power)) == power:
                    return Value("double", T.const(power))
        raise JavaUnread(f"Math.{n.name} is not read here")

    # statements

    def run(self, body: Iterable[Stmt]) -> None:
        for s in body:
            if self._path is T.FALSE or self._open is T.FALSE:
                return
            self._run(s)

    def _run(self, s: Stmt) -> None:
        before = self._path
        self._path = T.both(before, self._open)
        if isinstance(s, Set):
            self._set(s)
        elif isinstance(s, Return):
            if s.value is not None:
                self._outputs.append((self._path, self.value(s.value)))
            self._open = T.both(self._open, T.negate(self._path))
        elif isinstance(s, IfElse):
            test = self._truth(self.value(s.test))
            here, declared = self._path, set(self.state)
            for when, body in ((test, s.then), (T.negate(test), s.otherwise)):
                self._path = T.both(here, when)
                self.run(body)
                self._drop(declared)
        else:
            self._for(s)
        self._path = before

    def _drop(self, declared: set[str]) -> None:
        for name in set(self.state) - declared:
            del self.state[name]

    def _set(self, s: Set) -> None:
        if s.type:
            if s.value is None:
                kind = {"Integer": "int", "Long": "long", "Double": "double"}.get(s.type, s.type)
                self.state[s.name] = Value(kind, T.ZERO, 0 if kind == "BigDecimal" else None)
                return
            if s.type in ("String",):
                raise JavaUnread(f"line {s.line}: String is not read")
            self.state[s.name] = self.assign(self.value(s.value), s.type)
            return
        if s.name not in self.state:
            raise JavaUnread(f"line {s.line}: {s.name} is not known")
        assert s.value is not None
        old = self.state[s.name]
        new = self.value(s.value)
        if isinstance(s.value, Binary) and new.type != old.type and s.value.right == Literal("1", "int"):
            new = self.cast(new, old.type)
        new = self.assign(new, old.type)
        self.state[s.name] = self._merge(self._path, new, old)

    def _for(self, s: For) -> None:
        declared = set(self.state)
        self.run(s.start)
        here = self._path
        for _ in range(self.unroll + 1):
            self._path = T.both(self._path, self._truth(self.value(s.test)))
            if self._path is T.FALSE:
                break
            self.run(s.body)
            self.run(s.step)
        else:
            raise JavaUnread(
                f"line {s.line}: the number of turns of this loop is not known, or is above {self.unroll}"
            )
        self._path = here
        self._drop(declared)

    def result(self) -> Value:
        """What the method returned, whatever way it took."""
        if not self._outputs:
            raise JavaUnread("the method returns nothing")
        out = self._outputs[-1][1]
        for when, value in reversed(self._outputs[:-1]):
            out = self._merge(when, value, out)
        return out


def wrap(term: Term, bits: int) -> Term:
    """The value left in a whole number of this many bits. Nothing changes when it fits."""
    half, whole = 2 ** (bits - 1), 2**bits
    fits = T.both(T.at_most(T.const(-half), term), T.less(term, T.const(half)))
    turns = T.rounded(T.mul(T.add(term, T.const(half)), T.const(Fraction(1, whole))), 0, T.FLOOR)
    return T.ite(fits, term, T.sub(term, T.mul(T.const(whole), turns)))


def _as_float(whole: Term) -> Term:
    """The float nearest to a whole number of 64 bits: 24 binary digits, ties to even."""
    size, out = T.absolute(whole), None
    for lost in range(40, 0, -1):
        step = Fraction(2**lost)
        near = T.mul(
            T.const(step), T.rounded(T.mul(whole, T.const(1 / step)), 0, T.HALF_EVEN)
        )
        out = near if out is None else T.ite(T.less(size, T.const(2 ** (24 + lost))), near, out)
    assert out is not None
    return T.ite(T.at_most(size, T.const(2**24)), whole, out)


def _clamp(term: Term, bits: int) -> Term:
    """Java puts a double too big for a whole number at its end."""
    low, high = T.const(-(2 ** (bits - 1))), T.const(2 ** (bits - 1) - 1)
    return T.ite(T.less(term, low), low, T.ite(T.less(high, term), high, term))


def _sign(less: Term, same: Term) -> Term:
    return T.ite(less, T.const(-1), T.ite(same, T.ZERO, T.ONE))


def _decimal(text: str) -> Value:
    if not re.fullmatch(r"[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?", text):
        raise JavaUnread(f"new BigDecimal({text!r}) is not read")
    digits, _, exponent = text.lower().partition("e")
    scale = len(digits.partition(".")[2]) - int(exponent or 0)
    return Value("BigDecimal", T.const(Fraction(text)), scale)


def line_value(
    source: str, variables: Mapping[str, tuple[Term, int]], types: Mapping[str, str] | None = None
) -> tuple[Value, Machine]:
    """What one line of Java computes.

    Args:
        source: The line.
        variables: The number each name holds, and its decimals.
        types: The types of names, when the guess of `guess_types` is wrong.
    """
    line = read_line(source)
    assert line.value is not None
    kinds = guess_types(line.value)
    if line.type in ("int", "long"):  # a double does not fit there: the names are whole numbers
        kinds = {n: line.type if k == "double" else k for n, k in kinds.items()}
    kinds |= dict(types or {})
    machine = Machine()
    for name in names_of(line.value):
        if name in variables:
            term, scale = variables[name]
            machine.state[name] = typed(term, scale, kinds[name], name)
    out = machine.value(line.value)
    if line.type:
        out = machine.assign(out, line.type)
    return out, machine


def typed(term: Term, scale: int, kind: str, name: str) -> Value:
    """An input as a value of a Java type: a `BigDecimal` with the decimals of its PIC."""
    kind = {"Integer": "int", "Long": "long", "Double": "double"}.get(kind, kind)
    if kind == "BigDecimal":
        return Value(kind, term, scale)
    if kind == "double":
        return Value(kind, T.double(term))
    if kind in ("int", "long"):
        if scale:
            raise JavaUnread(f"{name} has {scale} decimals and cannot be an {kind}")
        return Value(kind, wrap(term, _BITS[kind]))
    raise JavaUnread(f"the type {kind} of {name} is not read")
