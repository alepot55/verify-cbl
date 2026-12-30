"""Statement matcher for COBOL to Java comparison.

This module matches COBOL COMPUTE statements with Java arithmetic
statements based on:
- Target variable name mapping (WS-GROSS-PAY -> grossPay)
- Variable usage overlap
- Expression structure similarity
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum, auto

from verify_cbl.exact import GNUCOBOL, UNREAD, Field, Limits, check_statement, fields_of
from verify_cbl.exact.write import write_java
from verify_cbl.ir import RoundingMode
from verify_cbl.parsers.cobol import SymbolTable
from verify_cbl.scanners.data_division import ScanResult
from verify_cbl.scanners.java_extractor import (
    JavaArithmeticStatement,
    JavaExtractionResult,
    cobol_to_java_name,
    java_to_cobol_name,
)


class MatchConfidence(Enum):
    """Confidence level for statement matches."""

    HIGH = auto()  # Target variable matches exactly
    MEDIUM = auto()  # Variables overlap significantly
    LOW = auto()  # Some variables overlap
    NONE = auto()  # No match found


@dataclass
class MatchedPair:
    """A matched pair of COBOL and Java statements.

    Attributes:
        cobol_statement: The COBOL COMPUTE statement string.
        cobol_line: Line number in COBOL file.
        java_statement: The matched Java statement.
        java_line: Line number in Java file.
        confidence: Match confidence level.
        target_cobol: Target variable (COBOL name).
        target_java: Target variable (Java name).
        shared_vars: Variables used in both expressions.
    """

    cobol_statement: str
    cobol_line: int
    java_statement: JavaArithmeticStatement | None
    java_line: int | None
    confidence: MatchConfidence
    target_cobol: str
    target_java: str | None
    shared_vars: set[str] = field(default_factory=set)


@dataclass
class VerificationDetail:
    """Detailed verification result for a matched pair.

    Attributes:
        matched_pair: The matched COBOL/Java pair.
        is_equivalent: Whether expressions are equivalent.
        drift_detected: Whether penny drift was detected.
        counter_example: Counter-example if drift detected.
        cobol_result: COBOL expression result for counter-example.
        java_result: Java expression result for counter-example.
        drift_amount: Amount of drift (if detected).
        verification_method: What settled it: "algebra", "every input", "Z3" or "inputs tried".
        too_long: Whether the difference is there only because the result does not fit its field.
        proved_java: A line of Java that is proved the same, when the pair differs.
        error: Error message if verification failed.
    """

    matched_pair: MatchedPair
    is_equivalent: bool = False
    drift_detected: bool = False
    counter_example: dict[str, Decimal] | None = None
    cobol_result: Decimal | None = None
    java_result: Decimal | None = None
    drift_amount: Decimal | None = None
    verification_method: str = "unknown"
    error: str | None = None
    too_long: bool = False
    proved_java: str | None = None


@dataclass
class MatchResult:
    """Result of matching and verifying COBOL/Java statements.

    Attributes:
        matched_pairs: List of matched statement pairs.
        unmatched_cobol: COBOL statements without Java matches.
        unmatched_java: Java statements without COBOL matches.
        verifications: Verification results for each pair.
        summary: Summary statistics.
    """

    matched_pairs: list[MatchedPair] = field(default_factory=list)
    unmatched_cobol: list[tuple[str, int]] = field(default_factory=list)
    unmatched_java: list[JavaArithmeticStatement] = field(default_factory=list)
    verifications: list[VerificationDetail] = field(default_factory=list)
    summary: dict[str, int] = field(default_factory=dict)


class StatementMatcher:
    """Match COBOL COMPUTE statements with Java arithmetic statements.

    The matcher uses variable name mapping and expression analysis
    to find corresponding statements without requiring annotations.

    Example:
        >>> matcher = StatementMatcher()
        >>> result = matcher.match_and_verify(cobol_result, java_result)
        >>> for v in result.verifications:
        ...     if v.drift_detected:
        ...         print(f"Drift: {v.matched_pair.cobol_statement}")
    """

    # COBOL COMPUTE pattern
    COMPUTE_PATTERN = re.compile(
        r"COMPUTE\s+([A-Z][A-Z0-9\-]*)\s+(ROUNDED\s+)?=\s*(.+?)\s*\.(?:\s|$)",
        re.IGNORECASE,
    )

    def __init__(
        self,
        z3_timeout_ms: int = 2000,
        fuzzing_iterations: int = 10_000,
        java_rounding: RoundingMode | str | None = None,
        dialect: str = GNUCOBOL,
        assume_fits: bool = False,
    ) -> None:
        """Initialize the matcher.

        Args:
            z3_timeout_ms: Timeout for each call to Z3.
            fuzzing_iterations: How many inputs to try before looking for a proof.
            java_rounding: What the program does later to a line of Java that does not round.
            dialect: The rules for a COBOL result in the middle, as in `check_statement`.
            assume_fits: Whether to take for granted that every result fits its field.
        """
        self.z3_timeout_ms = z3_timeout_ms
        self.fuzzing_iterations = fuzzing_iterations
        self.java_rounding = java_rounding
        self.dialect = dialect
        self.assume_fits = assume_fits

    def match_statements(
        self,
        cobol_result: ScanResult,
        java_result: JavaExtractionResult,
        cobol_statements: list[tuple[str, int]],
    ) -> list[MatchedPair]:
        """Match COBOL statements with Java statements.

        Args:
            cobol_result: Scanned COBOL file result.
            java_result: Extracted Java file result.
            cobol_statements: List of (statement, line_number) tuples.

        Returns:
            List of matched pairs.
        """
        matched: list[MatchedPair] = []
        used_java: set[int] = set()

        for cobol_stmt, cobol_line in cobol_statements:
            # Parse COBOL statement to get target variable
            compute_match = self.COMPUTE_PATTERN.search(cobol_stmt)
            if not compute_match:
                continue

            target_cobol = compute_match.group(1).upper()
            target_java = cobol_to_java_name(target_cobol)

            # Find best matching Java statement
            best_match: JavaArithmeticStatement | None = None
            best_confidence = MatchConfidence.NONE
            best_shared_vars: set[str] = set()

            for java_stmt in java_result.statements:
                if java_stmt.line_number in used_java:
                    continue

                # Check target variable match
                java_target_cobol = java_to_cobol_name(java_stmt.target)

                confidence = MatchConfidence.NONE
                shared_vars: set[str] = set()

                if java_target_cobol == target_cobol:
                    confidence = MatchConfidence.HIGH
                    shared_vars = java_stmt.inferred_cobol_vars
                else:
                    # Check variable overlap
                    cobol_vars = self._extract_cobol_vars(cobol_stmt)
                    shared_vars = cobol_vars & java_stmt.inferred_cobol_vars

                    overlap_ratio = len(shared_vars) / max(
                        len(cobol_vars), len(java_stmt.inferred_cobol_vars), 1
                    )

                    if overlap_ratio >= 0.7:
                        confidence = MatchConfidence.MEDIUM
                    elif overlap_ratio >= 0.3:
                        confidence = MatchConfidence.LOW

                if confidence.value < best_confidence.value:  # Lower is better
                    best_confidence = confidence
                    best_match = java_stmt
                    best_shared_vars = shared_vars

            if best_match and best_confidence != MatchConfidence.NONE:
                used_java.add(best_match.line_number)
                matched.append(
                    MatchedPair(
                        cobol_statement=cobol_stmt,
                        cobol_line=cobol_line,
                        java_statement=best_match,
                        java_line=best_match.line_number,
                        confidence=best_confidence,
                        target_cobol=target_cobol,
                        target_java=best_match.target,
                        shared_vars=best_shared_vars,
                    )
                )
            else:
                # No match found
                matched.append(
                    MatchedPair(
                        cobol_statement=cobol_stmt,
                        cobol_line=cobol_line,
                        java_statement=None,
                        java_line=None,
                        confidence=MatchConfidence.NONE,
                        target_cobol=target_cobol,
                        target_java=None,
                    )
                )

        return matched

    def verify_pair(
        self,
        pair: MatchedPair,
        cobol_symbols: SymbolTable,
    ) -> VerificationDetail:
        """Verify a matched pair for equivalence.

        Args:
            pair: The matched statement pair.
            cobol_symbols: COBOL symbol table.

        Returns:
            Verification detail with result and counter-example.
        """
        if pair.java_statement is None:
            return VerificationDetail(
                matched_pair=pair,
                error="No Java statement matched",
            )

        rounding = self.java_rounding
        limits = Limits(tries=self.fuzzing_iterations, solver_seconds=self.z3_timeout_ms / 1000)
        fields = fields_of(cobol_symbols)
        try:
            check = check_statement(
                pair.cobol_statement,
                pair.java_statement.line_content,
                fields,
                dialect=self.dialect,
                java_rounding=rounding.name if isinstance(rounding, RoundingMode) else rounding,
                guess=False,
                limits=limits,
            )
        except UNREAD as e:
            return VerificationDetail(matched_pair=pair, error=str(e))
        result = check.result(self.assume_fits)
        detail = VerificationDetail(
            matched_pair=pair,
            is_equivalent=result.is_equivalent,
            drift_detected=not result.is_equivalent and not result.is_unknown,
            verification_method=str(result.z3_statistics["how"]),
            too_long=check.overflow is not None and not self.assume_fits,
        )
        if result.counter_example:
            ce = result.counter_example
            detail.counter_example = ce.inputs
            detail.cobol_result = ce.output_a
            detail.java_result = ce.output_b
            detail.drift_amount = ce.difference
            detail.proved_java = self._proved(pair.cobol_statement, fields, limits)
        return detail

    def _proved(self, cobol: str, fields: Mapping[str, Field], limits: Limits) -> str | None:
        try:
            written = write_java(
                cobol, fields, dialect=self.dialect, drop_digits=not self.assume_fits, limits=limits
            )
        except UNREAD:
            return None
        return written.java if written else None

    def match_and_verify(
        self,
        cobol_result: ScanResult,
        java_result: JavaExtractionResult,
        cobol_statements: list[tuple[str, int]],
    ) -> MatchResult:
        """Match statements and verify all pairs.

        Args:
            cobol_result: Scanned COBOL file result.
            java_result: Extracted Java file result.
            cobol_statements: List of (statement, line_number) tuples.

        Returns:
            Complete match and verification result.
        """
        # Match statements
        matched_pairs = self.match_statements(
            cobol_result, java_result, cobol_statements
        )

        result = MatchResult(matched_pairs=matched_pairs)

        # Find unmatched statements
        matched_java_lines = {
            p.java_line for p in matched_pairs if p.java_line is not None
        }
        result.unmatched_java = [
            stmt
            for stmt in java_result.statements
            if stmt.line_number not in matched_java_lines
        ]

        result.unmatched_cobol = [
            (p.cobol_statement, p.cobol_line)
            for p in matched_pairs
            if p.confidence == MatchConfidence.NONE
        ]

        # Verify each matched pair
        equivalent = 0
        drift = 0
        errors = 0
        undecided = 0

        for pair in matched_pairs:
            if pair.confidence != MatchConfidence.NONE:
                detail = self.verify_pair(pair, cobol_result.symbol_table)
                result.verifications.append(detail)

                if detail.error:
                    errors += 1
                elif detail.is_equivalent:
                    equivalent += 1
                elif detail.drift_detected:
                    drift += 1
                else:
                    undecided += 1

        result.summary = {
            "total_cobol": len(cobol_statements),
            "total_java": len(java_result.statements),
            "matched": len([p for p in matched_pairs if p.confidence != MatchConfidence.NONE]),
            "unmatched_cobol": len(result.unmatched_cobol),
            "unmatched_java": len(result.unmatched_java),
            "equivalent": equivalent,
            "drift_detected": drift,
            "undecided": undecided,
            "errors": errors,
        }

        return result

    def _extract_cobol_vars(self, statement: str) -> set[str]:
        """Extract variable names from COBOL statement."""
        vars_set: set[str] = set()
        # Find all uppercase identifiers with dashes
        for match in re.finditer(r"[A-Z][A-Z0-9\-]+", statement.upper()):
            name = match.group()
            # Skip keywords
            if name not in {"COMPUTE", "ROUNDED", "TO", "MOVE", "IF", "THEN", "ELSE"}:
                vars_set.add(name)
        return vars_set
