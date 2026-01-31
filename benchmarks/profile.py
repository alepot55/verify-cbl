"""
Performance Profiling for verify-cbl.

Identifies bottlenecks in:
1. Parsing (typically fast)
2. Z3 constraint building
3. Z3 solving
4. Result extraction

Usage:
    uv run python -m benchmarks.profile
"""

from __future__ import annotations

import cProfile
import pstats
import time
from decimal import Decimal
from io import StringIO

from verify_cbl import (
    Constant,
    NumericType,
    RangeConstraint,
    RoundingMode,
    SymbolicEngine,
    Variable,
)
from verify_cbl.ir import RoundingOp
from verify_cbl.parsers import CobolComputeParser, SymbolTable

# Sample cases for profiling
PROFILE_CASES = [
    {
        "id": "fast_div3",
        "cobol": "COMPUTE WS-SHARE ROUNDED = WS-TOTAL / 3.",
        "vars": "WS-TOTAL:9(7)V99,WS-SHARE:9(7)V99",
    },
    {
        "id": "medium_complex",
        "cobol": "COMPUTE WS-TOTAL ROUNDED = (WS-PRICE * WS-QTY) - WS-DISCOUNT.",
        "vars": "WS-PRICE:9(5)V99,WS-QTY:9(4),WS-DISCOUNT:9(5)V99,WS-TOTAL:9(9)V99",
    },
    {
        "id": "slow_exp",
        "cobol": "COMPUTE WS-FV ROUNDED = WS-PV * (1 + WS-RATE) ** WS-PERIODS.",
        "vars": "WS-PV:9(9)V99,WS-RATE:9V9(6),WS-PERIODS:9(2),WS-FV:9(12)V99",
    },
]


def detailed_timing(case: dict, engine: SymbolicEngine) -> dict:
    """Get detailed timing breakdown for a single case."""
    timings = {}

    # 1. Parse
    t0 = time.perf_counter()
    symbols = SymbolTable()
    for var_def in case["vars"].split(","):
        name, pic = var_def.split(":")
        symbols.define(name.strip(), pic.strip())
    parser = CobolComputeParser(symbols)
    cobol_result = parser.parse(case["cobol"])
    cobol_expr = cobol_result.expression
    timings["parse_ms"] = (time.perf_counter() - t0) * 1000

    # 2. Build variables
    t0 = time.perf_counter()
    shared_inputs = []
    for var_def in case["vars"].split(","):
        name, pic = var_def.split(":")
        name = name.strip()
        signed = pic.startswith("S")
        max_val = Decimal("100.00")
        min_val = Decimal("-100.00") if signed else Decimal("0.01")
        var = Variable(
            name=name,
            type_=NumericType.DECIMAL,
            constraints=(RangeConstraint(min_value=min_val, max_value=max_val),),
        )
        shared_inputs.append(var)
    timings["build_vars_ms"] = (time.perf_counter() - t0) * 1000

    # 3. Build Java expression
    t0 = time.perf_counter()
    has_rounded = "ROUNDED" in case["cobol"].upper()
    if has_rounded and isinstance(cobol_expr, RoundingOp):
        java_expr = RoundingOp(
            operand=cobol_expr.operand,
            scale=cobol_expr.scale,
            mode=RoundingMode.DOWN,
        )
    else:
        java_expr = cobol_expr
    timings["build_java_ms"] = (time.perf_counter() - t0) * 1000

    # 4. Z3 verification
    t0 = time.perf_counter()
    result = engine.verify_equivalence(cobol_expr, java_expr, shared_inputs)
    timings["z3_verify_ms"] = (time.perf_counter() - t0) * 1000

    timings["total_ms"] = sum(timings.values())
    timings["is_equivalent"] = result.is_equivalent
    timings["is_unknown"] = result.is_unknown

    return timings


def run_profiling():
    """Run detailed profiling analysis."""
    print("=" * 70)
    print("PERFORMANCE PROFILING - verify-cbl")
    print("=" * 70)

    engine = SymbolicEngine(timeout_ms=5000)

    # Detailed timing for each case
    print("\n DETAILED TIMING BREAKDOWN\n")
    print(f"{'Case':<20} {'Parse':<10} {'Vars':<10} {'Java':<10} {'Z3':<12} {'Total':<12} {'Result'}")
    print("-" * 84)

    for case in PROFILE_CASES:
        timings = detailed_timing(case, engine)
        result_str = (
            "timeout"
            if timings["is_unknown"]
            else ("eq" if timings["is_equivalent"] else "drift")
        )
        print(
            f"{case['id']:<20} {timings['parse_ms']:<10.2f} {timings['build_vars_ms']:<10.2f} "
            f"{timings['build_java_ms']:<10.2f} {timings['z3_verify_ms']:<12.2f} "
            f"{timings['total_ms']:<12.2f} {result_str}"
        )

    # Profile Z3 internals
    print("\n\n CPROFILER ANALYSIS (Z3 Verification)\n")

    profiler = cProfile.Profile()
    profiler.enable()

    for _ in range(3):
        for case in PROFILE_CASES:
            try:
                detailed_timing(case, engine)
            except Exception:
                pass

    profiler.disable()

    s = StringIO()
    stats = pstats.Stats(profiler, stream=s)
    stats.sort_stats("cumulative")
    stats.print_stats(20)
    print(s.getvalue())

    # Bottleneck analysis
    print("\n BOTTLENECK ANALYSIS\n")

    all_timings = [detailed_timing(case, engine) for case in PROFILE_CASES]

    avg_parse = sum(t["parse_ms"] for t in all_timings) / len(all_timings)
    avg_z3 = sum(t["z3_verify_ms"] for t in all_timings) / len(all_timings)

    print(f"   Average parse time:  {avg_parse:.2f}ms")
    print(f"   Average Z3 time:     {avg_z3:.2f}ms")
    print(f"   Z3 is {avg_z3/avg_parse:.0f}x slower than parsing")
    print()
    print("   -> Z3 solver is the primary bottleneck")
    print("   -> Optimization targets: constraint ranges, solver tactics, caching")


def profile_constraint_ranges():
    """Test how constraint ranges affect performance."""
    print("\n\n" + "=" * 70)
    print("CONSTRAINT RANGE IMPACT")
    print("=" * 70)

    ranges_to_test = [
        (Decimal("10"), "Tiny (0.01-10)"),
        (Decimal("100"), "Small (0.01-100)"),
        (Decimal("1000"), "Medium (0.01-1000)"),
        (Decimal("10000"), "Large (0.01-10000)"),
        (Decimal("100000"), "Huge (0.01-100000)"),
    ]

    print(f"\n{'Range':<25} {'Time (ms)':<15} {'Result'}")
    print("-" * 55)

    for max_val, label in ranges_to_test:
        engine = SymbolicEngine(timeout_ms=10000)

        total = Variable(
            name="WS-TOTAL",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(min_value=Decimal("0.01"), max_value=max_val),
            ),
        )

        cobol_expr = (total / Constant(value=Decimal("3"))).round(2, RoundingMode.HALF_UP)
        java_expr = (total / Constant(value=Decimal("3"))).round(2, RoundingMode.DOWN)

        t0 = time.perf_counter()
        result = engine.verify_equivalence(cobol_expr, java_expr, [total])
        elapsed = (time.perf_counter() - t0) * 1000

        status = (
            "timeout"
            if result.is_unknown
            else ("equiv" if result.is_equivalent else "drift")
        )
        print(f"{label:<25} {elapsed:<15.1f} {status}")


if __name__ == "__main__":
    run_profiling()
    profile_constraint_ranges()

    print("\n\n" + "=" * 70)
    print("OPTIMIZATION RECOMMENDATIONS")
    print("=" * 70)
    print(
        """
1. CONSTRAINT RANGES (High Impact)
   - Keep ranges as small as possible (0.01-100 ideal)
   - Larger ranges exponentially increase solving time

2. CACHING (Medium Impact)
   - Cache verification results for identical expressions
   - Memoize solver state between similar queries

3. PARALLEL VERIFICATION (High Impact)
   - Verify multiple statements in parallel
   - Use multiprocessing for batch operations

4. FUZZING FALLBACK (Safety Net)
   - When Z3 times out, fall back to Monte Carlo
   - Provides answer even for complex cases
"""
    )
