"""
Verification result models.

These classes represent the output of the symbolic verification engine.
"""

from decimal import Decimal
from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict


class Severity(str, Enum):
    """Severity level of a verification finding."""

    CRITICAL = "critical"  # Divergence found that affects financial accuracy
    WARNING = "warning"  # Potential issue that may need investigation
    INFO = "info"  # Informational finding


class VerificationMethod(str, Enum):
    """Method used for verification."""

    FORMAL = "formal"  # Z3 formal proof
    FUZZING = "fuzzing"  # Monte Carlo fuzzing
    HYBRID = "hybrid"  # Hybrid (Z3 attempted, fell back to fuzzing)


class CounterExample(BaseModel):
    """
    A concrete input that causes the two expressions to diverge.

    This is the "proof" that penny drift exists for the given scenario.
    """

    model_config = ConfigDict(frozen=True)

    inputs: dict[str, Decimal]
    output_a: Decimal
    output_b: Decimal

    @property
    def difference(self) -> Decimal:
        """Absolute difference between the two outputs."""
        return abs(self.output_a - self.output_b)

    @property
    def difference_cents(self) -> int:
        """Difference expressed in cents (hundredths)."""
        return int(self.difference * 100)

    def describe(self) -> str:
        """Human-readable description of the counter-example."""
        inputs_str = ", ".join(f"{k}={v}" for k, v in self.inputs.items())
        return (
            f"Inputs: {inputs_str}\n"
            f"  Output A: {self.output_a}\n"
            f"  Output B: {self.output_b}\n"
            f"  Drift: {self.difference} ({self.difference_cents} cents)"
        )


class VerificationResult(BaseModel):
    """
    Result of a symbolic equivalence verification.

    is_equivalent=True means Z3 proved UNSAT (no counter-example exists).
    is_equivalent=False means Z3 found SAT (counter-example found).
    is_unknown=True means Z3 timed out or couldn't determine (UNKNOWN).
    """

    model_config = ConfigDict(frozen=True)

    is_equivalent: bool
    is_unknown: bool = False
    counter_example: CounterExample | None = None
    severity: Severity = Severity.INFO
    verification_time_ms: float = 0.0
    z3_statistics: dict[str, Any] = {}
    expression_a_repr: str = ""
    expression_b_repr: str = ""
    method: VerificationMethod = VerificationMethod.FORMAL
    fuzzing_iterations: int = 0  # Number of fuzzing iterations if method is FUZZING

    @classmethod
    def equivalent(
        cls,
        time_ms: float = 0.0,
        stats: dict[str, Any] | None = None,
        expr_a: str = "",
        expr_b: str = "",
        method: VerificationMethod = VerificationMethod.FORMAL,
        fuzzing_iterations: int = 0,
    ) -> "VerificationResult":
        """Factory for creating an UNSAT (equivalent) result."""
        return cls(
            is_equivalent=True,
            severity=Severity.INFO,
            verification_time_ms=time_ms,
            z3_statistics=stats or {},
            expression_a_repr=expr_a,
            expression_b_repr=expr_b,
            method=method,
            fuzzing_iterations=fuzzing_iterations,
        )

    @classmethod
    def divergent(
        cls,
        counter_example: CounterExample,
        time_ms: float = 0.0,
        stats: dict[str, Any] | None = None,
        expr_a: str = "",
        expr_b: str = "",
        method: VerificationMethod = VerificationMethod.FORMAL,
        fuzzing_iterations: int = 0,
    ) -> "VerificationResult":
        """Factory for creating a SAT (divergent) result."""
        # Determine severity based on drift magnitude
        drift_cents = counter_example.difference_cents
        if drift_cents >= 1:
            severity = Severity.CRITICAL
        elif counter_example.difference > 0:
            severity = Severity.WARNING
        else:
            severity = Severity.INFO

        return cls(
            is_equivalent=False,
            counter_example=counter_example,
            severity=severity,
            verification_time_ms=time_ms,
            z3_statistics=stats or {},
            expression_a_repr=expr_a,
            expression_b_repr=expr_b,
            method=method,
            fuzzing_iterations=fuzzing_iterations,
        )

    @classmethod
    def unknown(
        cls,
        time_ms: float = 0.0,
        stats: dict[str, Any] | None = None,
        expr_a: str = "",
        expr_b: str = "",
        method: VerificationMethod = VerificationMethod.FORMAL,
    ) -> "VerificationResult":
        """Factory for creating an UNKNOWN (timeout/undecidable) result."""
        return cls(
            is_equivalent=False,
            is_unknown=True,
            severity=Severity.WARNING,
            verification_time_ms=time_ms,
            z3_statistics=stats or {},
            expression_a_repr=expr_a,
            expression_b_repr=expr_b,
            method=method,
        )

    def describe(self) -> str:
        """Human-readable description of the verification result."""
        if self.is_unknown:
            return (
                f"? UNKNOWN (timeout or undecidable)\n"
                f"  Z3 could not determine equivalence within timeout.\n"
                f"  Expression A: {self.expression_a_repr}\n"
                f"  Expression B: {self.expression_b_repr}\n"
                f"  Verification time: {self.verification_time_ms:.2f}ms"
            )
        elif self.is_equivalent:
            return (
                f"✓ EQUIVALENT (UNSAT)\n"
                f"  No counter-example exists within constraints.\n"
                f"  Verification time: {self.verification_time_ms:.2f}ms"
            )
        else:
            return (
                f"✗ DIVERGENT (SAT) - Severity: {self.severity.value.upper()}\n"
                f"  Expression A: {self.expression_a_repr}\n"
                f"  Expression B: {self.expression_b_repr}\n"
                f"  Counter-example:\n"
                f"    {self.counter_example.describe() if self.counter_example else 'N/A'}\n"
                f"  Verification time: {self.verification_time_ms:.2f}ms"
            )
