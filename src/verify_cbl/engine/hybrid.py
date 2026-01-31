"""
Hybrid verification engine with optimizations.

Combines multiple verification strategies:
1. Z3 SMT solver (formal verification)
2. Fuzzing fallback (when Z3 times out)
3. Result caching (for repeated patterns)
4. Parallel verification (for batch operations)
"""

from __future__ import annotations

import hashlib
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from decimal import Decimal

from verify_cbl.ir import Expression, Variable
from verify_cbl.reporting import VerificationResult

from .fuzzing import FuzzingEngine, RoundingFuzzer
from .symbolic import SymbolicEngine


@dataclass
class HybridConfig:
    """Configuration for the hybrid engine."""

    # Z3 settings
    z3_timeout_ms: int = 2000  # Reduced from 5000 for faster fallback
    z3_enabled: bool = True

    # Fuzzing settings
    fuzzing_enabled: bool = True
    fuzzing_iterations: int = 50_000  # Reduced for faster results
    fuzzing_tolerance: Decimal = Decimal("0.01")

    # Caching
    cache_enabled: bool = True
    cache_max_size: int = 1000

    # Parallelism
    parallel_enabled: bool = True
    max_workers: int = 4


class HybridEngine:
    """
    Optimized verification engine combining multiple strategies.

    Strategy order:
    1. Check cache for previously verified expression pairs
    2. Try Z3 with reduced timeout
    3. Fall back to fuzzing if Z3 times out
    4. Cache results for future queries
    """

    def __init__(self, config: HybridConfig | None = None):
        self.config = config or HybridConfig()

        # Initialize sub-engines
        self._z3_engine = SymbolicEngine(
            timeout_ms=self.config.z3_timeout_ms
        ) if self.config.z3_enabled else None

        # Use RoundingFuzzer for comparing expressions with different rounding modes
        # (HALF_UP vs DOWN), which is the main COBOL→Java verification use case
        self._fuzzing_engine = RoundingFuzzer(
            num_iterations=self.config.fuzzing_iterations,
        ) if self.config.fuzzing_enabled else None

        # Simple dict cache (in production, use LRU or Redis)
        self._cache: dict[str, VerificationResult] = {}

        # Stats
        self._stats = {
            "cache_hits": 0,
            "z3_success": 0,
            "z3_timeout": 0,
            "fuzzing_fallback": 0,
            "total_verifications": 0,
        }

    @property
    def stats(self) -> dict:
        """Get engine statistics."""
        return self._stats.copy()

    def _cache_key(
        self,
        expr_a: Expression,
        expr_b: Expression,
        variables: list[Variable],
    ) -> str:
        """Generate cache key from expression pair."""
        content = f"{repr(expr_a)}|{repr(expr_b)}|{[repr(v) for v in variables]}"
        return hashlib.md5(content.encode()).hexdigest()

    def verify_equivalence(
        self,
        expr_a: Expression,
        expr_b: Expression,
        shared_inputs: list[Variable],
    ) -> VerificationResult:
        """
        Verify expression equivalence with optimizations.
        """
        self._stats["total_verifications"] += 1
        start_time = time.perf_counter()

        # 1. Check cache
        cache_key = None
        if self.config.cache_enabled:
            cache_key = self._cache_key(expr_a, expr_b, shared_inputs)
            if cache_key in self._cache:
                self._stats["cache_hits"] += 1
                cached = self._cache[cache_key]
                # Return cached result
                return cached

        # 2. Try Z3 first
        result = None
        if self._z3_engine:
            result = self._z3_engine.verify_equivalence(
                expr_a, expr_b, shared_inputs
            )

            if not result.is_unknown:
                self._stats["z3_success"] += 1
                if self.config.cache_enabled and cache_key:
                    self._cache[cache_key] = result
                return result
            else:
                self._stats["z3_timeout"] += 1

        # 3. Fall back to fuzzing
        if self._fuzzing_engine and (result is None or result.is_unknown):
            self._stats["fuzzing_fallback"] += 1

            result = self._fuzzing_engine.verify_equivalence(
                expr_a, expr_b, shared_inputs
            )

            # Fuzzing result already has correct format
            if self.config.cache_enabled and cache_key:
                self._cache[cache_key] = result

            return result

        elapsed = (time.perf_counter() - start_time) * 1000
        return VerificationResult.unknown(
            time_ms=elapsed,
            expr_a=repr(expr_a),
            expr_b=repr(expr_b),
        )

    def verify_batch(
        self,
        cases: list[tuple[Expression, Expression, list[Variable]]],
    ) -> list[VerificationResult]:
        """Verify multiple expression pairs in parallel."""
        if not self.config.parallel_enabled or len(cases) <= 1:
            return [
                self.verify_equivalence(a, b, inputs)
                for a, b, inputs in cases
            ]

        results = []
        with ThreadPoolExecutor(max_workers=self.config.max_workers) as executor:
            futures = [
                executor.submit(self.verify_equivalence, a, b, inputs)
                for a, b, inputs in cases
            ]
            results = [f.result() for f in futures]

        return results

    def clear_cache(self) -> None:
        """Clear the result cache."""
        self._cache.clear()

    def reset_stats(self) -> None:
        """Reset statistics counters."""
        self._stats = {
            "cache_hits": 0,
            "z3_success": 0,
            "z3_timeout": 0,
            "fuzzing_fallback": 0,
            "total_verifications": 0,
        }


_default_engine: HybridEngine | None = None


def get_hybrid_engine(config: HybridConfig | None = None) -> HybridEngine:
    """Get or create the default hybrid engine."""
    global _default_engine
    if _default_engine is None or config is not None:
        _default_engine = HybridEngine(config)
    return _default_engine
