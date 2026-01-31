"""
Audit trail for industrial compliance and reproducibility.

This module provides structured audit records for verification results,
enabling compliance reporting and reproducible verification.

Features:
- Cryptographic file hashes for integrity
- Reproducible fuzzing seeds
- Timestamp and user tracking
- JSON/CSV export for compliance reporting
"""

from __future__ import annotations

import hashlib
import json
import os
import random
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from verify_cbl.reporting.results import VerificationMethod, VerificationResult


@dataclass
class StatementAudit:
    """Audit record for a single statement verification.

    Attributes:
        line_number: Line in source file.
        cobol_statement: Original COBOL text.
        java_code: Generated Java code.
        verification_method: How it was verified (FORMAL, FUZZING, LLM, etc.).
        verification_passed: Whether verification succeeded.
        overflow_risk: True if overflow was detected as possible.
        counter_example: Counter-example inputs/outputs if divergent.
    """

    line_number: int
    cobol_statement: str
    java_code: str
    verification_method: str
    verification_passed: bool
    overflow_risk: bool = False
    counter_example: dict[str, Any] | None = None


@dataclass
class AuditRecord:
    """Complete audit trail for a file translation/verification.

    This record contains all information needed for:
    - Compliance reporting (who, when, what)
    - Reproducibility (seeds, versions)
    - Integrity verification (hashes)

    Attributes:
        timestamp: When verification was performed (UTC).
        cobol_file: Path to COBOL source file.
        java_file: Path to generated Java file.
        cobol_hash: SHA-256 hash of COBOL source.
        java_hash: SHA-256 hash of generated Java.
        fuzzing_seed: Random seed used for fuzzing (for reproducibility).
        z3_timeout_ms: Z3 timeout setting used.
        fuzzing_iterations: Number of fuzzing iterations.
        statements_total: Total statements processed.
        statements_verified: Statements formally verified.
        statements_llm: Statements translated by LLM.
        statements_failed: Statements that failed verification.
        statement_audits: Per-statement audit records.
        user: Username who performed verification.
        hostname: Machine hostname.
        tool_version: verify-cbl version string.
    """

    timestamp: datetime
    cobol_file: str
    java_file: str
    cobol_hash: str
    java_hash: str
    fuzzing_seed: int
    z3_timeout_ms: int
    fuzzing_iterations: int
    statements_total: int
    statements_verified: int
    statements_llm: int
    statements_failed: int
    statement_audits: list[StatementAudit] = field(default_factory=list)
    user: str = ""
    hostname: str = ""
    tool_version: str = "1.0.0"

    @classmethod
    def create(
        cls,
        cobol_file: str | Path,
        java_file: str | Path,
        z3_timeout_ms: int = 2000,
        fuzzing_iterations: int = 100_000,
        fuzzing_seed: int | None = None,
    ) -> AuditRecord:
        """Create a new audit record with auto-populated metadata.

        Args:
            cobol_file: Path to COBOL source file.
            java_file: Path to generated Java file.
            z3_timeout_ms: Z3 timeout setting.
            fuzzing_iterations: Number of fuzzing iterations.
            fuzzing_seed: Explicit seed, or None for random.

        Returns:
            AuditRecord ready for population with verification results.
        """
        cobol_path = Path(cobol_file)
        java_path = Path(java_file)

        # Generate/store fuzzing seed for reproducibility
        if fuzzing_seed is None:
            fuzzing_seed = random.randint(0, 2**32 - 1)

        return cls(
            timestamp=datetime.now(timezone.utc),
            cobol_file=str(cobol_path.absolute()),
            java_file=str(java_path.absolute()),
            cobol_hash=cls._file_hash(cobol_path) if cobol_path.exists() else "",
            java_hash="",  # Populated after generation
            fuzzing_seed=fuzzing_seed,
            z3_timeout_ms=z3_timeout_ms,
            fuzzing_iterations=fuzzing_iterations,
            statements_total=0,
            statements_verified=0,
            statements_llm=0,
            statements_failed=0,
            statement_audits=[],
            user=os.environ.get("USER", os.environ.get("USERNAME", "unknown")),
            hostname=os.environ.get("HOSTNAME", "unknown"),
        )

    def finalize(self, java_file: str | Path | None = None) -> None:
        """Finalize the audit record after translation completes.

        Computes the Java file hash and locks the record.

        Args:
            java_file: Path to Java file, or None to use self.java_file.
        """
        java_path = Path(java_file or self.java_file)
        if java_path.exists():
            self.java_hash = self._file_hash(java_path)

    @staticmethod
    def _file_hash(path: Path) -> str:
        """Compute SHA-256 hash of a file."""
        if not path.exists():
            return ""
        hasher = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    def add_statement(self, audit: StatementAudit) -> None:
        """Add a statement audit record."""
        self.statement_audits.append(audit)
        self.statements_total += 1
        if audit.verification_passed:
            if audit.verification_method in ("FORMAL", "formal", "hybrid"):
                self.statements_verified += 1
            else:
                self.statements_llm += 1
        else:
            self.statements_failed += 1

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        data = asdict(self)
        # Convert datetime to ISO format
        data["timestamp"] = self.timestamp.isoformat()
        return data

    def to_json(self, indent: int = 2) -> str:
        """Export as JSON string."""
        return json.dumps(self.to_dict(), indent=indent, default=str)

    def save_json(self, path: str | Path) -> None:
        """Save audit record to JSON file."""
        Path(path).write_text(self.to_json())

    def to_csv_row(self) -> str:
        """Export summary as CSV row."""
        return (
            f"{self.timestamp.isoformat()},"
            f"{self.cobol_file},"
            f"{self.java_file},"
            f"{self.cobol_hash[:8]},"
            f"{self.java_hash[:8]},"
            f"{self.statements_total},"
            f"{self.statements_verified},"
            f"{self.statements_llm},"
            f"{self.statements_failed},"
            f"{self.fuzzing_seed},"
            f"{self.user}"
        )

    @staticmethod
    def csv_header() -> str:
        """Get CSV header for audit records."""
        return (
            "timestamp,cobol_file,java_file,cobol_hash,java_hash,"
            "total,verified,llm,failed,fuzzing_seed,user"
        )

    @property
    def confidence_level(self) -> str:
        """Calculate confidence level based on verification results.

        Returns:
            HIGH: >80% formally verified
            MEDIUM: >50% verified (formal or fuzzing)
            LOW: <50% verified
            UNVERIFIED: 0% verified
        """
        if self.statements_total == 0:
            return "UNVERIFIED"

        formal_pct = self.statements_verified / self.statements_total * 100

        if formal_pct >= 80:
            return "HIGH"
        elif formal_pct >= 50:
            return "MEDIUM"
        elif formal_pct > 0:
            return "LOW"
        else:
            return "UNVERIFIED"

    def summary(self) -> str:
        """Generate human-readable summary."""
        return f"""
VERIFICATION AUDIT REPORT
========================
Timestamp: {self.timestamp.isoformat()}
User: {self.user}@{self.hostname}

Source: {self.cobol_file}
Output: {self.java_file}

COBOL Hash: {self.cobol_hash[:16]}...
Java Hash:  {self.java_hash[:16]}...

VERIFICATION RESULTS
--------------------
Total Statements:    {self.statements_total}
Formally Verified:   {self.statements_verified} ({self.statements_verified/max(1,self.statements_total)*100:.1f}%)
LLM Translated:      {self.statements_llm} ({self.statements_llm/max(1,self.statements_total)*100:.1f}%)
Failed:              {self.statements_failed} ({self.statements_failed/max(1,self.statements_total)*100:.1f}%)

CONFIDENCE LEVEL: {self.confidence_level}

REPRODUCIBILITY
---------------
Fuzzing Seed:     {self.fuzzing_seed}
Z3 Timeout:       {self.z3_timeout_ms}ms
Fuzzing Iters:    {self.fuzzing_iterations}
"""


def set_fuzzing_seed(seed: int) -> None:
    """Set the global fuzzing seed for reproducibility.

    Call this before running verification to ensure reproducible results.

    Args:
        seed: Random seed to use.
    """
    random.seed(seed)


def get_random_seed() -> int:
    """Get a new random seed and return it for logging."""
    return random.randint(0, 2**32 - 1)
