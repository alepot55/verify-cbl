"""Error diagnosis module for MigrationAgent.

This module provides a strategy-based approach to diagnosing translation errors,
enabling targeted self-correction prompts for the LLM.
"""

from verify_cbl.agent.diagnostics.base import (
    DiagnosticContext,
    DiagnosticResult,
    DiagnosticStrategy,
)
from verify_cbl.agent.diagnostics.diagnoser import ErrorDiagnoser
from verify_cbl.agent.diagnostics.strategies import (
    ChainedCalculationDiagnoser,
    LargeDriftDiagnoser,
    MissingOperandDiagnoser,
    ParseErrorDiagnoser,
    PennyDriftDiagnoser,
    SmallDriftDiagnoser,
    WrongVariableDiagnoser,
)

__all__ = [
    # Core types
    "DiagnosticContext",
    "DiagnosticResult",
    "DiagnosticStrategy",
    "ErrorDiagnoser",
    # Strategies
    "ParseErrorDiagnoser",
    "MissingOperandDiagnoser",
    "WrongVariableDiagnoser",
    "LargeDriftDiagnoser",
    "ChainedCalculationDiagnoser",
    "SmallDriftDiagnoser",
    "PennyDriftDiagnoser",
]
