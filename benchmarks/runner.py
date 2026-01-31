"""
Benchmark Runner for verify-cbl.

Consolidated benchmark suite that tests:
1. Parse success rate
2. Z3 verification performance
3. Drift detection accuracy
4. Hybrid engine comparison (Z3 vs Fuzzing fallback)

Usage:
    uv run python -m benchmarks.runner
    uv run python -m benchmarks.runner --compare
"""

from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from benchmarks.cases import BENCHMARK_CASES
from verify_cbl import (
    NumericType,
    RangeConstraint,
    RoundingMode,
    SymbolicEngine,
    Variable,
)
from verify_cbl.engine.hybrid import HybridConfig, HybridEngine
from verify_cbl.ir import RoundingOp
from verify_cbl.parsers import CobolComputeParser, SymbolTable
from verify_cbl.utils.pic_utils import extract_scale_from_pic


@dataclass
class BenchmarkResult:
    """Result of a single benchmark test."""

    case_id: str
    category: str
    description: str
    expected_drift: bool

    # Parsing
    parse_success: bool
    parse_time_ms: float
    parse_error: str | None = None

    # Verification
    verification_success: bool = False
    verification_time_ms: float = 0.0
    drift_detected: bool = False
    verification_error: str | None = None

    @property
    def is_correct(self) -> bool:
        """True if drift detection matched expectation."""
        if not self.verification_success:
            return False
        return self.drift_detected == self.expected_drift


@dataclass
class BenchmarkSummary:
    """Aggregated benchmark results."""

    total_cases: int = 0

    # Parsing
    parse_success_count: int = 0
    parse_times_ms: list[float] = field(default_factory=list)

    # Verification
    verification_success_count: int = 0
    verification_times_ms: list[float] = field(default_factory=list)

    # Accuracy
    true_positives: int = 0
    true_negatives: int = 0
    false_positives: int = 0
    false_negatives: int = 0

    # By category
    category_results: dict[str, list[BenchmarkResult]] = field(default_factory=dict)

    @property
    def parse_success_rate(self) -> float:
        return self.parse_success_count / self.total_cases if self.total_cases > 0 else 0

    @property
    def verification_success_rate(self) -> float:
        return (
            self.verification_success_count / self.parse_success_count
            if self.parse_success_count > 0
            else 0
        )

    @property
    def accuracy(self) -> float:
        total = (
            self.true_positives
            + self.true_negatives
            + self.false_positives
            + self.false_negatives
        )
        correct = self.true_positives + self.true_negatives
        return correct / total if total > 0 else 0

    @property
    def precision(self) -> float:
        detected = self.true_positives + self.false_positives
        return self.true_positives / detected if detected > 0 else 0

    @property
    def recall(self) -> float:
        actual = self.true_positives + self.false_negatives
        return self.true_positives / actual if actual > 0 else 0

    @property
    def f1_score(self) -> float:
        if self.precision + self.recall == 0:
            return 0
        return 2 * (self.precision * self.recall) / (self.precision + self.recall)

    @property
    def avg_parse_time_ms(self) -> float:
        return statistics.mean(self.parse_times_ms) if self.parse_times_ms else 0

    @property
    def avg_verification_time_ms(self) -> float:
        return (
            statistics.mean(self.verification_times_ms)
            if self.verification_times_ms
            else 0
        )


def run_single_case(
    case: dict, engine, tight_ranges: bool = True
) -> dict:
    """Run a single benchmark case and return timing/result info."""
    # Parse
    symbols = SymbolTable()
    for var_def in case["vars"].split(","):
        name, pic = var_def.split(":")
        symbols.define(name.strip(), pic.strip())

    parser = CobolComputeParser(symbols)
    cobol_result = parser.parse(case["cobol"])
    cobol_expr = cobol_result.expression

    # Build variables with constraints and correct decimal_places
    shared_inputs = []
    for var_def in case["vars"].split(","):
        name, pic = var_def.split(":")
        name = name.strip()
        pic = pic.strip()
        signed = pic.upper().startswith("S")

        # Use the utility for scale extraction
        decimal_places = extract_scale_from_pic(pic)

        if tight_ranges:
            max_val = Decimal("100.00")
            min_val = Decimal("-100.00") if signed else Decimal("0.01")
        else:
            max_val = Decimal("10000.00")
            min_val = Decimal("-10000.00") if signed else Decimal("0.01")

        var = Variable(
            name=name,
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=min_val,
                    max_value=max_val,
                    decimal_places=decimal_places,
                ),
            ),
        )
        shared_inputs.append(var)

    # Build Java expression (simulate common migration bug: DOWN instead of HALF_UP)
    has_rounded = "ROUNDED" in case["cobol"].upper()
    if has_rounded and isinstance(cobol_expr, RoundingOp):
        java_expr = RoundingOp(
            operand=cobol_expr.operand,
            scale=cobol_expr.scale,
            mode=RoundingMode.DOWN,
        )
    else:
        java_expr = cobol_expr

    # Verify
    result = engine.verify_equivalence(cobol_expr, java_expr, shared_inputs)

    # Check correctness
    expected_drift = case["expected_drift"]
    drift_detected = not result.is_equivalent
    is_correct = (drift_detected == expected_drift) if not result.is_unknown else False

    return {
        "success": not result.is_unknown,
        "is_correct": is_correct,
        "time_ms": result.verification_time_ms,
        "drift_detected": drift_detected,
    }


def run_benchmark(
    engine=None, verbose: bool = True, cases: list[dict] | None = None
) -> BenchmarkSummary:
    """Run the benchmark suite with a given engine."""
    if engine is None:
        engine = SymbolicEngine(timeout_ms=5000)

    if cases is None:
        cases = BENCHMARK_CASES

    summary = BenchmarkSummary()
    summary.total_cases = len(cases)

    for case in cases:
        if verbose:
            print(f"Running {case['id']}: {case['description']}...", end=" ")

        result = BenchmarkResult(
            case_id=case["id"],
            category=case["category"],
            description=case["description"],
            expected_drift=case["expected_drift"],
            parse_success=False,
            parse_time_ms=0,
        )

        # Parse COBOL
        try:
            start = time.perf_counter()

            symbols = SymbolTable()
            for var_def in case["vars"].split(","):
                name, pic = var_def.split(":")
                symbols.define(name.strip(), pic.strip())

            parser = CobolComputeParser(symbols)
            cobol_result = parser.parse(case["cobol"])

            result.parse_time_ms = (time.perf_counter() - start) * 1000
            result.parse_success = True
            summary.parse_success_count += 1
            summary.parse_times_ms.append(result.parse_time_ms)

        except Exception as e:
            result.parse_error = str(e)
            if verbose:
                print(f"PARSE FAIL: {e}")
            summary.category_results.setdefault(case["category"], []).append(result)
            continue

        # Verify
        try:
            case_result = run_single_case(case, engine)

            result.verification_time_ms = case_result["time_ms"]
            result.verification_success = case_result["success"]
            result.drift_detected = case_result["drift_detected"]

            if result.verification_success:
                summary.verification_success_count += 1
                summary.verification_times_ms.append(result.verification_time_ms)

                # Update accuracy metrics
                if result.expected_drift and result.drift_detected:
                    summary.true_positives += 1
                elif not result.expected_drift and not result.drift_detected:
                    summary.true_negatives += 1
                elif not result.expected_drift and result.drift_detected:
                    summary.false_positives += 1
                else:
                    summary.false_negatives += 1

            if verbose:
                status = "OK" if result.is_correct else "WRONG"
                drift_str = "DRIFT" if result.drift_detected else "eq"
                timeout_str = " (timeout)" if not result.verification_success else ""
                print(f"{status} {drift_str}{timeout_str} ({result.verification_time_ms:.1f}ms)")

        except Exception as e:
            result.verification_error = str(e)
            if verbose:
                print(f"VERIFY FAIL: {e}")

        summary.category_results.setdefault(case["category"], []).append(result)

    return summary


def run_comparison(verbose: bool = True) -> dict:
    """Compare SymbolicEngine vs HybridEngine performance."""
    print("\n" + "=" * 60)
    print("ENGINE COMPARISON: Z3-only vs Hybrid")
    print("=" * 60)

    results = {
        "symbolic": {"success": 0, "timeout": 0, "correct": 0, "time_ms": 0},
        "hybrid": {"success": 0, "timeout": 0, "correct": 0, "time_ms": 0},
    }

    # 1. SymbolicEngine (Z3 only)
    print("\n[1/2] SymbolicEngine (Z3 only, 5s timeout)")
    symbolic_engine = SymbolicEngine(timeout_ms=5000)
    start = time.perf_counter()
    symbolic_summary = run_benchmark(symbolic_engine, verbose=verbose)
    results["symbolic"]["time_ms"] = (time.perf_counter() - start) * 1000
    results["symbolic"]["success"] = symbolic_summary.verification_success_count
    results["symbolic"]["timeout"] = (
        symbolic_summary.parse_success_count - symbolic_summary.verification_success_count
    )
    results["symbolic"]["correct"] = (
        symbolic_summary.true_positives + symbolic_summary.true_negatives
    )
    results["symbolic"]["accuracy"] = symbolic_summary.accuracy

    # 2. HybridEngine (Z3 + Fuzzing fallback)
    print("\n[2/2] HybridEngine (Z3 2s + Fuzzing fallback)")
    hybrid_config = HybridConfig(
        z3_timeout_ms=2000,
        fuzzing_iterations=50000,
        fuzzing_tolerance=Decimal("0.01"),
        cache_enabled=True,
    )
    hybrid_engine = HybridEngine(hybrid_config)
    start = time.perf_counter()
    hybrid_summary = run_benchmark(hybrid_engine, verbose=verbose)
    results["hybrid"]["time_ms"] = (time.perf_counter() - start) * 1000
    results["hybrid"]["success"] = hybrid_summary.verification_success_count
    results["hybrid"]["timeout"] = (
        hybrid_summary.parse_success_count - hybrid_summary.verification_success_count
    )
    results["hybrid"]["correct"] = (
        hybrid_summary.true_positives + hybrid_summary.true_negatives
    )
    results["hybrid"]["accuracy"] = hybrid_summary.accuracy

    # Print comparison
    print("\n" + "=" * 60)
    print("COMPARISON RESULTS")
    print("=" * 60)
    print(f"\n{'Metric':<25} {'Symbolic':<20} {'Hybrid':<20}")
    print("-" * 65)
    print(f"{'Verification success':<25} {results['symbolic']['success']:<20} {results['hybrid']['success']:<20}")
    print(f"{'Timeouts':<25} {results['symbolic']['timeout']:<20} {results['hybrid']['timeout']:<20}")
    print(f"{'Correct predictions':<25} {results['symbolic']['correct']:<20} {results['hybrid']['correct']:<20}")
    print(f"{'Accuracy':<25} {results['symbolic']['accuracy']:.1%}{'':<13} {results['hybrid']['accuracy']:.1%}")
    print(f"{'Total time':<25} {results['symbolic']['time_ms']:.0f}ms{'':<12} {results['hybrid']['time_ms']:.0f}ms")

    return results


def print_summary(summary: BenchmarkSummary) -> None:
    """Print a formatted summary of benchmark results."""
    print("\n" + "=" * 70)
    print("BENCHMARK SUMMARY")
    print("=" * 70)

    print(f"\n OVERVIEW")
    print(f"   Total test cases:     {summary.total_cases}")
    print(f"   Parse success:        {summary.parse_success_count}/{summary.total_cases} ({summary.parse_success_rate:.1%})")
    print(f"   Verification success: {summary.verification_success_count}/{summary.parse_success_count} ({summary.verification_success_rate:.1%})")

    print(f"\n PERFORMANCE")
    print(f"   Avg parse time:       {summary.avg_parse_time_ms:.2f}ms")
    print(f"   Avg verify time:      {summary.avg_verification_time_ms:.2f}ms")

    print(f"\n ACCURACY (Drift Detection)")
    print(f"   True Positives:       {summary.true_positives}")
    print(f"   True Negatives:       {summary.true_negatives}")
    print(f"   False Positives:      {summary.false_positives}")
    print(f"   False Negatives:      {summary.false_negatives}")
    print(f"   Accuracy:             {summary.accuracy:.1%}")
    print(f"   Precision:            {summary.precision:.1%}")
    print(f"   Recall:               {summary.recall:.1%}")
    print(f"   F1 Score:             {summary.f1_score:.3f}")

    print(f"\n BY CATEGORY")
    for category, results in sorted(summary.category_results.items()):
        correct = sum(1 for r in results if r.is_correct)
        total = len(results)
        verified = [r for r in results if r.verification_success]
        avg_time = statistics.mean(r.verification_time_ms for r in verified) if verified else 0
        print(f"   {category:20s} {correct}/{total} correct, avg {avg_time:.1f}ms")

    print("\n" + "=" * 70)


def save_results(summary: BenchmarkSummary, output_path: Path) -> None:
    """Save benchmark results to JSON."""
    data = {
        "total_cases": summary.total_cases,
        "parse_success_count": summary.parse_success_count,
        "verification_success_count": summary.verification_success_count,
        "accuracy": summary.accuracy,
        "precision": summary.precision,
        "recall": summary.recall,
        "f1_score": summary.f1_score,
        "avg_parse_time_ms": summary.avg_parse_time_ms,
        "avg_verification_time_ms": summary.avg_verification_time_ms,
        "confusion_matrix": {
            "true_positives": summary.true_positives,
            "true_negatives": summary.true_negatives,
            "false_positives": summary.false_positives,
            "false_negatives": summary.false_negatives,
        },
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w") as f:
        json.dump(data, f, indent=2)
    print(f"\nResults saved to: {output_path}")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="verify-cbl Benchmark Runner")
    parser.add_argument("--compare", action="store_true", help="Compare engines")
    parser.add_argument("--quiet", "-q", action="store_true", help="Less verbose output")
    args = parser.parse_args()

    print("verify-cbl Benchmark Suite")
    print(f"   {len(BENCHMARK_CASES)} test cases across {len(set(c['category'] for c in BENCHMARK_CASES))} categories\n")

    if args.compare:
        results = run_comparison(verbose=not args.quiet)
        output_path = Path(__file__).parent / "results" / "comparison_results.json"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w") as f:
            json.dump(results, f, indent=2)
        print(f"\nResults saved to: {output_path}")
    else:
        summary = run_benchmark(verbose=not args.quiet)
        print_summary(summary)
        output_path = Path(__file__).parent / "results" / "benchmark_results.json"
        save_results(summary, output_path)
