"""Brings a formula to one written form, so that two formulas that are always equal look the same.

A number becomes a quotient of two polynomials with exact coefficients. What is not a polynomial
(a rounding, a nearest double, an `ite`) is an *atom*, a letter of the polynomials.

The point of this file is `_erase`. COBOL cuts a quotient after 38 decimals and Java after 20, or
rounds every step to a double: these small errors are not zero, but they matter only when the
exact result sits on the line between two cents. When the distance from that line is always larger
than the error, or is zero only where there is no error, the small rounding can be taken away.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fractions import Fraction
from math import gcd, lcm

from verify_cbl.exact import terms as T
from verify_cbl.exact.terms import Domain, Term

Mono = tuple[tuple[Term, int], ...]
Poly = dict[Mono, Fraction]

_BIG = 400
_HALF = Fraction(1, 2)
_ULP = Fraction(1, 2**53)


class TooBig(Exception):
    """The formula grows past what is worth writing out."""


@dataclass(frozen=True)
class Range:
    low: Fraction
    high: Fraction
    unit: Fraction | None
    """The value is always a whole number of times this. `None` when there is no such number."""

    @property
    def size(self) -> Fraction:
        return max(abs(self.low), abs(self.high))

    def meet(self, other: Range) -> Range:
        units = [u for u in (self.unit, other.unit) if u is not None]
        low, high = max(self.low, other.low), min(self.high, other.high)
        if low > high:  # an input that cannot be: any range is right
            low = high = self.low
        return Range(low, high, max(units) if units else None)


def common(*units: Fraction | None) -> Fraction | None:
    """The largest number that divides them all."""
    out = Fraction(0)
    for u in units:
        if u is None:
            return None
        if u:
            bottom = lcm(out.denominator, u.denominator)
            out = Fraction(gcd(int(out * bottom), int(u * bottom)), bottom)
    return out


class Algebra:
    """Works on one set of inputs. `child` makes another one, on a part of them."""

    def __init__(
        self, domains: Mapping[str, Domain], order: dict[Term, int] | None = None
    ) -> None:
        self.domains = dict(domains)
        self.order: dict[Term, int] = {} if order is None else order
        self.truth: dict[Term, bool] = {}
        self.nonzero: set[Term] = set()
        self._forget()

    def _forget(self) -> None:
        self._norm: dict[Term, Term] = {}
        self._rat: dict[Term, tuple[Poly, Poly]] = {}
        self._cond: dict[Term, Term] = {}
        self._range: dict[Term, Range] = {}
        self._rounds: dict[str, list[Term]] = {}

    def child(self, cond: Term, value: bool) -> Algebra:
        out = Algebra(self.domains, self.order)
        out.truth, out.nonzero = dict(self.truth), set(self.nonzero)
        out.suppose(cond, value)
        return out

    # what is taken for granted

    def suppose(self, cond: Term, value: bool) -> None:
        """Look only at the inputs where `cond` has this value."""
        cond = self.cond(cond)
        while cond.op == "not":
            cond, value = cond.args[0], not value
        if cond is T.TRUE:
            return
        if cond.op == "and" and value:
            for part in cond.args:
                self.suppose(part, True)
            return
        self.truth[cond] = value
        if cond.op == "eq":
            if not value:
                self._not_zero(cond.args[0])
            self._pin(cond.args[0], value)
        if cond.op == "lt":
            if value:
                self._not_zero(cond.args[1])
            self._narrow(cond.args[1], value)
        self._forget()

    def _not_zero(self, t: Term) -> None:
        self.nonzero.add(t)
        num, _ = self._as_rat(t)
        for part in self._factors(num):
            self.nonzero.add(part)

    def _factors(self, p: Poly) -> list[Term]:
        """Letters found in every piece: if the sum is not 0, none of them is 0."""
        shared = set.intersection(*({a for a, _ in m} for m in p)) if p else set()
        return list(shared)

    def _narrow(self, d: Term, positive: bool) -> None:
        """0 < c * x + k, or its contrary, says where x is."""
        found = self._edge(d)
        if found is None:
            return
        name, edge, rising = found
        old = self.domains[name]
        above = rising == positive  # x is above the edge
        low, high = old.low, old.high
        if above:
            first = edge.__floor__() + 1 if positive else edge.__ceil__()
            low = max(low, first)
        else:
            last = edge.__ceil__() - 1 if positive else edge.__floor__()
            high = min(high, last)
        if low <= high:
            self.domains[name] = Domain(low, high, old.scale)

    def _edge(self, d: Term) -> tuple[str, Fraction, bool] | None:
        """The input x where c * x + k is 0, in steps of its field, and whether c is positive."""
        num, den = self._as_rat(d)
        rest = {m: c for m, c in num.items() if m}
        if den != {(): Fraction(1)} or len(rest) != 1:
            return None
        ((mono, c),) = rest.items()
        if len(mono) != 1 or mono[0][1] != 1 or mono[0][0].op != "var":
            return None
        name = mono[0][0].data
        scale = self.domains[name].scale
        return name, -num.get((), Fraction(0)) / c * Fraction(10) ** scale, c > 0

    def _pin(self, d: Term, zero: bool) -> None:
        """c * x + k is 0, or is not."""
        found = self._edge(d)
        if found is None or found[1].denominator != 1:
            return
        name, at = found[0], int(found[1])
        old = self.domains[name]
        if zero and old.low <= at <= old.high:
            self.domains[name] = Domain(at, at, old.scale)
        elif not zero and old.low < old.high and at in (old.low, old.high):
            low, high = old.low + (at == old.low), old.high - (at == old.high)
            self.domains[name] = Domain(low, high, old.scale)

    # polynomials

    def _place(self, atom: Term) -> int:
        return self.order.setdefault(atom, len(self.order))

    def _times(self, p: Poly, q: Poly) -> Poly:
        if len(p) * len(q) > _BIG * 4:
            raise TooBig
        out: Poly = {}
        for m1, c1 in p.items():
            for m2, c2 in q.items():
                powers = dict(m1)
                for atom, n in m2:
                    powers[atom] = powers.get(atom, 0) + n
                mono = tuple(sorted(powers.items(), key=lambda x: self._place(x[0])))
                total = out.get(mono, Fraction(0)) + c1 * c2
                if total:
                    out[mono] = total
                else:
                    out.pop(mono, None)
        if len(out) > _BIG:
            raise TooBig
        return out

    @staticmethod
    def _plus(p: Poly, q: Poly, sign: int = 1) -> Poly:
        out = dict(p)
        for m, c in q.items():
            total = out.get(m, Fraction(0)) + sign * c
            if total:
                out[m] = total
            else:
                out.pop(m, None)
        return out

    def _atom(self, t: Term) -> tuple[Poly, Poly]:
        self._place(t)
        return {((t, 1),): Fraction(1)}, {(): Fraction(1)}

    def _lead(self, p: Poly) -> Mono:
        return min(p, key=lambda m: ([(-n, self._place(a)) for a, n in m] == [], self._key(m)))

    def _key(self, m: Mono) -> tuple[int, ...]:
        return tuple(x for a, n in m for x in (self._place(a), -n))

    def _reduce(self, num: Poly, den: Poly) -> tuple[Poly, Poly]:
        """The same quotient, smaller. `den` is known not to be 0."""
        one: Poly = {(): Fraction(1)}
        if not num:
            return {}, one
        shared: dict[Term, int] | None = None
        for m in (*num, *den):
            here = dict(m)
            shared = here if shared is None else {
                a: min(n, here[a]) for a, n in shared.items() if a in here
            }
            if not shared:
                break
        if shared:
            def less(m: Mono) -> Mono:
                left = ((a, n - shared.get(a, 0)) for a, n in m)
                return tuple((a, n) for a, n in left if n)

            num = {less(m): c for m, c in num.items()}
            den = {less(m): c for m, c in den.items()}
        lead = self._lead(den)
        if num.keys() == den.keys():
            k = num[lead] / den[lead]
            if all(c == k * den[m] for m, c in num.items()):
                return {(): k}, one
        unit = common(*den.values())
        assert unit
        k = unit if den[lead] > 0 else -unit
        return {m: c / k for m, c in num.items()}, {m: c / k for m, c in den.items()}

    def _as_rat(self, t: Term) -> tuple[Poly, Poly]:
        """The quotient of a term already in its written form."""
        found = self._rat.get(t)
        if found is not None:
            return found
        op, a = t.op, t.args
        if op == "const":
            out: tuple[Poly, Poly] = ({(): t.data} if t.data else {}, {(): Fraction(1)})
        elif op == "add":
            (n1, d1), (n2, d2) = self._as_rat(a[0]), self._as_rat(a[1])
            if d1 == d2:
                out = self._plus(n1, n2), d1
            else:
                out = self._plus(self._times(n1, d2), self._times(n2, d1)), self._times(d1, d2)
            out = self._reduce(*out)
        elif op == "mul":
            (n1, d1), (n2, d2) = self._as_rat(a[0]), self._as_rat(a[1])
            out = self._reduce(self._times(n1, n2), self._times(d1, d2))
        elif op == "div" and self._never_zero(a[1]):
            (n1, d1), (n2, d2) = self._as_rat(a[0]), self._as_rat(a[1])
            out = self._reduce(self._times(n1, d2), self._times(d1, n2))
        elif op == "pow" and a[1].op == "const" and 0 <= a[1].data <= 8:
            base = self._as_rat(a[0])
            out = {(): Fraction(1)}, {(): Fraction(1)}
            for _ in range(int(a[1].data)):
                out = self._times(out[0], base[0]), self._times(out[1], base[1])
        else:
            out = self._atom(t)
        self._rat[t] = out
        return out

    def _never_zero(self, t: Term) -> bool:
        if t.op == "const":
            return bool(t.data != 0)
        if t in self.nonzero:
            return True
        r = self.range(t)
        if r.low > 0 or r.high < 0:
            return True
        num, _ = self._as_rat(t)
        if len(num) == 1:  # a product is 0 only if one of its letters is
            ((mono, _),) = num.items()
            return all(a in self.nonzero or self._away(a) for a, _ in mono)
        return False

    def _away(self, atom: Term) -> bool:
        r = self.range(atom)
        return r.low > 0 or r.high < 0

    def _sum(self, p: Poly) -> Term:
        out = T.ZERO
        for mono in sorted(p, key=self._key):
            piece = T.const(p[mono])
            for atom, n in mono:
                piece = T.mul(piece, atom if n == 1 else T.power(atom, T.const(n)))
            out = T.add(out, piece)
        return out

    def _write(self, rat: tuple[Poly, Poly]) -> Term:
        num, den = rat
        top = self._sum(num)
        if den == {(): Fraction(1)}:
            out = top
        else:
            bottom = self._sum(den)
            self.nonzero.add(bottom)
            out = T.div(top, bottom)
        self._rat.setdefault(out, rat)
        return out

    # where a value can be

    def range(self, t: Term) -> Range:
        found = self._range.get(t)
        if found is None:
            found = self._range[t] = self._find_range(t)
        return found

    def _find_range(self, t: Term) -> Range:
        op = t.op
        if op == "const":
            return Range(t.data, t.data, abs(t.data) or Fraction(1))
        if op == "var":
            d = self.domains[t.data]
            return Range(d.least, d.most, Fraction(1, 10**d.scale))
        if op == "ite":
            a, b = self.range(t.args[1]), self.range(t.args[2])
            low, high = min(a.low, b.low), max(a.high, b.high)
            c = t.args[0]
            if c.op == "lt" and c.args[0] is T.ZERO and c.args[1] is t.args[1]:
                low = max(low, min(Fraction(0), b.low))  # x when x > 0
            return Range(low, high, common(a.unit, b.unit))
        r = [self.range(a) for a in t.args]
        if op == "add":
            return Range(r[0].low + r[1].low, r[0].high + r[1].high, common(r[0].unit, r[1].unit))
        if op == "mul":
            ends = [x * y for x in (r[0].low, r[0].high) for y in (r[1].low, r[1].high)]
            unit = r[0].unit * r[1].unit if r[0].unit and r[1].unit else None
            return Range(min(ends), max(ends), unit)
        if op == "div":
            return self._range_div(t.args[1], r[0], r[1])
        if op == "pow":
            return self._range_pow(r[0], r[1])
        if op == "round":
            scale, mode = t.data
            unit = Fraction(1, 10**scale) if scale >= 0 else Fraction(10**-scale)
            return Range(
                T.round_fraction(r[0].low, scale, mode), T.round_fraction(r[0].high, scale, mode), unit
            )
        if op == "sig":
            digits, mode = t.data
            return Range(
                T.round_significant(r[0].low, digits, mode),
                T.round_significant(r[0].high, digits, mode),
                None,
            )
        if op == "fp":
            try:
                low, high = (Fraction(T.to_double(x)) for x in (r[0].low, r[0].high))
            except OverflowError as e:
                raise TooBig from e
            return Range(low, high, None)
        if op == "repr":
            slack = 1 + 2 * _ULP
            low, high = r[0].low, r[0].high
            return Range(
                low / slack if low > 0 else low * slack, high * slack if high > 0 else high / slack, None
            )
        raise TooBig

    def _range_div(self, divisor: Term, a: Range, b: Range) -> Range:
        if b.low > 0 or b.high < 0:
            ends = [x / y for x in (a.low, a.high) for y in (b.low, b.high)]
            return Range(min(ends), max(ends), None)
        if b.unit is None:
            raise TooBig
        most = a.size / b.unit
        same = (a.low >= 0 and b.low >= 0) or (a.high <= 0 and b.high <= 0)
        other = (a.low >= 0 and b.high <= 0) or (a.high <= 0 and b.low >= 0)
        return Range(Fraction(0) if same else -most, Fraction(0) if other else most, None)

    @staticmethod
    def _range_pow(a: Range, n: Range) -> Range:
        if n.low < 0:
            raise TooBig
        top = max(T.digits_of(a.size.numerator), T.digits_of(a.low.denominator), 1) * int(n.high)
        if top > 4000:
            # Too long to write down: a power of ten that is surely above.
            longest = T.digits_of(int(a.size) + 1) * int(n.high)
            if longest > 40_000:
                raise TooBig
            high = Fraction(10**longest)
            low = Fraction(1) if a.low >= 1 else Fraction(0) if a.low >= 0 else -high
            fine = a.unit is not None and a.unit.numerator == 1 and top <= 40_000
            return Range(low, high, a.unit ** int(n.high) if fine and a.unit else None)
        times = {int(n.low), int(n.high)}
        ends = [x**k for x in (a.low, a.high) for k in times]
        if a.low < 0:
            ends += [-(a.size**k) for k in times] + [a.size**k for k in times] + [Fraction(0)]
        if n.low == 0:
            ends.append(Fraction(1))
        unit = a.unit ** int(n.high) if a.unit and n.low == n.high else None
        if a.unit and unit is None and a.unit.numerator == 1:
            unit = a.unit ** int(n.high)
        return Range(min(ends), max(ends), unit)

    # numbers

    def number(self, t: Term) -> Term:
        """The written form of a number."""
        for node in T.walk(t):  # children first, so that the depth of a tree does not matter
            if node.op in _NUMBERS and node not in self._norm:
                made = self._number(node)
                self._norm[node] = made
                self._norm.setdefault(made, made)
        return self._norm[t]

    def _number(self, t: Term) -> Term:
        op = t.op
        if op in ("const", "var"):
            return t
        if op == "ite":
            c = self.cond(t.args[0])
            a, b = self._norm[t.args[1]], self._norm[t.args[2]]
            return self._choice(c, a, b)
        a = [self._norm[x] for x in t.args]
        if op in ("add", "mul", "div", "pow"):
            same = {"add": T.add, "mul": T.mul, "div": T.div, "pow": T.power}[op](*a)
            if op == "div" and a[1] is T.ZERO:
                return T.ZERO
            if op == "pow" and a[1].op != "const" and a[0].op == "const" and a[0].data in (0, 1):
                return T.ONE if a[0].data == 1 else same
            made = self._write(self._as_rat(same))
            if made is not same and same.op not in ("const", "var"):
                self._range[made] = self._find_range(same).meet(self.range(made))
            return made
        if op == "round":
            return self._round(a[0], *t.data)
        if op == "sig":
            r = self.range(a[0])
            digits, mode = t.data
            if r.unit is not None and digits:
                unit = _tens_unit(r.unit)
                if unit is not None and r.size < unit * 10**digits:
                    return a[0]  # it has no more digits than that
            return T.significant(a[0], digits, mode)
        if op == "fp":
            return self._double(a[0])
        if op == "repr":
            if a[0].op == "fp" and self._short(a[0].args[0]):
                return a[0].args[0]
            if a[0].op == "ite":
                c, x, y = a[0].args
                return self._choice(c, self.number(T.shortest(x)), self.number(T.shortest(y)))
            r = self.range(a[0])
            if r.unit is not None and r.unit.denominator == 1 and r.size < 2**53:
                return a[0]
            return T.shortest(a[0])
        raise TooBig

    def _choice(self, c: Term, a: Term, b: Term) -> Term:
        if c.op == "not":
            c, a, b = c.args[0], b, a
        return T.ite(c, a, b)

    def _double(self, a: Term) -> Term:
        r = self.range(a)
        if r.unit is not None and _power_of_two(r.unit.denominator) and r.size <= r.unit * 2**53:
            return a
        if a.op == "ite":
            return T.ite(a.args[0], self._double(a.args[1]), self._double(a.args[2]))
        return T.double(a)

    def _short(self, a: Term) -> bool:
        """At most 15 digits: no two of these numbers share a double."""
        r = self.range(a)
        unit = _tens_unit(r.unit) if r.unit is not None else None
        return unit is not None and r.size < unit * 10**15

    # roundings

    def _round(self, a: Term, scale: int, mode: str) -> Term:
        ten = Fraction(10) ** scale
        inner = self._write(self._scaled(a, ten))
        if inner is not a:
            old = self.range(a)
            unit = old.unit * ten if old.unit is not None else None
            self._range[inner] = Range(old.low * ten, old.high * ten, unit).meet(self.range(inner))
        return self._write(self._scaled(self._whole(inner, mode), 1 / ten))

    def _scaled(self, a: Term, k: Fraction) -> tuple[Poly, Poly]:
        num, den = self._as_rat(a)
        return ({m: c * k for m, c in num.items()}, den) if k else ({}, {(): Fraction(1)})

    def _whole(self, a: Term, mode: str) -> Term:
        """`a` rounded to a whole number."""
        if a.op == "const":
            return T.rounded(a, 0, mode)
        r = self.range(a)
        if r.unit is not None and r.unit.denominator == 1:
            return a
        first, last = (T.round_fraction(x, 0, mode) for x in (r.low, r.high))
        if first == last:
            return T.const(first)
        if r.low >= 0:
            mode = {T.FLOOR: T.DOWN, T.CEILING: T.UP, T.HALF_CEILING: T.HALF_UP}.get(mode, mode)
        elif r.high <= 0:
            mode = {T.FLOOR: T.UP, T.CEILING: T.DOWN, T.HALF_CEILING: T.HALF_DOWN}.get(mode, mode)
        num, den = self._as_rat(a)
        if mode != T.HALF_CEILING and num[self._lead(num)] < 0:
            turned = self._write(({m: -c for m, c in num.items()}, den))
            self._range[turned] = Range(-r.high, -r.low, r.unit).meet(self.range(turned))
            flip = {T.FLOOR: T.CEILING, T.CEILING: T.FLOOR}.get(mode, mode)
            return self._write(self._scaled(self._whole(turned, flip), Fraction(-1)))
        easier = self._compose(num, den, mode) or self._erase(a, mode)
        if easier is not None and easier is not a:
            self._range[easier] = self.range(easier)
            return self._whole(easier, mode)
        if mode in T.HALVES and mode != T.HALF_UP and self._never_on(num, den, _HALF):
            mode = T.HALF_UP
        for other in self._rounds.get(mode, ()):
            n2, d2 = self._as_rat(other.args[0])
            if self._times(num, d2) == self._times(n2, den):
                return other
        made = T.rounded(a, 0, mode)
        self._rounds.setdefault(mode, []).append(made)
        return made

    def _compose(self, num: Poly, den: Poly, mode: str) -> Term | None:
        """A number cut at more decimals and then rounded at fewer, when one rounding is enough."""
        if len(num) != 1 or den != {(): Fraction(1)}:
            return None
        ((mono, c),) = num.items()
        if len(mono) != 1 or mono[0][1] != 1 or mono[0][0].op != "round" or c <= 0:
            return None
        inner = mono[0][0]
        if c.numerator != 1 or c.denominator % 10 or set(str(c.denominator)) != {"1", "0"}:
            return None
        before = inner.data[1]
        if (mode, before) not in _ONE_IS_ENOUGH:
            return None
        return self._write(self._scaled(inner.args[0], c))

    def _never_on(self, num: Poly, den: Poly, edge: Fraction) -> bool:
        """Whether the value is never a whole number plus `edge`."""
        if den != {(): Fraction(1)}:
            return False
        units = []
        for mono, c in num.items():
            if mono:
                unit: Fraction | None = abs(c)
                for atom, n in mono:
                    u = self.range(atom).unit
                    if u is None:
                        return False
                    assert unit is not None
                    unit *= u**n
                units.append(unit)
        step = common(*units, Fraction(1))
        assert step
        return ((edge - num.get((), Fraction(0))) / step).denominator != 1

    def _erase(self, a: Term, mode: str) -> Term | None:
        """`a` without its small errors, when they never change how it is rounded."""
        try:
            found = self._without(a)
        except ZeroDivisionError:
            return None
        if found is None:
            return None
        exact, error, erased = found
        if not erased:
            return None
        num, den = self._as_rat(exact)
        up, low = self._unit_of(num), self._unit_of(den)
        if not up or not low:
            return None
        most = self.range(self._sum(den)).size
        halves = mode in T.HALVES
        # exact - edge = (num - edge * den) / den, and the top is a whole number of times `step`.
        step = common(up, low * _HALF if halves else low)
        assert step
        room = step / most
        if error >= room:
            return None
        if self._never_on(num, den, _HALF if halves else Fraction(0)):
            return exact
        if len(erased) != 1:
            return None
        return self._on_the_edge(a, exact, erased[0], room, halves)

    def _on_the_edge(
        self, a: Term, exact: Term, atom: Term, room: Fraction, halves: bool
    ) -> Term | None:
        """The exact value may sit on the edge. Is the error zero there, or always on one side?"""
        num, den = self._as_rat(a)
        if den != {(): Fraction(1)}:
            return None
        holds = {m: c for m, c in num.items() if any(x is atom for x, _ in m)}
        if any(dict(m)[atom] != 1 for m in holds):
            return None
        inner = atom.args[0]
        if len(holds) == 1 and next(iter(holds)) == ((atom, 1),):
            ((_, c),) = holds.items()
            rest = {m: x for m, x in num.items() if m not in holds}
            unit = common(self._unit_of(rest) if rest else Fraction(0), _HALF if halves else Fraction(1))
            digits = _decimals(unit / abs(c)) if unit else None
            if digits is not None:
                # On the edge `inner` has at most these decimals, so it was not cut there.
                if atom.op == "round" and digits <= 0:
                    return exact
                if atom.op == "sig":
                    whole = T.digits_of(int(self.range(inner).size))
                    if whole + max(digits, 0) <= atom.data[0]:
                        return exact
        if atom.op != "round" or atom.data[1] != T.DOWN:
            return None
        # Cut toward zero: on the edge the error is zero or on one side, however many decimals
        # are kept, if they are enough. Then write the smallest number of decimals that is enough.
        top, bottom = self._as_rat(inner)
        up, low = self._unit_of(top), self._unit_of(bottom)
        if not up or not low:
            return None
        weight = sum(
            (abs(c) * self._size_of(m, atom) for m, c in holds.items()), start=Fraction(0)
        )
        # A quotient that ends has at most log2(denominator) decimals: those must stay.
        ends_at = int(self.range(self._sum(bottom)).size / low).bit_length()
        # `inner` is 10**k times the quotient. Taking j decimals away multiplies the error by 10**j.
        extra = 0
        while (
            weight * 10 ** (extra + 1) < room
            and (up / low / 10 ** (extra + 1 + ends_at)).denominator == 1
        ):
            extra += 1
        if not extra:
            return None
        shorter = T.mul(
            T.const(10**extra),
            self._whole(self._write(self._scaled(inner, Fraction(1, 10**extra))), T.DOWN),
        )
        swapped = self._swap(num, atom, shorter)
        return None if swapped is a else swapped

    def _size_of(self, mono: Mono, without: Term) -> Fraction:
        out = Fraction(1)
        for atom, n in mono:
            if atom is not without:
                out *= self.range(atom).size ** n
        return out

    def _swap(self, p: Poly, atom: Term, new: Term) -> Term:
        out = T.ZERO
        for mono, c in p.items():
            piece = T.const(c)
            for x, n in mono:
                piece = T.mul(piece, T.power(new if x is atom else x, T.const(n)))
            out = T.add(out, piece)
        return self.number(out)

    def _unit_of(self, p: Poly) -> Fraction | None:
        units: list[Fraction | None] = []
        for mono, c in p.items():
            unit = abs(c)
            for atom, n in mono:
                u = self.range(atom).unit
                if u is None:
                    return None
                unit *= u**n
            units.append(unit)
        return common(*units)

    def _without(
        self, a: Term, small: Fraction = Fraction(1, 100)
    ) -> tuple[Term, Fraction, list[Term]] | None:
        """`a` with its small errors taken away, how far that can move it, and what was taken."""
        num, den = self._as_rat(a)
        top = self._clean(num, small)
        bottom = self._clean(den, small)
        if top is None or bottom is None:
            return None
        (n, e1, k1), (d, e2, k2) = top, bottom
        if not k1 and not k2:
            return a, Fraction(0), []
        if d is T.ONE:
            return n, e1, k1
        r = self.range(d)
        least = max(r.low, -r.high)
        if least <= 0:
            if e2:
                return None
            least = r.unit or Fraction(0)
        if least <= e2:
            return None
        exact = self.number(T.div(n, d))
        return exact, (e1 + self.range(exact).size * e2) / (least - e2), k1 + k2

    def _clean(self, p: Poly, small: Fraction) -> tuple[Term, Fraction, list[Term]] | None:
        total, error, erased = T.ZERO, Fraction(0), []
        for mono, c in p.items():
            near = _short_decimal(c)
            piece, size, slack = T.const(near), abs(near), abs(c - near)
            if slack:
                erased.append(T.const(c))
            for atom, n in mono:
                top = self.range(atom).size
                swapped, move, taken = self._soft(
                    atom, abs(c) * self._size_of(mono, atom), small
                )
                if n > 1 and taken:
                    return None
                erased += taken
                slack = slack * (top + move) ** n + size * move
                size *= max(top + move, 0) ** n
                piece = T.mul(piece, T.power(swapped, T.const(n)))
            error += slack
            total = T.add(total, piece)
        return self.number(total), error, erased

    def _soft(
        self, atom: Term, weight: Fraction, small: Fraction
    ) -> tuple[Term, Fraction, list[Term]]:
        """The number an atom stands for before it was rounded, when the rounding is a small one."""
        same = atom, Fraction(0), []
        if atom.op not in ("round", "sig", "fp", "repr"):
            return same
        inner = atom.args[0]
        size = self.range(inner).size
        if atom.op == "round":
            move = _HALF if atom.data[1] in T.HALVES else Fraction(1)
        elif atom.op == "sig":
            move = size * Fraction(10) ** (1 - atom.data[0]) if atom.data[0] else Fraction(0)
        else:
            move = size * _ULP + Fraction(1, 2**1074)
        if weight * move > small:
            return same
        found = self._without(inner, small)
        if found is None:
            return same
        exact, before, taken = found
        if atom.op != "round" or before:
            move += before + before * (_ULP if atom.op != "sig" else Fraction(1))
        return exact, move, [atom, *taken]

    # conditions

    def cond(self, t: Term) -> Term:
        for node in T.walk(t):
            if node.op in _CONDITIONS and node not in self._cond:
                self._cond[node] = self._condition(node)
        return self._cond[t]

    def close(self, a: Term, b: Term, slack: Fraction) -> Term:
        """Whether two numbers are the same, or less than `slack` apart."""
        apart = self.number(T.sub(a, b))
        if not slack:
            return self.cond(T.equal(a, b))
        found = self._without(apart, slack)
        if found is not None:
            unit = self.range(found[0]).unit
            if unit is not None and found[1] < slack and unit >= slack + found[1]:
                return self.cond(T.equal(found[0], T.ZERO))  # closer than one step: the same step
        most = T.const(slack)
        return self.cond(T.both(T.less(T.neg(most), apart), T.less(apart, most)))

    def _known(self, c: Term) -> Term:
        value = self.truth.get(c)
        return c if value is None else T.TRUE if value else T.FALSE

    def _condition(self, t: Term) -> Term:
        op = t.op
        if op == "true":
            return T.TRUE
        if op == "not":
            return T.negate(self._cond[t.args[0]])
        if op == "and":
            parts: list[Term] = []
            for a in t.args:
                c = self._cond[a]
                parts += _conjuncts(c)
            seen = dict.fromkeys(parts)
            if any(T.negate(c) in seen for c in seen):
                return T.FALSE
            return self._known(T.both(*seen))
        if op == "ends":
            a = self.number(t.args[0])
            r = self.range(a)
            if r.unit is not None and T._ends(r.unit.denominator):
                return T.TRUE
            return self._known(T.terminates(a))
        a, b = (self.number(x) for x in t.args)
        if op == "eq":
            if a.op == b.op == "fp" and self._short(a.args[0]) and self._short(b.args[0]):
                a, b = a.args[0], b.args[0]
            return self._zero(self.number(T.sub(a, b)))
        d = self.number(T.sub(b, a))
        r = self.range(d)
        if r.low > 0:
            return T.TRUE
        if r.high <= 0:
            return T.FALSE
        found = self._without(d)
        if found is not None and found[2]:
            r = self.range(found[0])
            if r.low - found[1] > 0:
                return T.TRUE
            if r.high + found[1] <= 0:
                return T.FALSE
        num, den = self._as_rat(d)
        unit = common(*num.values())
        assert unit
        if den == {(): Fraction(1)}:
            d = self._write(({m: c / unit for m, c in num.items()}, den))
        return self._known(T.less(T.ZERO, d))

    def _zero(self, d: Term) -> Term:
        """Whether `d` is 0."""
        if d is T.ZERO:
            return T.TRUE
        r = self.range(d)
        if r.low > 0 or r.high < 0 or self._never_zero(d):
            return T.FALSE
        num, _ = self._as_rat(d)
        unit = common(*num.values())
        assert unit
        k = unit if num[self._lead(num)] > 0 else -unit
        top = self._write(({m: c / k for m, c in num.items()}, {(): Fraction(1)}))
        if self._never_zero(top):
            return T.FALSE
        return self._known(T.equal(top, T.ZERO))


_NUMBERS = {"const", "var", "ite", "add", "mul", "div", "pow", "round", "sig", "fp", "repr"}
_CONDITIONS = {"true", "not", "and", "ends", "eq", "lt"}
_ONE_IS_ENOUGH = {
    (T.DOWN, T.DOWN), (T.HALF_UP, T.DOWN), (T.UP, T.UP), (T.HALF_DOWN, T.UP),
    (T.FLOOR, T.FLOOR), (T.CEILING, T.CEILING), (T.HALF_CEILING, T.FLOOR),
}  # fmt: skip
"""Roundings (the last, the one before) where the one before changes nothing."""


def _conjuncts(c: Term) -> Iterable[Term]:
    return [x for a in c.args for x in _conjuncts(a)] if c.op == "and" else [c]


def _power_of_two(n: int) -> bool:
    return n & (n - 1) == 0


def _decimals(x: Fraction) -> int | None:
    """How many decimals x has. `None` when they do not end."""
    if not T._ends(x.denominator):
        return None
    n = 0
    while (x * 10**n).denominator != 1:
        n += 1
    return n


def _tens_unit(unit: Fraction) -> Fraction | None:
    """A power of ten that divides every multiple of `unit`."""
    n = _decimals(unit)
    return None if n is None else Fraction(1, 10**n)


def _short_decimal(c: Fraction) -> Fraction:
    """The decimal that was written in the source, when `c` is the double nearest to it."""
    if _power_of_two(c.denominator) and c.denominator > 2**30:
        try:
            near = T.to_double(c)
        except OverflowError:
            return c
        if Fraction(near) == c:
            short = Fraction(repr(near))
            if T.digits_of(short.numerator) <= 15:
                return short
    return c
