"""Tries every input, many at a time, with numpy.

Whole numbers of 64 bits and IEEE doubles are enough for most formulas: a formula where a value
could go past them is refused with `TooWide`, never computed wrong.
"""

from __future__ import annotations

from fractions import Fraction
from itertools import product
from typing import Any

import numpy as np

from verify_cbl.exact import terms as T
from verify_cbl.exact.algebra import Algebra
from verify_cbl.exact.fast import compile_terms
from verify_cbl.exact.terms import Term

_TOP = 2**62
_CHUNK = 1 << 18


class TooWide(Exception):
    """A value may not fit in 64 bits."""


class _Exact:
    """n / d, with the largest size of each."""

    __slots__ = ("n", "d", "top", "low")

    def __init__(self, n: Any, d: Any, top: int, low: int) -> None:
        if top >= _TOP or low >= _TOP:
            raise TooWide
        self.n, self.d, self.top, self.low = n, d, top, low


class _Float:
    __slots__ = ("x",)

    def __init__(self, x: Any) -> None:
        self.x = x


class _Once:
    """One operation on two doubles, rounded once. Only `fp` may look at it."""

    __slots__ = ("x",)

    def __init__(self, op: str, x: Any, y: Any) -> None:
        self.x = x + y if op == "add" else x * y if op == "mul" else np.where(y == 0, 0.0, x / y)


def _as_float(v: _Exact | _Float) -> Any:
    """The nearest double: one division of two numbers that are doubles rounds once."""
    if isinstance(v, _Float):
        return v.x
    if v.top > 2**53 or v.low > 2**53:
        raise TooWide
    return np.asarray(v.n, dtype=np.float64) / np.asarray(v.d, dtype=np.float64)


def _is_float(t: Term, v: _Exact | _Float) -> Any | None:
    """The value as a double when it is one."""
    if isinstance(v, _Float):
        return v.x
    if t.op == "const" and Fraction(T.to_double(t.data)) == t.data:
        return np.float64(T.to_double(t.data))
    if isinstance(v.d, int) and v.d == 1 and v.top <= 2**53:
        return np.asarray(v.n, dtype=np.float64)
    return None


class Sweep:
    """Finds the inputs where a condition is false."""

    def __init__(self, goal: Term, algebra: Algebra) -> None:
        self.goal, self.algebra = goal, algebra
        self.names = T.variables(goal)

    @property
    def count(self) -> int:
        out = 1
        for name in self.names:
            d = self.algebra.domains[name]
            out *= d.high - d.low + 1
        return out

    def run(self) -> dict[str, int] | None:
        """The first input that fails, in steps of each field. `None` when there is none."""
        sizes = [self.algebra.domains[n].high - self.algebra.domains[n].low + 1 for n in self.names]
        with np.errstate(all="ignore"):
            for start in range(0, self.count, _CHUNK):
                at = np.arange(start, min(start + _CHUNK, self.count), dtype=np.int64)
                inputs: dict[str, Any] = {}
                for name, size in zip(self.names, sizes, strict=True):
                    inputs[name] = at % size + self.algebra.domains[name].low
                    at = at // size
                good = np.broadcast_to(self._evaluate(inputs), at.shape)
                if not good.all():
                    where = int(np.argmin(good))
                    return {n: int(v[where]) for n, v in inputs.items()}
        return None

    def run_slowly(self) -> dict[str, int] | None:
        """The same, one input at a time and with numbers of any size."""
        domains = [self.algebra.domains[n] for n in self.names]
        good = compile_terms((self.goal,), self.names, [d.scale for d in domains])
        for steps in product(*(range(d.low, d.high + 1) for d in domains)):
            if not good(steps)[0]:
                return dict(zip(self.names, steps, strict=True))
        return None

    def _evaluate(self, inputs: dict[str, Any]) -> Any:
        made: dict[Term, Any] = {}
        for t in T.walk(self.goal):
            made[t] = self._node(t, [made[a] for a in t.args], inputs)
        return made[self.goal]

    def _node(self, t: Term, a: list[Any], inputs: dict[str, Any]) -> Any:
        op = t.op
        if op == "const":
            n, d = t.data.numerator, t.data.denominator
            if abs(n) >= _TOP or d >= _TOP:
                near = T.to_double(t.data)
                if Fraction(near) == t.data:
                    return _Float(np.float64(near))
                raise TooWide
            return _Exact(n, d, abs(n), d)
        if op == "var":
            d = self.algebra.domains[t.data]
            return _Exact(inputs[t.data], 10**d.scale, max(abs(d.low), abs(d.high)), 10**d.scale)
        if op == "true":
            return np.True_
        if op != "fp" and any(isinstance(x, _Once) for x in a):
            raise TooWide
        if op == "not":
            return ~a[0]
        if op == "and":
            return a[0] & a[1]
        if op in ("lt", "eq"):
            if isinstance(a[0], _Float) or isinstance(a[1], _Float):
                x, y = (_is_float(s, v) for s, v in zip(t.args, a, strict=True))
                if x is None or y is None:
                    raise TooWide
            else:
                _Exact(0, 1, a[0].top * a[1].low, a[1].top * a[0].low)
                x, y = a[0].n * a[1].d, a[1].n * a[0].d
            return x < y if op == "lt" else x == y
        if op == "fp":
            return _Float(a[0].x if isinstance(a[0], _Once) else _as_float(a[0]))
        if op == "ite":
            if isinstance(a[1], _Float) or isinstance(a[2], _Float):
                x, y = (_is_float(s, v) for s, v in zip(t.args[1:], a[1:], strict=True))
                if x is None or y is None:
                    raise TooWide
                return _Float(np.where(a[0], x, y))
            return _Exact(
                np.where(a[0], a[1].n, a[2].n), np.where(a[0], a[1].d, a[2].d),
                max(a[1].top, a[2].top), max(a[1].low, a[2].low),
            )  # fmt: skip
        if op == "round":
            return self._round(a[0], *t.data)
        if op == "pow" and t.args[1].op == "const" and isinstance(a[0], _Exact):
            k = int(t.args[1].data)
            _Exact(0, 1, a[0].top**k, a[0].low**k)
            return _Exact(a[0].n ** k, a[0].d ** k, a[0].top**k, a[0].low**k)
        if op not in ("add", "mul", "div"):
            raise TooWide
        if any(isinstance(x, _Float) for x in a):
            x, y = (_is_float(s, v) for s, v in zip(t.args, a, strict=True))
            if x is None or y is None:
                raise TooWide
            return _Once(op, x, y)
        if op == "add":
            top = a[0].top * a[1].low + a[1].top * a[0].low
            if isinstance(a[0].d, int) and isinstance(a[1].d, int) and a[0].d == a[1].d:
                return _Exact(a[0].n + a[1].n, a[0].d, a[0].top + a[1].top, a[0].d)
            _Exact(0, 1, top, a[0].low * a[1].low)
            return _Exact(a[0].n * a[1].d + a[1].n * a[0].d, a[0].d * a[1].d, top, a[0].low * a[1].low)
        if op == "mul":
            _Exact(0, 1, a[0].top * a[1].top, a[0].low * a[1].low)
            return _Exact(
                a[0].n * a[1].n, a[0].d * a[1].d, a[0].top * a[1].top, a[0].low * a[1].low
            )
        if op == "div":
            _Exact(0, 1, a[0].top * a[1].low, a[0].low * a[1].top)
            n, d = a[0].n * a[1].d, a[0].d * a[1].n
            n, d = np.where(d < 0, -n, n), np.abs(d)
            return _Exact(
                np.where(d == 0, 0, n), np.where(d == 0, 1, d),
                a[0].top * a[1].low, max(a[0].low * a[1].top, 1),
            )  # fmt: skip
        raise TooWide

    def _round(self, v: Any, scale: int, mode: str) -> _Exact:
        if isinstance(v, _Float):
            if scale != 0:
                raise TooWide
            return self._round_float(v.x, mode)
        ten = 10 ** abs(scale)
        n, d, top, low = v.n, v.d, v.top, v.low
        if scale > 0:
            _Exact(0, 1, top * ten, 1)
            n, top = n * ten, top * ten
        elif scale < 0:
            _Exact(0, 1, 1, low * ten)
            d, low = d * ten, low * ten
        _Exact(0, 1, 2 * top + low, 2 * low)
        size = np.abs(n)
        whole, rest = size // d, size % d
        negative = n < 0
        up = _goes_up(mode, 2 * rest - d, rest > 0, whole, negative)
        whole = whole + up
        out = np.where(negative, -whole, whole)
        if scale >= 0:
            return _Exact(out, ten, top + 1, ten)
        return _Exact(out * ten, 1, (top + 1) * ten, 1)

    @staticmethod
    def _round_float(x: Any, mode: str) -> _Exact:
        size = np.abs(x)
        if not np.all(size < 2**52):
            raise TooWide
        floor = np.floor(size)
        rest = size - floor  # exact, as is every step here
        whole = floor.astype(np.int64)
        up = _goes_up(mode, rest - 0.5, rest > 0, whole, x < 0)
        whole = whole + up
        return _Exact(np.where(x < 0, -whole, whole), 1, 2**52, 1)


def _goes_up(mode: str, half: Any, some: Any, whole: Any, negative: Any) -> Any:
    """Whether the size grows by one. `half` is 0 on the tie and positive past it."""
    if mode == T.DOWN:
        return np.zeros_like(some)
    if mode == T.UP:
        return some
    if mode == T.FLOOR:
        return some & negative
    if mode == T.CEILING:
        return some & ~negative
    if mode == T.HALF_UP:
        return half >= 0
    if mode == T.HALF_DOWN:
        return half > 0
    if mode == T.HALF_CEILING:
        return np.where(negative, half > 0, half >= 0)
    return (half > 0) | ((half == 0) & (whole % 2 == 1))
