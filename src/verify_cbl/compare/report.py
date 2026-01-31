"""Comparison report generation.

This module generates comprehensive reports for COBOL/Java comparisons
in JSON, CSV, and PDF formats.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from verify_cbl.compare.fix_suggestions import (
    FixSuggestion,
    generate_all_suggestions,
)
from verify_cbl.compare.matcher import (
    MatchConfidence,
    MatchResult,
    VerificationDetail,
)


class DecimalEncoder(json.JSONEncoder):
    """JSON encoder that handles Decimal and Enum types."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return str(obj)
        if hasattr(obj, "name"):  # Enum
            return obj.name
        if hasattr(obj, "__dict__"):
            return {k: v for k, v in obj.__dict__.items() if not k.startswith("_")}
        return super().default(obj)


@dataclass
class CompareReport:
    """A comprehensive comparison report.

    Attributes:
        cobol_file: Path to COBOL source file.
        java_file: Path to Java source file.
        timestamp: Report generation time.
        summary: Summary statistics.
        matched_statements: List of matched statement pairs.
        drift_details: Details of detected drifts.
        fix_suggestions: Suggested fixes for drifts.
        unmatched_cobol: COBOL statements without Java matches.
        unmatched_java: Java statements without COBOL matches.
    """

    cobol_file: str
    java_file: str
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())
    summary: dict[str, Any] = field(default_factory=dict)
    matched_statements: list[dict[str, Any]] = field(default_factory=list)
    drift_details: list[dict[str, Any]] = field(default_factory=list)
    fix_suggestions: list[dict[str, Any]] = field(default_factory=list)
    unmatched_cobol: list[dict[str, Any]] = field(default_factory=list)
    unmatched_java: list[dict[str, Any]] = field(default_factory=list)


class CompareReportGenerator:
    """Generate comparison reports from match results.

    Example:
        >>> generator = CompareReportGenerator()
        >>> report = generator.generate(match_result, "source.cbl", "Target.java")
        >>> generator.save_json(report, "report.json")
    """

    def generate(
        self,
        match_result: MatchResult,
        cobol_file: str,
        java_file: str,
        transactions_per_year: int = 1_000_000,
    ) -> CompareReport:
        """Generate a comparison report.

        Args:
            match_result: The match and verification result.
            cobol_file: Path to COBOL source file.
            java_file: Path to Java source file.
            transactions_per_year: Estimated annual transaction volume.

        Returns:
            CompareReport with all analysis data.
        """
        report = CompareReport(
            cobol_file=cobol_file,
            java_file=java_file,
        )

        # Build summary
        report.summary = {
            **match_result.summary,
            "transactions_per_year": transactions_per_year,
            "estimated_annual_risk": self._calculate_annual_risk(
                match_result.verifications, transactions_per_year
            ),
        }

        # Build matched statements list
        for pair in match_result.matched_pairs:
            if pair.confidence != MatchConfidence.NONE:
                stmt_dict = {
                    "cobol_statement": pair.cobol_statement,
                    "cobol_line": pair.cobol_line,
                    "java_line": pair.java_line,
                    "java_expression": (
                        pair.java_statement.expression
                        if pair.java_statement
                        else None
                    ),
                    "confidence": pair.confidence.name,
                    "target_cobol": pair.target_cobol,
                    "target_java": pair.target_java,
                }
                report.matched_statements.append(stmt_dict)

        # Build drift details
        for detail in match_result.verifications:
            if detail.drift_detected:
                drift_dict = {
                    "cobol_statement": detail.matched_pair.cobol_statement,
                    "cobol_line": detail.matched_pair.cobol_line,
                    "java_line": detail.matched_pair.java_line,
                    "java_expression": (
                        detail.matched_pair.java_statement.expression
                        if detail.matched_pair.java_statement
                        else None
                    ),
                    "java_code": (
                        detail.matched_pair.java_statement.line_content
                        if detail.matched_pair.java_statement
                        else None
                    ),
                    "counter_example": (
                        {k: str(v) for k, v in detail.counter_example.items()}
                        if detail.counter_example
                        else None
                    ),
                    "cobol_result": (
                        str(detail.cobol_result)
                        if detail.cobol_result is not None
                        else None
                    ),
                    "java_result": (
                        str(detail.java_result)
                        if detail.java_result is not None
                        else None
                    ),
                    "drift_amount": (
                        str(detail.drift_amount)
                        if detail.drift_amount is not None
                        else None
                    ),
                    "verification_method": detail.verification_method,
                }
                report.drift_details.append(drift_dict)

        # Generate fix suggestions
        suggestions = generate_all_suggestions(match_result.verifications)
        for suggestion in suggestions:
            sugg_dict = {
                "fix_type": suggestion.fix_type.name,
                "description": suggestion.description,
                "original_code": suggestion.original_code,
                "suggested_code": suggestion.suggested_code,
                "line_number": suggestion.line_number,
                "confidence": suggestion.confidence,
                "explanation": suggestion.explanation,
                "impact": suggestion.impact,
            }
            report.fix_suggestions.append(sugg_dict)

        # Build unmatched lists
        for stmt, line in match_result.unmatched_cobol:
            report.unmatched_cobol.append({
                "statement": stmt,
                "line": line,
            })

        for java_stmt in match_result.unmatched_java:
            report.unmatched_java.append({
                "expression": java_stmt.expression,
                "line": java_stmt.line_number,
                "target": java_stmt.target,
            })

        return report

    def _calculate_annual_risk(
        self,
        verifications: list[VerificationDetail],
        transactions_per_year: int,
    ) -> dict[str, Any]:
        """Calculate estimated annual financial risk."""
        total_drift = Decimal("0")
        drift_count = 0
        max_drift = Decimal("0")

        for detail in verifications:
            if detail.drift_detected and detail.drift_amount is not None:
                drift_count += 1
                drift = abs(detail.drift_amount)
                total_drift += drift
                if drift > max_drift:
                    max_drift = drift

        if drift_count == 0:
            return {
                "total_potential_drift_per_transaction": "0",
                "max_single_drift": "0",
                "affected_statements": 0,
                "estimated_annual_risk_eur": "0",
                "risk_level": "NONE",
            }

        avg_drift = total_drift / drift_count
        annual_risk = avg_drift * transactions_per_year

        # Determine risk level
        if annual_risk >= 10000:
            risk_level = "CRITICAL"
        elif annual_risk >= 1000:
            risk_level = "HIGH"
        elif annual_risk >= 100:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"

        return {
            "total_potential_drift_per_transaction": str(total_drift),
            "avg_drift_per_statement": str(avg_drift),
            "max_single_drift": str(max_drift),
            "affected_statements": drift_count,
            "estimated_annual_risk_eur": str(annual_risk),
            "risk_level": risk_level,
        }

    def save_json(self, report: CompareReport, output_path: str | Path) -> Path:
        """Save report as JSON.

        Args:
            report: The comparison report.
            output_path: Output file path.

        Returns:
            Path to the saved file.
        """
        path = Path(output_path)

        data = {
            "cobol_file": report.cobol_file,
            "java_file": report.java_file,
            "timestamp": report.timestamp,
            "summary": report.summary,
            "matched_statements": report.matched_statements,
            "drift_details": report.drift_details,
            "fix_suggestions": report.fix_suggestions,
            "unmatched_cobol": report.unmatched_cobol,
            "unmatched_java": report.unmatched_java,
        }

        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, cls=DecimalEncoder)

        return path

    def save_csv(self, report: CompareReport, output_path: str | Path) -> Path:
        """Save drift details as CSV.

        Args:
            report: The comparison report.
            output_path: Output file path.

        Returns:
            Path to the saved file.
        """
        import csv

        path = Path(output_path)

        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)

            # Header
            writer.writerow([
                "COBOL Line",
                "COBOL Statement",
                "Java Line",
                "Java Expression",
                "Drift Amount",
                "COBOL Result",
                "Java Result",
                "Counter-Example",
                "Suggested Fix",
            ])

            # Data rows
            for i, drift in enumerate(report.drift_details):
                suggestion = (
                    report.fix_suggestions[i]["description"]
                    if i < len(report.fix_suggestions)
                    else ""
                )

                counter_ex = ""
                if drift.get("counter_example"):
                    counter_ex = ", ".join(
                        f"{k}={v}" for k, v in drift["counter_example"].items()
                    )

                writer.writerow([
                    drift.get("cobol_line", ""),
                    drift.get("cobol_statement", ""),
                    drift.get("java_line", ""),
                    drift.get("java_expression", ""),
                    drift.get("drift_amount", ""),
                    drift.get("cobol_result", ""),
                    drift.get("java_result", ""),
                    counter_ex,
                    suggestion,
                ])

        return path

    def format_console_report(self, report: CompareReport) -> str:
        """Format report for console output.

        Args:
            report: The comparison report.

        Returns:
            Formatted string for console display.
        """
        lines = []

        # Header
        lines.append("=" * 70)
        lines.append("COBOL vs JAVA COMPARISON REPORT")
        lines.append("=" * 70)
        lines.append(f"COBOL: {report.cobol_file}")
        lines.append(f"Java:  {report.java_file}")
        lines.append(f"Time:  {report.timestamp}")
        lines.append("")

        # Summary
        lines.append("SUMMARY")
        lines.append("-" * 40)
        summary = report.summary
        lines.append(f"  Total COBOL statements:  {summary.get('total_cobol', 0)}")
        lines.append(f"  Total Java statements:   {summary.get('total_java', 0)}")
        lines.append(f"  Matched pairs:           {summary.get('matched', 0)}")
        lines.append(f"  Equivalent:              {summary.get('equivalent', 0)}")
        lines.append(f"  Drift detected:          {summary.get('drift_detected', 0)}")
        lines.append(f"  Errors:                  {summary.get('errors', 0)}")
        lines.append("")

        # Risk assessment
        risk = summary.get("estimated_annual_risk", {})
        if risk:
            lines.append("RISK ASSESSMENT")
            lines.append("-" * 40)
            lines.append(f"  Risk level:              {risk.get('risk_level', 'N/A')}")
            lines.append(f"  Affected statements:     {risk.get('affected_statements', 0)}")
            lines.append(f"  Max single drift:        {risk.get('max_single_drift', '0')}")
            lines.append(f"  Est. annual risk (EUR):  {risk.get('estimated_annual_risk_eur', '0')}")
            lines.append("")

        # Drift details
        if report.drift_details:
            lines.append("DRIFT DETAILS")
            lines.append("-" * 40)
            for i, drift in enumerate(report.drift_details, 1):
                lines.append(f"\n  [{i}] Line {drift.get('cobol_line', '?')}: {drift.get('cobol_statement', '')}")
                lines.append(f"      Java line {drift.get('java_line', '?')}: {drift.get('java_code', '')}")
                if drift.get("counter_example"):
                    ce_str = ", ".join(
                        f"{k}={v}" for k, v in drift["counter_example"].items()
                    )
                    lines.append(f"      Counter-example: {ce_str}")
                lines.append(f"      COBOL: {drift.get('cobol_result', '?')}, Java: {drift.get('java_result', '?')}")
                lines.append(f"      Drift: {drift.get('drift_amount', '?')}")
            lines.append("")

        # Fix suggestions
        if report.fix_suggestions:
            lines.append("FIX SUGGESTIONS")
            lines.append("-" * 40)
            for i, fix in enumerate(report.fix_suggestions, 1):
                lines.append(f"\n  [{i}] {fix.get('description', '')}")
                lines.append(f"      Line {fix.get('line_number', '?')} (confidence: {fix.get('confidence', 0)}%)")
                lines.append(f"      Original:  {fix.get('original_code', '')}")
                lines.append(f"      Suggested: {fix.get('suggested_code', '')}")
            lines.append("")

        # Unmatched
        if report.unmatched_cobol:
            lines.append("UNMATCHED COBOL STATEMENTS")
            lines.append("-" * 40)
            for item in report.unmatched_cobol:
                lines.append(f"  Line {item.get('line', '?')}: {item.get('statement', '')}")
            lines.append("")

        if report.unmatched_java:
            lines.append("UNMATCHED JAVA STATEMENTS")
            lines.append("-" * 40)
            for item in report.unmatched_java:
                lines.append(f"  Line {item.get('line', '?')}: {item.get('target', '')} = {item.get('expression', '')}")
            lines.append("")

        lines.append("=" * 70)

        return "\n".join(lines)
