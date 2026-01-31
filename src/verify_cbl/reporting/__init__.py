"""
Reporting module for verify-cbl verification results.
"""

from verify_cbl.reporting.audit import (
    AuditRecord,
    StatementAudit,
    get_random_seed,
    set_fuzzing_seed,
)
from verify_cbl.reporting.results import (
    CounterExample,
    Severity,
    VerificationMethod,
    VerificationResult,
)

# PDF generation (optional, requires reportlab)
try:
    from verify_cbl.reporting.pdf import generate_pdf_report, REPORTLAB_AVAILABLE
except ImportError:
    REPORTLAB_AVAILABLE = False

    def generate_pdf_report(*args, **kwargs):
        raise ImportError("reportlab is required for PDF generation")


__all__ = [
    "AuditRecord",
    "CounterExample",
    "generate_pdf_report",
    "get_random_seed",
    "REPORTLAB_AVAILABLE",
    "set_fuzzing_seed",
    "Severity",
    "StatementAudit",
    "VerificationMethod",
    "VerificationResult",
]
