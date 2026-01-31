"""Compare module for COBOL to Java verification.

This module provides automatic comparison of COBOL source files
with their Java translations, without requiring annotations.
"""

from verify_cbl.compare.matcher import (
    MatchedPair,
    MatchResult,
    StatementMatcher,
)
from verify_cbl.compare.fix_suggestions import (
    FixSuggestion,
    FixType,
    generate_fix_suggestion,
)
from verify_cbl.compare.report import (
    CompareReport,
    CompareReportGenerator,
)

__all__ = [
    "FixSuggestion",
    "FixType",
    "MatchedPair",
    "MatchResult",
    "StatementMatcher",
    "CompareReport",
    "CompareReportGenerator",
    "generate_fix_suggestion",
]
