"""Translation pipeline module.

This module provides a structured pipeline for COBOL to Java translation
with multiple phases: validation, parsing, generation, and verification.
"""

from verify_cbl.agent.pipeline.context import (
    PhaseResult,
    TranslationContext,
    VerificationContext,
)
from verify_cbl.agent.pipeline.phases import (
    BasePhase,
    ChainedCalculationDetector,
    CobolParsingPhase,
    CodeGenerationPhase,
    ErrorDiagnosisPhase,
    FormalVerificationPhase,
    PreValidationPhase,
    PromptBuildingPhase,
    SyntaxValidationPhase,
    TranslationPhase,
)

__all__ = [
    # Context
    "TranslationContext",
    "VerificationContext",
    "PhaseResult",
    # Phases
    "TranslationPhase",
    "BasePhase",
    "PreValidationPhase",
    "CobolParsingPhase",
    "PromptBuildingPhase",
    "CodeGenerationPhase",
    "SyntaxValidationPhase",
    "FormalVerificationPhase",
    "ErrorDiagnosisPhase",
    # Utilities
    "ChainedCalculationDetector",
]
