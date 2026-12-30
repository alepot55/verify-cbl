"""Looks at the COBOL alone: where can a translation of this statement go wrong?"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from verify_cbl import __version__
from verify_cbl.exact import (
    GNUCOBOL,
    IBM,
    UNREAD,
    Answer,
    Check,
    Field,
    Limits,
    check_cobol,
    fields_of,
)
from verify_cbl.exact.write import write_java
from verify_cbl.parsers import find_computes
from verify_cbl.scanners import DataDivisionScanner

_MOVE = re.compile(r"\bMOVE\s+[\w.-]+\s+TO\s+[\w-]+(?=[\s.]|$)", re.IGNORECASE)
_ROUNDED = re.compile(
    r"\s+ROUNDED(?:\s+MODE\s+(?:IS\s+)?[\w-]+)?(?=[\s,=.]|$)", re.IGNORECASE
)


def without_rounded(statement: str) -> str:
    """The same statement, cutting the result."""
    return _ROUNDED.sub("", statement)


def audit_source(source: str, limits: Limits | None = None) -> dict[str, Any]:
    """Each COMPUTE and MOVE of a source, with what a translation has to take care of."""
    fields = fields_of(DataDivisionScanner().scan_content(source).symbol_table)
    found = [("COMPUTE", text) for text, _ in find_computes(source)]
    found += [("MOVE", m[0] + ".") for m in _MOVE.finditer(source)]
    results = [
        {"id": n, "type": kind, **audit_statement(text, fields, limits)}
        for n, (kind, text) in enumerate(found, 1)
    ]
    return {
        "metadata": {
            "tool": "verify-cbl",
            "version": __version__,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        },
        "summary": summary_of(results),
        "results": results,
    }


def summary_of(results: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total_statements": len(results),
        "verified": sum(r["status"] == "verified" for r in results),
        "drift_detected": sum(r["drift_detected"] for r in results),
        "too_long_for_the_field": sum(r["overflow"] is not None for r in results),
        "ibm_differs": sum(r["ibm_differs"] is not None for r in results),
        "with_proved_java": sum(r["java"] is not None for r in results),
        "errors": sum(r["status"] == "error" for r in results),
    }


def audit_statement(
    statement: str, fields: dict[str, Field], limits: Limits | None = None
) -> dict[str, Any]:
    """One statement.

    `drift_detected` says that rounding matters: Java that cuts the result gives another amount.
    `overflow` is an input where the result is too long for its field and COBOL drops digits.
    `ibm_differs` is an input where IBM and GnuCOBOL give different amounts.
    `java` is a line proved the same as the statement wherever the result fits.
    """
    out: dict[str, Any] = {
        "statement": statement, "status": "verified", "drift_detected": False,
        "counter_example": None, "overflow": None, "ibm_differs": None, "java": None,
        "assumed": [], "notes": [], "time_ms": 0.0,
    }  # fmt: skip

    def ask(question: Callable[[], Check]) -> Check | None:
        try:
            answer = question()
        except UNREAD as e:
            out["notes"].append(str(e))
            return None
        out["time_ms"] = round(out["time_ms"] + answer.verdict.seconds * 1000, 1)
        if answer.verdict.answer is Answer.UNKNOWN:
            out["status"] = "unknown"
        return answer

    cut = ask(lambda: check_cobol(statement, without_rounded(statement), fields, limits=limits))
    if cut is None:
        out["status"], out["error"] = "error", out["notes"].pop()
        return out
    out["assumed"] = list(cut.assumed)
    out["counter_example"] = example(cut)
    out["drift_detected"] = out["counter_example"] is not None
    other = ask(
        lambda: check_cobol(statement, statement, fields, dialects=(GNUCOBOL, IBM), limits=limits)
    )
    out["ibm_differs"] = other and example(other, "ibm_output")
    try:
        written = write_java(statement, fields, limits=limits)
    except UNREAD as e:
        out["notes"].append(str(e))
        return out
    if written is not None:
        out["java"] = written.java
        too_long = written.check.overflow
        if too_long is not None and too_long.answer is Answer.DIFFERENT:
            out["overflow"] = _values(written.check, "java_output")
    return out


def example(check: Check, right: str = "java_output") -> dict[str, Any] | None:
    """The input where the two differ, as text."""
    return _values(check, right, fits=True) if check.verdict.answer is Answer.DIFFERENT else None


def _values(check: Check, right: str, fits: bool = False) -> dict[str, Any]:
    found = check.result(assume_fits=fits).counter_example
    assert found is not None
    return {
        "inputs": {k: f"{v:f}" for k, v in found.inputs.items()},
        "cobol_output": f"{found.output_a:f}",
        right: None if found.output_b is None else f"{found.output_b:f}",
    }


def write_report(report: dict[str, Any], path: Path, format_: str = "json") -> None:
    """Saves the report as json, csv, pdf or a short text."""
    if format_ == "json":
        path.write_text(json.dumps(report, indent=2))
    elif format_ == "csv":
        columns = [
            "id", "type", "statement", "status", "drift_detected", "overflow", "ibm_differs", "java",
        ]  # fmt: skip
        with path.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(columns)
            for r in report["results"]:
                row = [r[c] for c in columns]
                writer.writerow([json.dumps(v) if isinstance(v, dict) else v for v in row])
    elif format_ == "pdf":
        from verify_cbl.reporting import generate_pdf_report

        generate_pdf_report(report, path)
    elif format_ == "summary":
        lines = [f"{k.replace('_', ' ').capitalize()}: {v}" for k, v in report["summary"].items()]
        path.write_text("\n".join(lines) + "\n")
    else:
        raise ValueError(f"unknown format {format_!r}: json, csv, pdf or summary")
