"""PDF report generator for verify-cbl.

Generates professional PDF reports from verification results,
suitable for management review and audit documentation.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm, mm
    from reportlab.platypus import (
        BaseDocTemplate,
        Frame,
        PageTemplate,
        Paragraph,
        Spacer,
        Table,
        TableStyle,
    )

    REPORTLAB_AVAILABLE = True
except ImportError:
    REPORTLAB_AVAILABLE = False


def generate_pdf_report(
    report_data: dict[str, Any],
    output_path: str | Path,
    title: str = "COBOL to Java Migration Verification Report",
    company_name: str | None = None,
) -> Path:
    """Generate a PDF report from verification results.

    Args:
        report_data: Dictionary with verification results (from batch command).
        output_path: Path for the output PDF file.
        title: Report title.
        company_name: Optional company name for the header.

    Returns:
        Path to the generated PDF file.

    Raises:
        ImportError: If reportlab is not installed.
    """
    if not REPORTLAB_AVAILABLE:
        raise ImportError(
            "reportlab is required for PDF generation. "
            "Install with: pip install verify-cbl[reports]"
        )

    output_path = Path(output_path)
    doc = _create_document(output_path, title)

    # Build story (content)
    story = []
    styles = getSampleStyleSheet()

    # Custom styles
    title_style = ParagraphStyle(
        "Title",
        parent=styles["Heading1"],
        fontSize=24,
        spaceAfter=30,
        textColor=colors.HexColor("#1a365d"),
    )
    heading_style = ParagraphStyle(
        "Heading",
        parent=styles["Heading2"],
        fontSize=14,
        spaceBefore=20,
        spaceAfter=10,
        textColor=colors.HexColor("#2d3748"),
    )
    body_style = styles["Normal"]

    # Header
    story.append(Paragraph(title, title_style))
    if company_name:
        story.append(Paragraph(f"Prepared for: {company_name}", body_style))

    generated_at = report_data.get("metadata", {}).get("generated_at", datetime.now().isoformat())
    story.append(Paragraph(f"Generated: {generated_at[:19]}", body_style))
    story.append(Spacer(1, 20))

    # Executive Summary
    story.append(Paragraph("Executive Summary", heading_style))
    summary = report_data.get("summary", {})

    summary_data = [
        ["Metric", "Value", "Status"],
        ["Total Statements", str(summary.get("total_statements", 0)), ""],
        ["Verified", str(summary.get("verified", 0)), "✓"],
        [
            "Drift Detected",
            str(summary.get("drift_detected", 0)),
            "⚠" if summary.get("drift_detected", 0) > 0 else "✓",
        ],
        ["Errors", str(summary.get("errors", 0)), "✗" if summary.get("errors", 0) > 0 else "✓"],
        ["Too Long for the Field", str(summary.get("too_long_for_the_field", 0)), ""],
        ["IBM and GnuCOBOL Differ", str(summary.get("ibm_differs", 0)), ""],
        ["With Proved Java", str(summary.get("with_proved_java", 0)), ""],
    ]

    summary_table = Table(summary_data, colWidths=[6 * cm, 4 * cm, 2 * cm])
    summary_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2d3748")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("ALIGN", (2, 0), (2, -1), "CENTER"),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, 0), 11),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 12),
                ("BACKGROUND", (0, 1), (-1, -1), colors.HexColor("#f7fafc")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7fafc")]),
            ]
        )
    )
    story.append(summary_table)
    story.append(Spacer(1, 20))

    # Risk Assessment
    drift_count = summary.get("drift_detected", 0)

    if drift_count > 0:
        story.append(Paragraph("Risk Assessment", heading_style))
        story.append(
            Paragraph(
                f"<b>Statements where rounding matters:</b> {drift_count} of {summary.get('total_statements', 0)}",
                body_style,
            )
        )
        story.append(Spacer(1, 10))

        story.append(
            Paragraph(
                "<b>Recommendation:</b> Review and address the flagged statements before "
                "deploying the Java migration to production. Pay special attention to "
                "rounding mode differences between COBOL ROUNDED and Java truncation.",
                body_style,
            )
        )
        story.append(Spacer(1, 20))

    # Detailed Results
    story.append(Paragraph("Detailed Results", heading_style))

    results = report_data.get("results", [])
    for result in results:
        if result.get("drift_detected"):
            # Drift detected - show details
            stmt = result.get("statement", "")[:60] + ("..." if len(result.get("statement", "")) > 60 else "")
            story.append(
                Paragraph(
                    f"<b>Statement #{result.get('id')}:</b> {stmt}",
                    ParagraphStyle("stmt", parent=body_style, textColor=colors.HexColor("#c53030")),
                )
            )

            ce = result.get("counter_example", {})
            if ce:
                story.append(Paragraph("<b>Counter-example found:</b>", body_style))

                ce_data = [["Input Variable", "Value"]]
                for var, val in ce.get("inputs", {}).items():
                    ce_data.append([var, str(val)])
                ce_data.append(["COBOL Output", str(ce.get("cobol_output", ""))])
                ce_data.append(["Java Output", str(ce.get("java_output", ""))])

                ce_table = Table(ce_data, colWidths=[5 * cm, 8 * cm])
                ce_table.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#4a5568")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                            ("FONTSIZE", (0, 0), (-1, -1), 9),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#e2e8f0")),
                            ("BACKGROUND", (0, -2), (-1, -1), colors.HexColor("#fed7d7")),
                        ]
                    )
                )
                story.append(ce_table)

            if result.get("java"):
                story.append(Paragraph(f"<b>Proved Java:</b> {escape(result['java'])}", body_style))

            story.append(Spacer(1, 15))

    # Methodology
    story.append(Paragraph("Methodology", heading_style))
    story.append(
        Paragraph(
            "This report was generated by <b>verify-cbl</b>. Each statement is compared with its own "
            "truncated copy, on every value its fields can hold, by algebra, by trying every input, "
            "or by the Z3 solver. A counter-example is worked out exactly.",
            body_style,
        )
    )
    story.append(Spacer(1, 10))
    story.append(
        Paragraph(
            "<b>What is Penny Drift?</b> COBOL uses HALF_UP rounding with "
            "the ROUNDED keyword, while Java typically truncates (rounds toward zero). This can "
            "cause small discrepancies (typically 0.01) that accumulate over millions of transactions.",
            body_style,
        )
    )

    # Footer with metadata
    story.append(Spacer(1, 30))
    metadata = report_data.get("metadata", {})
    story.append(
        Paragraph(
            f"<i>Tool: verify-cbl v{metadata.get('version', '0.1.0')} | "
            f"Input: {Path(metadata.get('input_file', '')).name}</i>",
            ParagraphStyle("footer", parent=body_style, fontSize=8, textColor=colors.gray),
        )
    )

    # Build PDF
    doc.build(story)
    return output_path


def _create_document(output_path: Path, title: str) -> BaseDocTemplate:
    """Create the PDF document with page template."""
    doc = BaseDocTemplate(
        str(output_path),
        pagesize=A4,
        title=title,
        author="verify-cbl",
    )

    # Create frame for content
    frame = Frame(
        2 * cm,  # x
        2 * cm,  # y
        A4[0] - 4 * cm,  # width
        A4[1] - 4 * cm,  # height
        id="normal",
    )

    # Create page template
    template = PageTemplate(id="main", frames=[frame])
    doc.addPageTemplates([template])

    return doc
