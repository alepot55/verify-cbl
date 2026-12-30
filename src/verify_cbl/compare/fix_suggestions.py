"""Fix suggestions for penny drift.

This module generates code suggestions to fix detected penny drift
between COBOL and Java expressions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum, auto

from verify_cbl.compare.matcher import VerificationDetail
from verify_cbl.scanners.java_extractor import JavaArithmeticStatement


class FixType(Enum):
    """Type of fix suggestion."""

    ADD_ROUNDING = auto()  # Add setScale with HALF_UP
    CHANGE_ROUNDING = auto()  # Change existing rounding mode
    USE_BIGDECIMAL = auto()  # Replace double with BigDecimal
    ADD_SCALE = auto()  # Add explicit scale to operation
    MANUAL_REVIEW = auto()  # Requires manual review


@dataclass
class FixSuggestion:
    """A suggested fix for penny drift.

    Attributes:
        fix_type: Type of fix.
        description: Human-readable description.
        original_code: Original Java code.
        suggested_code: Suggested fixed code.
        line_number: Line number in Java file.
        confidence: Confidence that this fix is correct (0-100).
        explanation: Detailed explanation of the fix.
        impact: Estimated impact description.
    """

    fix_type: FixType
    description: str
    original_code: str
    suggested_code: str
    line_number: int
    confidence: int = 80
    explanation: str = ""
    impact: str = ""


def generate_fix_suggestion(
    detail: VerificationDetail,
) -> FixSuggestion | None:
    """Generate a fix suggestion for detected drift.

    Args:
        detail: Verification detail with drift information.

    Returns:
        FixSuggestion if a fix can be suggested, None otherwise.
    """
    if not detail.drift_detected:
        return None

    if detail.matched_pair.java_statement is None:
        return None

    java_stmt = detail.matched_pair.java_statement
    cobol_stmt = detail.matched_pair.cobol_statement

    # Check if COBOL uses ROUNDED
    uses_rounded = "ROUNDED" in cobol_stmt.upper()

    # Determine fix type based on Java code analysis
    if java_stmt.is_bigdecimal:
        if java_stmt.rounding_mode:
            # Already has rounding, but wrong mode
            fix = _suggest_change_rounding(detail, java_stmt, uses_rounded)
        else:
            # BigDecimal without rounding
            fix = _suggest_add_rounding(detail, java_stmt, uses_rounded)
    else:
        # Primitive arithmetic (double/float)
        fix = _suggest_use_bigdecimal(detail, java_stmt, uses_rounded)
    if detail.proved_java:
        fix.suggested_code = _in_place(java_stmt.line_content, detail.proved_java)
        fix.confidence = 100
        fix.description = "Replace with a line that is proved the same as the COBOL"
    return fix


def _in_place(original: str, proved: str) -> str:
    """The proved value, assigned to what the original line assigns."""
    before, equals, _ = original.partition("=")
    if not equals:
        return proved
    before = re.sub(r"\b(?:double|float|int|long)\b", "BigDecimal", before.strip())
    return f"{before} = {proved.partition('=')[2].strip()}"


def _suggest_add_rounding(
    detail: VerificationDetail,
    java_stmt: JavaArithmeticStatement,
    uses_rounded: bool,
) -> FixSuggestion:
    """Suggest adding setScale with HALF_UP rounding."""
    original = java_stmt.line_content
    target = java_stmt.target

    # Build suggested code
    # Find the expression part after '='
    match = re.search(r"=\s*(.+?)\s*;", original)
    if match:
        expression = match.group(1)

        # Check if expression already ends with setScale
        if "setScale" not in expression:
            suggested = original.replace(
                expression + ";",
                f"{expression}.setScale(2, RoundingMode.HALF_UP);",
            )
        else:
            # setScale exists but maybe without proper rounding
            suggested = re.sub(
                r"setScale\s*\([^)]+\)",
                "setScale(2, RoundingMode.HALF_UP)",
                original,
            )
    else:
        # Fallback: add setScale at the end
        suggested = original.rstrip(";") + ".setScale(2, RoundingMode.HALF_UP);"

    # Generate explanation
    explanation = _generate_explanation(detail, uses_rounded)
    impact = _generate_impact(detail)

    return FixSuggestion(
        fix_type=FixType.ADD_ROUNDING,
        description="Add HALF_UP rounding to match COBOL ROUNDED behavior",
        original_code=original,
        suggested_code=suggested,
        line_number=java_stmt.line_number,
        confidence=90 if uses_rounded else 70,
        explanation=explanation,
        impact=impact,
    )


def _suggest_change_rounding(
    detail: VerificationDetail,
    java_stmt: JavaArithmeticStatement,
    uses_rounded: bool,
) -> FixSuggestion:
    """Suggest changing rounding mode to HALF_UP."""
    original = java_stmt.line_content
    current_mode = java_stmt.rounding_mode or "DOWN"

    # Replace the rounding mode
    suggested = re.sub(
        r"RoundingMode\.\w+",
        "RoundingMode.HALF_UP",
        original,
    )

    explanation = _generate_explanation(detail, uses_rounded)
    explanation += f"\n\nCurrent rounding mode: {current_mode}"
    explanation += "\nCOBOL ROUNDED uses HALF_UP (round half away from zero)."

    impact = _generate_impact(detail)

    return FixSuggestion(
        fix_type=FixType.CHANGE_ROUNDING,
        description=f"Change rounding from {current_mode} to HALF_UP",
        original_code=original,
        suggested_code=suggested,
        line_number=java_stmt.line_number,
        confidence=95 if uses_rounded else 75,
        explanation=explanation,
        impact=impact,
    )


def _suggest_use_bigdecimal(
    detail: VerificationDetail,
    java_stmt: JavaArithmeticStatement,
    uses_rounded: bool,
) -> FixSuggestion:
    """Suggest replacing double arithmetic with BigDecimal."""
    original = java_stmt.line_content
    target = java_stmt.target

    # Parse the expression
    match = re.search(r"=\s*(.+?)\s*;", original)
    if not match:
        return FixSuggestion(
            fix_type=FixType.MANUAL_REVIEW,
            description="Convert to BigDecimal with proper rounding",
            original_code=original,
            suggested_code="// TODO: Convert to BigDecimal with HALF_UP rounding",
            line_number=java_stmt.line_number,
            confidence=50,
            explanation="Unable to parse expression. Manual conversion required.",
            impact=_generate_impact(detail),
        )

    expression = match.group(1)

    # Try to convert simple expressions
    # e.g., grossPay * taxRate -> grossPay.multiply(taxRate).setScale(2, RoundingMode.HALF_UP)
    converted = _convert_to_bigdecimal(expression)

    if converted:
        suggested = f"this.{target} = {converted}.setScale(2, RoundingMode.HALF_UP);"
    else:
        # Complex expression - provide template
        suggested = (
            f"// Convert primitive arithmetic to BigDecimal:\n"
            f"// this.{target} = <operand1>.multiply(<operand2>)"
            f".setScale(2, RoundingMode.HALF_UP);"
        )

    explanation = _generate_explanation(detail, uses_rounded)
    explanation += (
        "\n\nPrimitive double/float arithmetic causes precision loss. "
        "BigDecimal preserves exact decimal values."
    )

    impact = _generate_impact(detail)

    return FixSuggestion(
        fix_type=FixType.USE_BIGDECIMAL,
        description="Replace double arithmetic with BigDecimal",
        original_code=original,
        suggested_code=suggested,
        line_number=java_stmt.line_number,
        confidence=85 if uses_rounded else 65,
        explanation=explanation,
        impact=impact,
    )


def _convert_to_bigdecimal(expression: str) -> str | None:
    """Convert simple arithmetic expression to BigDecimal method calls.

    Args:
        expression: Simple arithmetic expression (e.g., "a * b").

    Returns:
        BigDecimal expression string, or None if too complex.
    """
    # Remove whitespace
    expr = expression.strip()

    # Remove 'this.' prefix
    expr = re.sub(r"this\.", "", expr)

    # Simple binary operations
    ops = {
        "*": "multiply",
        "/": "divide",
        "+": "add",
        "-": "subtract",
    }

    for op, method in ops.items():
        if op in expr:
            parts = expr.split(op, 1)
            if len(parts) == 2:
                left = parts[0].strip()
                right = parts[1].strip()

                # Check if operands are simple identifiers or numbers
                if _is_simple_operand(left) and _is_simple_operand(right):
                    # Convert numbers to BigDecimal
                    if _is_number(right):
                        right = f'new BigDecimal("{right}")'

                    return f"this.{left}.{method}({right})"

    return None


def _is_simple_operand(s: str) -> bool:
    """Check if operand is a simple identifier or number."""
    return bool(re.match(r"^[a-zA-Z_]\w*$", s) or re.match(r"^[\d.]+$", s))


def _is_number(s: str) -> bool:
    """Check if string is a number."""
    return bool(re.match(r"^[\d.]+$", s))


def _generate_explanation(detail: VerificationDetail, uses_rounded: bool) -> str:
    """Generate detailed explanation of the drift."""
    lines = []

    if uses_rounded:
        lines.append("COBOL ROUNDED keyword specifies HALF_UP rounding semantics.")
    else:
        lines.append("COBOL implicit truncation differs from Java floating-point behavior.")

    if detail.counter_example:
        lines.append("\nCounter-example found by formal verification:")
        inputs_str = ", ".join(
            f"{k}={v}" for k, v in detail.counter_example.items()
        )
        lines.append(f"  Inputs: {inputs_str}")
        if detail.cobol_result is not None:
            lines.append(f"  COBOL result: {detail.cobol_result}")
        if detail.java_result is not None:
            lines.append(f"  Java result: {detail.java_result}")
        if detail.drift_amount is not None:
            lines.append(f"  Drift: {detail.drift_amount}")

    return "\n".join(lines)


def _generate_impact(detail: VerificationDetail) -> str:
    """Generate impact assessment."""
    if detail.drift_amount is None:
        return "Unable to calculate impact without counter-example."

    drift = abs(detail.drift_amount)

    if drift == 0:
        return "No drift detected."

    lines = [f"Per-transaction drift: {drift}"]

    if drift >= Decimal("0.01"):
        lines.append("SEVERITY: HIGH - A cent or more on the inputs found")
    elif drift >= Decimal("0.001"):
        lines.append("SEVERITY: MEDIUM - Sub-penny drift, accumulates over volume")
    else:
        lines.append("SEVERITY: LOW - Minimal drift, may be acceptable")

    return "\n".join(lines)


def generate_all_suggestions(
    verifications: list[VerificationDetail],
) -> list[FixSuggestion]:
    """Generate fix suggestions for all drift detections.

    Args:
        verifications: List of verification details.

    Returns:
        List of fix suggestions for detected drifts.
    """
    suggestions: list[FixSuggestion] = []

    for detail in verifications:
        if detail.drift_detected:
            suggestion = generate_fix_suggestion(detail)
            if suggestion:
                suggestions.append(suggestion)

    return suggestions
