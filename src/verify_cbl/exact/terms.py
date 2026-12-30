"""What a formula means, as a tree of exact numbers.

Both languages are turned into the same few nodes. Every node is an exact rational number:
the errors of COBOL and Java are nodes of their own, so they are never lost on the way.

- `round`  keeps some decimals, with a rounding mode;
- `sig`    keeps some significant digits (`MathContext`);
- `fp`     is the nearest IEEE 754 double. A Java operation on doubles is the exact operation
  followed by `fp`, because IEEE operations are correctly rounded;
- `repr`   is the shortest decimal that names a double (`Double.toString`).

Nodes are interned: two equal trees are the same object.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

HALF_UP = "half_up"
HALF_DOWN = "half_down"
HALF_EVEN = "half_even"
HALF_CEILING = "half_ceiling"  # Math.round
DOWN = "down"
UP = "up"
FLOOR = "floor"
CEILING = "ceiling"
MODES = (HALF_UP, HALF_DOWN, HALF_EVEN, HALF_CEILING, DOWN, UP, FLOOR, CEILING)
HALVES = (HALF_UP, HALF_DOWN, HALF_EVEN, HALF_CEILING)


class Term:
    """One node. Build it with the functions below, never directly."""

    __slots__ = ("op", "args", "data", "__weakref__")

    op: str
    args: tuple[Term, ...]
    data: Any

    def __repr__(self) -> str:
        return show(self)


_interned: dict[tuple[Any, ...], Term] = {}


def _mk(op: str, args: tuple[Term, ...] = (), data: Any = None) -> Term:
    key = (op, args, data)
    found = _interned.get(key)
    if found is None:
        found = Term()
        found.op, found.args, found.data = op, args, data
        _interned[key] = found
    return found


def forget() -> None:
    """Drop the table of nodes. Trees built before must not be mixed with later ones."""
    _interned.clear()
    _interned[("true", (), None)] = TRUE
    _interned[("not", (TRUE,), None)] = FALSE


TRUE = _mk("true")
FALSE = _mk("not", (TRUE,))


# --- numbers


def const(value: int | str | Fraction) -> Term:
    return _mk("const", data=Fraction(value))


def var(name: str) -> Term:
    return _mk("var", data=name)


ZERO = const(0)
ONE = const(1)


def add(a: Term, b: Term) -> Term:
    if a.op == b.op == "const":
        return const(a.data + b.data)
    if a is ZERO:
        return b
    if b is ZERO:
        return a
    return _mk("add", (a, b))


def mul(a: Term, b: Term) -> Term:
    if a.op == b.op == "const":
        return const(a.data * b.data)
    if a is ONE:
        return b
    if b is ONE:
        return a
    return _mk("mul", (a, b))


def neg(a: Term) -> Term:
    return mul(const(-1), a)


def sub(a: Term, b: Term) -> Term:
    return add(a, neg(b))


def div(a: Term, b: Term) -> Term:
    """Exact quotient, and 0 when `b` is 0: whoever builds it says apart what happens then."""
    if b.op == "const" and b.data != 0:
        return mul(a, const(1 / b.data))
    return _mk("div", (a, b))


def power(a: Term, n: Term) -> Term:
    """`a` to a whole, non-negative `n`."""
    if n.op == "const":
        if a.op == "const":
            return const(a.data ** int(n.data))
        if n.data == 0:
            return ONE
        if n.data == 1:
            return a
    return _mk("pow", (a, n))


def rounded(a: Term, scale: int, mode: str) -> Term:
    if a.op == "const":
        return const(round_fraction(a.data, scale, mode))
    if a.op == "round" and a.data[0] <= scale:
        return a
    return _mk("round", (a,), (scale, mode))


def significant(a: Term, digits: int, mode: str) -> Term:
    if a.op == "const":
        return const(round_significant(a.data, digits, mode))
    return _mk("sig", (a,), (digits, mode))


def double(a: Term) -> Term:
    if a.op == "const":
        return const(Fraction(to_double(a.data)))
    if a.op == "fp":
        return a
    return _mk("fp", (a,))


def shortest(a: Term) -> Term:
    """`Double.toString` of a double, read as a decimal."""
    if a.op == "const":
        return const(Fraction(repr(float(a.data))))
    return _mk("repr", (a,))


def ite(cond: Term, a: Term, b: Term) -> Term:
    if cond is TRUE or a is b:
        return a
    if cond is FALSE:
        return b
    return _mk("ite", (cond, a, b))


def absolute(a: Term) -> Term:
    return ite(less(a, ZERO), neg(a), a)


# --- conditions


def less(a: Term, b: Term) -> Term:
    if a.op == b.op == "const":
        return TRUE if a.data < b.data else FALSE
    return FALSE if a is b else _mk("lt", (a, b))


def equal(a: Term, b: Term) -> Term:
    if a.op == b.op == "const":
        return TRUE if a.data == b.data else FALSE
    return TRUE if a is b else _mk("eq", (a, b))


def negate(c: Term) -> Term:
    if c.op == "not":
        return c.args[0]
    return _mk("not", (c,))


def at_most(a: Term, b: Term) -> Term:
    return negate(less(b, a))


def both(*conds: Term) -> Term:
    out = TRUE
    for c in conds:
        if c is FALSE or out is FALSE:
            return FALSE
        out = c if out is TRUE else out if c is TRUE or c is out else _mk("and", (out, c))
    return out


def either(*conds: Term) -> Term:
    return negate(both(*(negate(c) for c in conds)))


def terminates(a: Term) -> Term:
    """Whether the decimals of `a` end: `BigDecimal.divide` throws when they do not."""
    if a.op == "const":
        return TRUE if _ends(a.data.denominator) else FALSE
    return _mk("ends", (a,))


def _ends(denominator: int) -> bool:
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    return denominator == 1


# --- the arithmetic of one number, used as the reference


def round_fraction(value: Fraction, scale: int, mode: str) -> Fraction:
    unit = Fraction(10) ** scale
    return Fraction(round_quotient((value * unit).numerator, (value * unit).denominator, mode)) / unit


def round_quotient(n: int, d: int, mode: str) -> int:
    """n / d as a whole number. `d` is positive."""
    if mode == FLOOR:
        return n // d
    if mode == CEILING:
        return -(-n // d)
    if mode == HALF_CEILING:
        return (2 * n + d) // (2 * d)
    size, rest = divmod(abs(n), d)
    if mode == HALF_UP:
        size += 2 * rest >= d
    elif mode == HALF_DOWN:
        size += 2 * rest > d
    elif mode == HALF_EVEN:
        size += 2 * rest > d or (2 * rest == d and size % 2 == 1)
    elif mode == UP:
        size += rest > 0
    elif mode != DOWN:
        raise ValueError(f"unknown rounding mode: {mode}")
    return -size if n < 0 else size


def digits_of(n: int) -> int:
    """How many decimal digits n has. `len(str(n))` stops at 4,300 digits, which a power passes."""
    n = abs(n)
    count = max(n.bit_length() - 1, 0) * 3010299956 // 10**10
    power = 10**count
    while power <= n:
        count, power = count + 1, power * 10
    return max(count, 1)


def round_significant(value: Fraction, digits: int, mode: str) -> Fraction:
    if value == 0 or digits == 0:
        return value
    size = abs(value)
    # exponent e with 10**e <= size < 10**(e + 1)
    exponent = digits_of(size.numerator) - digits_of(size.denominator)
    if size < Fraction(10) ** exponent:
        exponent -= 1
    return round_fraction(value, digits - 1 - exponent, mode)


def to_double(value: Fraction) -> float:
    """The nearest double, ties to even. Python divides whole numbers with one rounding."""
    return value.numerator / value.denominator


def evaluate(term: Term, inputs: Mapping[str, Fraction]) -> Any:
    """The value of a tree, with `Fraction`. Slow and plain: the fast evaluators copy this one."""
    memo: dict[Term, Any] = {}

    def go(t: Term) -> Any:
        if t in memo:
            return memo[t]
        op, args = t.op, t.args
        out: Any
        if op == "const":
            out = t.data
        elif op == "var":
            out = Fraction(inputs[t.data])
        elif op == "true":
            out = True
        elif op == "ite":
            out = go(args[1]) if go(args[0]) else go(args[2])
        elif op == "and":
            out = go(args[0]) and go(args[1])
        elif op == "not":
            out = not go(args[0])
        elif op == "lt":
            out = go(args[0]) < go(args[1])
        elif op == "eq":
            out = go(args[0]) == go(args[1])
        elif op == "ends":
            out = _ends(go(args[0]).denominator)
        elif op == "add":
            out = go(args[0]) + go(args[1])
        elif op == "mul":
            out = go(args[0]) * go(args[1])
        elif op == "div":
            under = go(args[1])
            out = go(args[0]) / under if under else Fraction(0)
        elif op == "pow":
            out = go(args[0]) ** int(go(args[1]))
        elif op == "round":
            out = round_fraction(go(args[0]), *t.data)
        elif op == "sig":
            out = round_significant(go(args[0]), *t.data)
        elif op == "fp":
            out = Fraction(to_double(go(args[0])))
        elif op == "repr":
            out = Fraction(repr(float(go(args[0]))))
        else:
            raise ValueError(f"unknown node: {op}")
        memo[t] = out
        return out

    return go(term)


# --- the inputs


@dataclass(frozen=True)
class Domain:
    """The values a field can hold: `low` to `high`, in steps of 10 ** -scale."""

    low: int
    high: int
    scale: int

    @property
    def size(self) -> int:
        return self.high - self.low + 1

    @property
    def least(self) -> Fraction:
        return Fraction(self.low) / Fraction(10) ** self.scale

    @property
    def most(self) -> Fraction:
        return Fraction(self.high) / Fraction(10) ** self.scale

    def value(self, step: int) -> Fraction:
        return Fraction(step) / Fraction(10) ** self.scale


# --- looking at a tree


def walk(*roots: Term) -> Iterable[Term]:
    """Every node once, children first."""
    seen: set[Term] = set()
    stack: list[tuple[Term, bool]] = [(r, False) for r in reversed(roots)]
    while stack:
        t, ready = stack.pop()
        if ready:
            yield t
        elif t not in seen:
            seen.add(t)
            stack.append((t, True))
            stack.extend((a, False) for a in reversed(t.args))


def variables(*roots: Term) -> list[str]:
    return sorted({t.data for t in walk(*roots) if t.op == "var"})


def decimal_text(value: Fraction) -> str:
    """A rational as a decimal, whole when its decimals end."""
    if not _ends(value.denominator):
        return f"{float(value):.12g}..."
    scale = 0
    while (value * 10**scale).denominator != 1:
        scale += 1
    digits = str(abs(int(value * 10**scale))).rjust(scale + 1, "0")
    sign = "-" if value < 0 else ""
    return sign + (f"{digits[:-scale]}.{digits[-scale:]}" if scale else digits)


def show(t: Term) -> str:
    a = [show(x) for x in t.args]
    match t.op:
        case "const":
            return decimal_text(t.data)
        case "var":
            return str(t.data)
        case "true":
            return "true"
        case "add":
            return f"({a[0]} + {a[1]})"
        case "mul":
            return f"({a[0]} * {a[1]})"
        case "div":
            return f"({a[0]} / {a[1]})"
        case "pow":
            return f"({a[0]} ** {a[1]})"
        case "lt":
            return f"({a[0]} < {a[1]})"
        case "eq":
            return f"({a[0]} = {a[1]})"
        case "and":
            return f"({a[0]} and {a[1]})"
        case "ite":
            return f"(if {a[0]} then {a[1]} else {a[2]})"
        case "round" | "sig":
            return f"{t.op}({a[0]}, {t.data[0]}, {t.data[1]})"
        case "fp":
            return f"double({a[0]})"
        case "repr":
            return f"toString({a[0]})"
        case _:
            return f"{t.op}({', '.join(a)})"
