"""
Verification engine module.

Provides both formal (Z3) and statistical (fuzzing) verification,
plus a hybrid approach that combines both.
"""

from verify_cbl.engine.fuzzing import FuzzingEngine
from verify_cbl.engine.hybrid import HybridConfig, HybridEngine
from verify_cbl.engine.strategies import (
    DecimalStrategy,
    Float64Strategy,
    TypeStrategy,
    get_strategy,
)
from verify_cbl.engine.symbolic import OverflowCheckResult, SymbolicEngine

__all__ = [
    "SymbolicEngine",
    "OverflowCheckResult",
    "FuzzingEngine",
    "HybridEngine",
    "HybridConfig",
    "TypeStrategy",
    "DecimalStrategy",
    "Float64Strategy",
    "get_strategy",
]
