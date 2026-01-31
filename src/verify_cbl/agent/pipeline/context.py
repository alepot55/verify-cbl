"""Translation pipeline context.

This module defines the context objects that are passed through
the translation pipeline phases.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from verify_cbl.agent.errors import ErrorCategory
    from verify_cbl.agent.results import TranslationAttempt
    from verify_cbl.ir.expressions import Expression
    from verify_cbl.ir.types import Variable
    from verify_cbl.parsers.cobol import SymbolTable
    from verify_cbl.reporting import VerificationResult


@dataclass
class TranslationContext:
    """Context for the translation pipeline.

    Contains all information needed throughout the translation process.
    This object is passed through all phases and accumulates state.
    """

    # Input
    cobol_statement: str
    """The COBOL COMPUTE statement to translate."""

    cobol_vars: str
    """Variable definitions in format 'VAR:PIC,VAR2:PIC2'."""

    # Parsed COBOL
    cobol_symbols: "SymbolTable | None" = None
    """Symbol table with COBOL variable definitions."""

    cobol_expr: "Expression | None" = None
    """Parsed COBOL expression IR."""

    cobol_target: str | None = None
    """Target variable name from COMPUTE statement."""

    # Verification inputs
    shared_inputs: list["Variable"] = field(default_factory=list)
    """Variables for Z3 verification."""

    expected_vars: list[str] = field(default_factory=list)
    """Expected variable names for validation."""

    target_scale: int = 2
    """Decimal scale for the target variable."""

    has_rounded: bool = False
    """Whether COBOL statement uses ROUNDED keyword."""

    # Generation loop state
    current_attempt: int = 0
    """Current attempt number (1-based)."""

    max_attempts: int = 5
    """Maximum number of attempts."""

    last_java_code: str | None = None
    """Last generated Java code."""

    last_error_category: "ErrorCategory | None" = None
    """Error category from last failed attempt."""

    last_error_message: str | None = None
    """Error message from last failed attempt."""

    last_suggestions: list[str] = field(default_factory=list)
    """Suggestions from last failed attempt."""

    # Attempt history
    attempts: list["TranslationAttempt"] = field(default_factory=list)
    """History of all translation attempts."""

    # Chained calculation detection
    is_chained: bool = False
    """Whether this is a chained calculation."""

    chained_vars: list[str] = field(default_factory=list)
    """Intermediate variable names in chained calculation."""

    @property
    def expected_rounding_mode(self) -> str:
        """Expected Java rounding mode."""
        return "HALF_UP" if self.has_rounded else "DOWN"

    @property
    def is_first_attempt(self) -> bool:
        """Whether this is the first attempt."""
        return self.current_attempt == 1

    @property
    def has_previous_error(self) -> bool:
        """Whether there was a previous error."""
        return self.last_error_category is not None


@dataclass
class PhaseResult:
    """Result of a pipeline phase.

    Each phase returns this to indicate success/failure
    and any data to be passed to subsequent phases.
    """

    success: bool
    """Whether the phase succeeded."""

    error_message: str | None = None
    """Error message if phase failed."""

    should_continue: bool = True
    """Whether to continue to next phase."""

    should_retry: bool = False
    """Whether to retry the generation loop."""

    data: dict[str, Any] = field(default_factory=dict)
    """Additional data from the phase."""

    @classmethod
    def ok(cls, **data: Any) -> "PhaseResult":
        """Create a successful result."""
        return cls(success=True, data=data)

    @classmethod
    def fail(cls, message: str, should_continue: bool = False) -> "PhaseResult":
        """Create a failed result."""
        return cls(success=False, error_message=message, should_continue=should_continue)

    @classmethod
    def retry(cls, message: str) -> "PhaseResult":
        """Create a result that triggers retry."""
        return cls(success=False, error_message=message, should_retry=True)


@dataclass
class VerificationContext:
    """Context for the verification phase."""

    java_code: str
    """The Java code to verify."""

    java_expr: "Expression | None" = None
    """Parsed Java expression IR."""

    parse_error: str | None = None
    """Parse error message, if any."""

    verification_result: "VerificationResult | None" = None
    """Result from Z3/Fuzzer verification."""

    small_drift_accepted: bool = False
    """Whether small drift was accepted for chained calculation."""

    drift_warning: str | None = None
    """Warning message about accepted drift."""

    overflow_warning: str | None = None
    """Warning message about potential overflow."""
