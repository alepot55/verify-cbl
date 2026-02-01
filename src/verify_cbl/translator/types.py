"""
Translator type definitions.

Contains enums, dataclasses, and protocols for the translator module.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol, Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from verify_cbl.reporting import AuditRecord


# =============================================================================
# Progress Tracking
# =============================================================================


class ProgressPhase(str, Enum):
    """Translation phases for progress reporting."""

    SCANNING = "scanning"
    MAPPING = "mapping"
    PARSING = "parsing"
    TRANSLATING = "translating"
    VERIFYING = "verifying"
    GENERATING = "generating"
    COMPLETE = "complete"

    @property
    def description(self) -> str:
        """Human-readable description."""
        return {
            ProgressPhase.SCANNING: "Scanning DATA DIVISION",
            ProgressPhase.MAPPING: "Creating variable mappings",
            ProgressPhase.PARSING: "Parsing PROCEDURE DIVISION",
            ProgressPhase.TRANSLATING: "Translating statements",
            ProgressPhase.VERIFYING: "Verifying with Z3/Fuzzing",
            ProgressPhase.GENERATING: "Generating Java class",
            ProgressPhase.COMPLETE: "Translation complete",
        }.get(self, "Processing")

    @property
    def emoji(self) -> str:
        """Emoji for this phase."""
        return {
            ProgressPhase.SCANNING: "🔍",
            ProgressPhase.MAPPING: "🗺️",
            ProgressPhase.PARSING: "📋",
            ProgressPhase.TRANSLATING: "🔄",
            ProgressPhase.VERIFYING: "🧮",
            ProgressPhase.GENERATING: "📝",
            ProgressPhase.COMPLETE: "✅",
        }.get(self, "⏳")


@dataclass
class ProgressEvent:
    """Progress event for real-time feedback.

    Sent to the progress callback during translation to provide
    visibility into what's happening.
    """

    phase: ProgressPhase
    message: str
    current: int = 0  # Current item (e.g., statement 3)
    total: int = 0  # Total items (e.g., 10 statements)
    detail: str = ""  # Extra detail (e.g., COBOL statement text)
    verified: bool | None = None  # If verifying, was it successful?

    @property
    def progress_pct(self) -> float:
        """Progress percentage (0-100)."""
        if self.total == 0:
            return 0.0
        return (self.current / self.total) * 100


# Type alias for progress callback
ProgressCallback = Callable[[ProgressEvent], None]


class VerificationLevel(str, Enum):
    """Verification confidence level for translated statements.

    Provides clear indication of how much trust to place in each statement.
    """

    # Highest confidence - Z3 mathematical proof
    PROVEN = "proven"

    # High confidence - Z3 proof with hybrid fallback
    PROVEN_HYBRID = "proven_hybrid"

    # Medium confidence - Passed fuzzing (10k+ iterations)
    STATISTICAL = "statistical"

    # Low confidence - LLM translation, not verified
    LLM_UNVERIFIED = "llm_unverified"

    # No verification possible - continue with warning
    UNVERIFIED = "unverified"

    # Verification attempted but failed - requires manual review
    FAILED = "failed"

    @property
    def emoji(self) -> str:
        """Get emoji indicator for this level."""
        return {
            VerificationLevel.PROVEN: "✅",
            VerificationLevel.PROVEN_HYBRID: "✅",
            VerificationLevel.STATISTICAL: "📊",
            VerificationLevel.LLM_UNVERIFIED: "🤖",
            VerificationLevel.UNVERIFIED: "⚠️",
            VerificationLevel.FAILED: "❌",
        }.get(self, "❓")

    @property
    def description(self) -> str:
        """Human-readable description of this level."""
        return {
            VerificationLevel.PROVEN: "Z3 formal proof - mathematical certainty",
            VerificationLevel.PROVEN_HYBRID: "Z3 proof with hybrid verification",
            VerificationLevel.STATISTICAL: "Fuzzing (10k+ tests) - statistical confidence",
            VerificationLevel.LLM_UNVERIFIED: "LLM translation - not formally verified",
            VerificationLevel.UNVERIFIED: "Could not verify - proceed with caution",
            VerificationLevel.FAILED: "Verification failed - manual review required",
        }.get(self, "Unknown verification status")


@dataclass
class TranslatedBlock:
    """A translated Java code block with verification status."""

    java_code: str
    original_cobol: str
    verification_method: str  # "formal", "llm", "hybrid", etc.
    verification_level: VerificationLevel = VerificationLevel.UNVERIFIED
    was_verified: bool = False
    verification_passed: bool = False
    line_number: int = 0
    overflow_risk: bool = False
    error_message: str = ""  # Explanation of why verification failed

    @property
    def is_trusted(self) -> bool:
        """Returns True if this block has sufficient verification."""
        return self.verification_level in (
            VerificationLevel.PROVEN,
            VerificationLevel.PROVEN_HYBRID,
            VerificationLevel.STATISTICAL,
        )


@dataclass
class TranslationResult:
    """Result of translating a COBOL file."""

    success: bool
    java_code: str
    class_name: str
    source_file: str
    output_file: str
    blocks: list[TranslatedBlock] = field(default_factory=list)
    statements_total: int = 0
    statements_verified: int = 0
    statements_llm: int = 0
    verification_failures: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    audit_record: AuditRecord | None = None


class LLMProvider(Protocol):
    """Protocol for LLM providers."""

    def generate(self, prompt: str, context: dict | None = None) -> str: ...
    def reset(self) -> None: ...
