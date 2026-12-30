"""Decides whether two formulas give the same number on every input.

Four ways, the quick ones first, each on what the one before could not settle:

1. inputs at the ends of their range, small ones and random ones, looking for a difference;
2. algebra: the two formulas written in one form (`algebra.py`);
3. every input, when there are few enough of them (`sweep.py`);
4. Z3, on whole numbers.

A difference is reported only after the two formulas were worked out exactly on that input. What
no way settles is `UNKNOWN`: it is never reported as equal.
"""

from __future__ import annotations

import random
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction

import z3

from verify_cbl.exact import terms as T
from verify_cbl.exact.algebra import Algebra, TooBig
from verify_cbl.exact.fast import compile_terms
from verify_cbl.exact.sweep import Sweep, TooWide
from verify_cbl.exact.terms import Domain, Term


class Answer(Enum):
    EQUAL = "equal"
    DIFFERENT = "different"
    UNKNOWN = "unknown"


class How(Enum):
    ALGEBRA = "algebra"
    EVERY_INPUT = "every input"
    SOLVER = "Z3"
    TRIED = "inputs tried"


@dataclass(frozen=True)
class Question:
    """Is `left` equal to `right` on every input where `ignored` is false?"""

    left: Term
    right: Term
    domains: Mapping[str, Domain]
    ignored: Term = T.FALSE
    broken: Term = T.FALSE
    """Where `right` is no number (an exception): there the answer is no."""
    slack: Fraction = Fraction(0)
    """How far apart two numbers may be and still count as equal: for a result kept in a double."""

    @property
    def same(self) -> Term:
        if not self.slack:
            return T.equal(self.left, self.right)
        apart, most = T.sub(self.left, self.right), T.const(self.slack)
        return T.both(T.less(T.neg(most), apart), T.less(apart, most))


@dataclass(frozen=True)
class Verdict:
    answer: Answer
    how: How
    inputs: dict[str, Fraction] | None = None
    """An input where the two differ."""
    left: Fraction | None = None
    right: Fraction | None = None
    """`None` when the right side is no number there."""
    tried: int = 0
    seconds: float = 0.0


@dataclass
class Limits:
    tries: int = 10_000
    more_tries: int = 300_000
    """Tried when there is no proof, for `more_seconds` at most."""
    more_seconds: float = 4.0
    every_input: int = 30_000_000
    """How many inputs are few enough to try them all."""
    one_by_one: int = 300_000
    """The same, for a formula that numpy cannot work out."""
    solver_seconds: float = 2.0
    cases: int = 200
    seconds: float = 30.0
    seed: int = 0


class _Hard(Exception):
    pass


@dataclass
class _Search:
    q: Question
    limits: Limits
    names: list[str] = field(default_factory=list)
    tried: int = 0

    def __post_init__(self) -> None:
        q = self.q
        self.names = T.variables(q.left, q.right, q.ignored, q.broken)
        self.domains = [q.domains[n] for n in self.names]
        roots = (q.ignored, q.broken, q.same)
        self._run = compile_terms(roots, self.names, [d.scale for d in self.domains])

    def fails(self, steps: tuple[int, ...]) -> bool:
        self.tried += 1
        try:
            ignored, broken, same = self._run(steps)
        except OverflowError:
            return False
        return not ignored and (broken or not same)

    def points(self) -> Iterator[tuple[int, ...]]:
        ds, rng = self.domains, random.Random(self.limits.seed)
        ends = [
            [x for x in dict.fromkeys((d.high, d.low, 0, 1, -1, 10**d.scale)) if d.low <= x <= d.high]
            for d in ds
        ]
        many = 1
        for e in ends:
            many *= len(e)
        for n in range(min(many, 300)):
            point = []
            for e in ends:
                n, at = divmod(n, len(e))
                point.append(e[at])
            yield tuple(point)
        if len(ds) == 1:
            near = max(ds[0].low, 0)
            yield from ((x,) for x in range(near, min(near + 1500, ds[0].high + 1)))
        for _ in range(self.limits.tries):
            yield tuple(self._pick(rng, d) for d in ds)

    @staticmethod
    def _pick(rng: random.Random, d: Domain) -> int:
        """Any size is as likely as any other, and round numbers are likely."""
        kind = rng.random()
        if kind < 0.4:
            return rng.randint(d.low, d.high)
        top = max(abs(d.low), abs(d.high))
        x = rng.randint(0, 10 ** rng.randint(0, len(str(top))))
        if kind > 0.8:
            x = x // 100 * 100 if x > 100 else x * 10**d.scale
        x = -x if d.low < 0 and rng.random() < 0.5 else x
        return min(max(x, d.low), d.high)

    def simpler(self, steps: tuple[int, ...]) -> tuple[int, ...]:
        """Another input that fails, with rounder numbers."""
        best = list(steps)
        for _ in range(2):
            for at, d in enumerate(self.domains):
                one, sign = 10**d.scale, -1 if best[at] < 0 else 1
                round_ones = [0] + [one * n for n in (1, 2, 5, 10, 50, 100, 500, 1000, 5000, 10_000)]
                shorter = [abs(best[at]) // 10**n * 10**n for n in range(len(str(abs(best[at]))) - 1, 0, -1)]
                for size in (*round_ones, *shorter):
                    if size >= abs(best[at]):
                        continue
                    trial = (*best[:at], sign * size, *best[at + 1 :])
                    if d.low <= sign * size <= d.high and self.fails(trial):
                        best[at] = sign * size
                        break
        return tuple(best)

    def look(self) -> tuple[int, ...] | None:
        return next((p for p in self.points() if self.fails(p)), None)

    def look_longer(self) -> tuple[int, ...] | None:
        """For when there is no proof: many more inputs, half of them with every digit in use."""
        rng = random.Random(self.limits.seed + 1)
        end = time.perf_counter() + self.limits.more_seconds
        for n in range(self.limits.more_tries):
            if n % 64 == 0 and time.perf_counter() > end:
                break
            if n % 2:
                point = tuple(rng.randint(d.low, d.high) for d in self.domains)
            else:
                point = tuple(self._pick(rng, d) for d in self.domains)
            if self.fails(point):
                return point
        return None


def _alternatives(c: Term) -> list[Term]:
    """The conditions of which at least one holds when `c` does."""

    def parts(x: Term) -> list[Term]:
        return [p for a in x.args for p in parts(a)] if x.op == "and" else [x]

    return [T.negate(p) for p in parts(T.negate(c))]


def decide(q: Question, limits: Limits | None = None) -> Verdict:
    """The answer to a question, with an input when it is no."""
    limits = limits or Limits()
    started = time.perf_counter()
    search = _Search(q, limits)

    def different(steps: Mapping[str, int] | tuple[int, ...]) -> Verdict:
        if not isinstance(steps, tuple):
            steps = tuple(
                steps.get(n, min(max(0, d.low), d.high))
                for n, d in zip(search.names, search.domains, strict=True)
            )
        if not search.fails(steps):
            raise AssertionError(f"a difference that is not there: {steps}")
        steps = search.simpler(steps)
        inputs = {n: d.value(x) for n, d, x in zip(search.names, search.domains, steps, strict=True)}
        broken = T.evaluate(q.broken, inputs)
        return Verdict(
            Answer.DIFFERENT, How.TRIED, inputs, T.evaluate(q.left, inputs),
            None if broken else T.evaluate(q.right, inputs), search.tried,
            time.perf_counter() - started,
        )  # fmt: skip

    found = search.look()
    if found is not None:
        return different(found)
    work = _Work(q, limits, started + limits.seconds)
    try:
        model = work.settle()
    except (_Hard, TooBig, RecursionError):
        found = search.look_longer()
        if found is not None:
            return different(found)
        return Verdict(
            Answer.UNKNOWN, How.TRIED, tried=search.tried, seconds=time.perf_counter() - started
        )
    if model is not None:
        return different(model)
    return Verdict(
        Answer.EQUAL, work.how, tried=search.tried, seconds=time.perf_counter() - started
    )


_RANK = [How.ALGEBRA, How.EVERY_INPUT, How.SOLVER]


class _Work:
    """The proof, one case at a time."""

    def __init__(self, q: Question, limits: Limits, deadline: float) -> None:
        self.q, self.limits, self.deadline = q, limits, deadline
        self.how = How.ALGEBRA
        self.cases = 0

    def _by(self, how: How) -> None:
        self.how = max(self.how, how, key=_RANK.index)

    def settle(self) -> dict[str, int] | None:
        """`None` when there is no difference. Raises when it cannot be told."""
        return self._case(Algebra(self.q.domains), 0)

    def _goal(self, algebra: Algebra) -> tuple[Term, Term]:
        """What is left to show, and the same with all that was supposed on the way."""
        q = self.q
        if algebra.cond(q.ignored) is T.TRUE:
            return T.TRUE, T.TRUE
        for part in _alternatives(q.ignored):
            algebra.suppose(part, False)
        broken = algebra.cond(q.broken)
        same = algebra.close(q.left, q.right, q.slack)
        good = T.both(T.negate(broken), same)
        if good is T.TRUE:
            return good, good
        # What was supposed so far is lost on who tries inputs: say it again.
        ignored = Algebra(algebra.domains, algebra.order).cond(q.ignored)
        facts = (c if value else T.negate(c) for c, value in algebra.truth.items())
        return good, T.either(ignored, good, *(T.negate(f) for f in facts))

    def _case(self, algebra: Algebra, depth: int) -> dict[str, int] | None:
        self.cases += 1
        if self.cases > self.limits.cases or time.perf_counter() > self.deadline:
            raise _Hard
        short, goal = self._goal(algebra)
        if goal is T.TRUE:
            return None
        sweep = Sweep(goal, algebra)
        few = sweep.count <= self.limits.every_input
        if few and (sweep.count <= 1_000_000 or depth >= 6):
            try:
                return self._every(sweep)
            except TooWide:
                pass
        test = self._split_on(short)
        if test is not None and depth < 40:
            for value in (True, False):
                found = self._case(algebra.child(test, value), depth + 1)
                if found is not None:
                    return found
            return None
        if few:
            try:
                return self._every(sweep)
            except TooWide:
                if sweep.count <= self.limits.one_by_one:
                    return self._every(sweep, slowly=True)
        return self._solve(goal, algebra)

    def _every(self, sweep: Sweep, slowly: bool = False) -> dict[str, int] | None:
        found = sweep.run_slowly() if slowly else sweep.run()
        if found is None:
            self._by(How.EVERY_INPUT)
        return found

    @staticmethod
    def _split_on(goal: Term) -> Term | None:
        """The innermost test of an `ite`."""
        for t in T.walk(goal):
            if t.op == "ite":
                for c in T.walk(t.args[0]):
                    if c.op in ("lt", "eq", "ends"):
                        return c
        return None

    def _solve(self, goal: Term, algebra: Algebra) -> dict[str, int] | None:
        solver = z3.Solver()
        solver.set("timeout", int(self.limits.solver_seconds * 1000))
        whole = _Whole(algebra)
        solver.add(z3.Not(whole.cond(goal)))
        for fact in whole.facts:
            solver.add(fact)
        result = solver.check()
        if result == z3.unsat:
            self._by(How.SOLVER)
            return None
        if result == z3.sat:
            model = solver.model()
            return {
                name: model.eval(v, model_completion=True).as_long()
                for name, v in whole.inputs.items()
            }
        raise _Hard


class _Whole:
    """A formula for Z3, on whole numbers: each number is a pair, top and bottom."""

    def __init__(self, algebra: Algebra) -> None:
        self.algebra = algebra
        self.inputs: dict[str, z3.ArithRef] = {}
        self.facts: list[z3.BoolRef] = []
        self._made: dict[Term, tuple[z3.ArithRef, z3.ArithRef]] = {}

    def cond(self, t: Term) -> z3.BoolRef:
        if t.op == "true":
            return z3.BoolVal(True)
        if t.op == "not":
            return z3.Not(self.cond(t.args[0]))
        if t.op == "and":
            return z3.And(*(self.cond(a) for a in t.args))
        if t.op in ("lt", "eq"):
            (n1, d1), (n2, d2) = (self.number(a) for a in t.args)
            return n1 * d2 < n2 * d1 if t.op == "lt" else n1 * d2 == n2 * d1
        raise _Hard

    def number(self, t: Term) -> tuple[z3.ArithRef, z3.ArithRef]:
        found = self._made.get(t)
        if found is None:
            found = self._made[t] = self._number(t)
        return found

    def _number(self, t: Term) -> tuple[z3.ArithRef, z3.ArithRef]:
        op = t.op
        if op == "const":
            return z3.IntVal(t.data.numerator), z3.IntVal(t.data.denominator)
        if op == "var":
            d = self.algebra.domains[t.data]
            v = self.inputs[t.data] = z3.Int(t.data)
            self.facts += [d.low <= v, v <= d.high]
            return v, z3.IntVal(10**d.scale)
        if op == "ite":
            c = self.cond(t.args[0])
            (n1, d1), (n2, d2) = self.number(t.args[1]), self.number(t.args[2])
            return z3.If(c, n1, n2), z3.If(c, d1, d2)
        if op in ("add", "mul"):
            (n1, d1), (n2, d2) = (self.number(a) for a in t.args)
            if op == "mul":
                return z3.simplify(n1 * n2), z3.simplify(d1 * d2)
            if d1.eq(d2):
                return n1 + n2, d1
            return n1 * d2 + n2 * d1, z3.simplify(d1 * d2)
        if op == "div":
            (n1, d1), (n2, d2) = (self.number(a) for a in t.args)
            zero = n2 == 0
            n, d = n1 * d2, d1 * n2
            return z3.If(zero, 0, z3.If(n2 < 0, -n, n)), z3.If(zero, 1, z3.If(n2 < 0, -d, d))
        if op == "round" and t.data[0] == 0:
            return self._round(*self.number(t.args[0]), t.data[1]), z3.IntVal(1)
        raise _Hard

    def _round(self, n: z3.ArithRef, d: z3.ArithRef, mode: str) -> z3.ArithRef:
        """A new whole number, and what makes it the rounding of n / d. `d` is positive."""
        q = z3.FreshInt("q")
        rest = n - q * d  # how far n / d is past q, times d
        up, down = z3.And(0 <= rest, rest < d), z3.And(-d < rest, rest <= 0)
        close = z3.And(-d <= 2 * rest, 2 * rest <= d)
        fact = {
            T.FLOOR: up,
            T.CEILING: down,
            T.DOWN: z3.If(n >= 0, up, down),
            T.UP: z3.If(n >= 0, down, up),
            T.HALF_CEILING: z3.And(-d <= 2 * rest, 2 * rest < d),
            T.HALF_UP: z3.And(close, z3.If(n >= 0, 2 * rest < d, -d < 2 * rest)),
            T.HALF_DOWN: z3.And(close, z3.If(n >= 0, -d < 2 * rest, 2 * rest < d)),
            T.HALF_EVEN: z3.And(close, z3.Implies(z3.Or(2 * rest == d, 2 * rest == -d), q % 2 == 0)),
        }[mode]
        self.facts.append(fact)
        return q
