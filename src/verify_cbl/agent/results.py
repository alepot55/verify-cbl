"""
Translation Result Types.

Defines dataclasses for tracking translation attempts and results.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from verify_cbl.reporting import VerificationMethod, VerificationResult


@dataclass
class TranslationAttempt:
    """Record of a single translation attempt."""

    attempt_number: int
    java_code: str
    verification_result: VerificationResult | None = None
    error_message: str | None = None


@dataclass
class TranslationResult:
    """Final result of the translation process."""

    success: bool
    java_code: str | None
    attempts: list[TranslationAttempt] = field(default_factory=list)
    total_attempts: int = 0
    final_method: VerificationMethod | None = None
    overflow_warning: str | None = None
    error_message: str | None = None

    @property
    def was_self_corrected(self) -> bool:
        """True if the agent had to self-correct after initial failure."""
        return self.success and self.total_attempts > 1

    @property
    def has_overflow_risk(self) -> bool:
        """True if overflow was detected as possible."""
        return self.overflow_warning is not None
