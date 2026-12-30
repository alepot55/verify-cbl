"""The value of a tree on many inputs: the same numbers as `terms.evaluate`, quicker.

A tree becomes the source of one Python function that works on whole numbers. An exact value is
a triple n / (d * 10**g), where `d` is a piece of source or nothing; a double is a `float`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from decimal import Decimal
from fractions import Fraction
from typing import Any

from verify_cbl.exact import terms as T
from verify_cbl.exact.terms import Term, round_quotient

Inputs = Sequence[int]
"""One whole number for each variable: its value times 10 ** scale."""


def _tens(value: Fraction) -> tuple[int, int, int]:
    """value = n / (d * 10**g), with d as small as possible."""
    n, d, g = value.numerator, value.denominator, 0
    while d % 10 == 0:
        d, g = d // 10, g + 1
    while d % 2 == 0:
        n, d, g = n * 5, d // 2, g + 1
    while d % 5 == 0:
        n, d, g = n * 2, d // 5, g + 1
    return n, d, g


def _of_text(x: float) -> tuple[int, int]:
    return Decimal(repr(x)).as_integer_ratio()


def _sig(n: int, d: int, digits: int, mode: str) -> tuple[int, int]:
    return T.round_significant(Fraction(n, d), digits, mode).as_integer_ratio()


def _ratio(a: int, b: int, c: int, e: int) -> tuple[int, int]:
    """(a / b) / (c / e), with a positive denominator, and 0 over zero."""
    if c == 0:
        return 0, 1
    n, d = a * e, b * c
    return (-n, -d) if d < 0 else (n, d)


_ROUND = {
    T.DOWN: "({n} // {d} if {n} >= 0 else -(-{n} // {d}))",
    T.FLOOR: "({n} // {d})",
    T.CEILING: "(-(-{n} // {d}))",
    T.HALF_CEILING: "((2 * {n} + {d}) // (2 * {d}))",
    T.HALF_UP: "((2 * {n} + {d}) // (2 * {d}) if {n} >= 0 else -((-2 * {n} + {d}) // (2 * {d})))",
}


def compile_terms(roots: Sequence[Term], names: Sequence[str], scales: Sequence[int]) -> Callable[
    [Inputs], tuple[Any, ...]
]:
    """A function from the inputs to the value of each root: a `Fraction` pair or a truth value.

    A number comes back as `(numerator, denominator)` in lowest terms.
    """
    lines: list[str] = []
    made: dict[Term, tuple[Any, ...]] = {}
    count = 0

    def new(source: str) -> str:
        nonlocal count
        count += 1
        lines.append(f"    v{count} = {source}")
        return f"v{count}"

    def pair(source: str) -> tuple[str, str]:
        nonlocal count
        count += 2
        lines.append(f"    v{count - 1}, v{count} = {source}")
        return f"v{count - 1}", f"v{count}"

    def exact(node: tuple[Any, ...]) -> tuple[str, str | None, int]:
        if node[0] == "f":
            n, d = pair(f"{node[1]}.as_integer_ratio()")
            return n, d, 0
        return node[1], node[2], node[3]

    def over(d: str | None, g: int) -> str:
        """The whole denominator as source."""
        tens = str(10**g)
        return tens if d is None else d if g == 0 else f"{d} * {tens}"

    def same_tens(n: str, g: int, top: int) -> str:
        return n if g == top else f"{n} * {10 ** (top - g)}"

    for t in T.walk(*roots):
        op, a = t.op, [made[x] for x in t.args]
        out: tuple[Any, ...]
        if op == "const":
            n, d, g = _tens(t.data)
            out = ("i", f"({n})", None if d == 1 else str(d), g)
        elif op == "var":
            at = list(names).index(t.data)
            out = ("i", f"x[{at}]", None, scales[at])
        elif op == "true":
            out = ("b", "True")
        elif op == "not":
            out = ("b", new(f"not {a[0][1]}"))
        elif op == "and":
            out = ("b", new(f"{a[0][1]} and {a[1][1]}"))
        elif op in ("lt", "eq"):
            (n1, d1, g1), (n2, d2, g2) = exact(a[0]), exact(a[1])
            top = max(g1, g2)
            left = same_tens(n1, g1, top) + (f" * {d2}" if d2 else "")
            right = same_tens(n2, g2, top) + (f" * {d1}" if d1 else "")
            out = ("b", new(f"{left} {'<' if op == 'lt' else '=='} {right}"))
        elif op == "ends":
            n, d, g = exact(a[0])
            out = ("b", new(f"_ends(Fraction({n}, {d}).denominator)" if d else "True"))
        elif op == "add":
            (n1, d1, g1), (n2, d2, g2) = exact(a[0]), exact(a[1])
            top = max(g1, g2)
            left = same_tens(n1, g1, top) + (f" * {d2}" if d2 and d2 != d1 else "")
            right = same_tens(n2, g2, top) + (f" * {d1}" if d1 and d2 != d1 else "")
            under = d1 if d1 == d2 else new(f"{d1} * {d2}") if d1 and d2 else d1 or d2
            out = ("i", new(f"{left} + {right}"), under, top)
        elif op == "mul":
            (n1, d1, g1), (n2, d2, g2) = exact(a[0]), exact(a[1])
            under = new(f"{d1} * {d2}") if d1 and d2 else d1 or d2
            out = ("i", new(f"{n1} * {n2}"), under, g1 + g2)
        elif op == "div":
            (n1, d1, g1), (n2, d2, g2) = exact(a[0]), exact(a[1])
            up, low = max(g2 - g1, 0), max(g1 - g2, 0)
            n, d = pair(f"_ratio({n1} * {10**up}, {d1 or 1}, {n2} * {10**low}, {d2 or 1})")
            out = ("i", n, d, 0)
        elif op == "pow":
            (n1, d1, g1), (n2, _, _) = exact(a[0]), exact(a[1])
            under = f"({over(d1, g1)}) ** {n2}"
            out = ("i", new(f"{n1} ** {n2}"), new(under) if d1 or g1 else None, 0)
        elif op == "round":
            n, d, g = exact(a[0])
            scale, mode = t.data
            if d is None and g <= scale:
                out = ("i", n, None, g)
            else:
                n = new(same_tens(n, g, max(g, scale)))
                d = over(d, max(g - scale, 0))
                d = new(d) if not d.isdigit() else d
                source = _ROUND.get(mode)
                body = source.format(n=n, d=d) if source else f"_round({n}, {d}, {mode!r})"
                out = ("i", new(body), None, scale)
                if scale < 0:
                    out = ("i", new(f"{out[1]} * {10**-scale}"), None, 0)
        elif op == "sig":
            n, d, g = exact(a[0])
            out = ("i", *pair(f"_sig({n}, {over(d, g)}, {t.data[0]}, {t.data[1]!r})"), 0)
        elif op == "fp":
            n, d, g = exact(a[0])
            inner = t.args[0]
            two = [made[x] for x in inner.args]
            floats = [_float_of(x, y) for x, y in zip(inner.args, two, strict=True)]
            if inner.op in ("add", "mul", "div") and None not in floats:
                sign = {"add": "+", "mul": "*", "div": "/"}[inner.op]
                quotient = f"{floats[0]} {sign} {floats[1]}"
                if inner.op == "div":
                    quotient = f"({quotient} if {floats[1]} else 0.0)"
                out = ("f", new(quotient))
            elif a[0][0] == "f":
                out = a[0]
            else:
                out = ("f", new(f"{n} / ({over(d, g)})"))
        elif op == "repr":
            source = a[0][1] if a[0][0] == "f" else new(f"{exact(a[0])[0]} / ({over(*exact(a[0])[1:])})")
            out = ("i", *pair(f"_of_text({source})"), 0)
        elif op == "ite":
            if a[1][0] == a[2][0] == "f":
                out = ("f", new(f"{a[1][1]} if {a[0][1]} else {a[2][1]}"))
            else:
                (n1, d1, g1), (n2, d2, g2) = exact(a[1]), exact(a[2])
                top = max(g1, g2)
                first, second = same_tens(n1, g1, top), same_tens(n2, g2, top)
                if d1 == d2:
                    out = ("i", new(f"{first} if {a[0][1]} else {second}"), d1, top)
                else:
                    picked = pair(f"({first}, {d1 or 1}) if {a[0][1]} else ({second}, {d2 or 1})")
                    out = ("i", *picked, top)
        else:
            raise ValueError(f"unknown node: {op}")
        made[t] = out

    results = []
    for r in roots:
        node = made[r]
        if node[0] == "b":
            results.append(node[1])
        elif node[0] == "f":
            results.append(f"{node[1]}.as_integer_ratio()")
        else:
            results.append(f"_low({node[1]}, {over(node[2], node[3])})")
    source = "\n".join(["def run(x):", *lines, f"    return ({', '.join(results)},)"])
    space = {
        "_of_text": _of_text, "_sig": _sig, "_ratio": _ratio, "_round": round_quotient,
        "_ends": T._ends, "_low": _low, "Fraction": Fraction,
    }  # fmt: skip
    exec(compile(source, "<formula>", "exec"), space)  # noqa: S102 - built here, from numbers only
    run: Callable[[Inputs], tuple[Any, ...]] = space["run"]
    return run


def _low(n: int, d: int) -> tuple[int, int]:
    return Fraction(n, d).as_integer_ratio()


def _float_of(t: Term, node: tuple[Any, ...]) -> str | None:
    """The source of a node as a `float`, when that loses nothing."""
    if node[0] == "f":
        return str(node[1])
    if t.op == "const":
        near = T.to_double(t.data)
        return repr(near) if Fraction(near) == t.data else None
    return None
