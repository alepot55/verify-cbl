"""COBOL and Java read as they compute, and compared on every input.

`check_statement` compares a statement with a line of Java, `check_paragraph` a paragraph with a
method, `check_cobol` a statement with another, or with itself under the rules of another compiler.
"""

from verify_cbl.exact.check import (
    Check,
    CheckError,
    check_cobol,
    check_statement,
    fields_from,
    fields_of,
    ranges_from,
)
from verify_cbl.exact.cobol import DIALECTS, GNUCOBOL, IBM, CobolUnread, Field
from verify_cbl.exact.java import JavaUnread
from verify_cbl.exact.program import Program, check_paragraph, read_program
from verify_cbl.exact.prove import Answer, How, Limits, Verdict

UNREAD = (CobolUnread, JavaUnread, CheckError)
"""What is raised when a side is not read: there is no answer then."""

__all__ = [
    "DIALECTS", "GNUCOBOL", "IBM", "UNREAD", "Answer", "Check", "CheckError", "CobolUnread",
    "Field", "How", "JavaUnread", "Limits", "Program", "Verdict", "check_cobol", "check_paragraph",
    "check_statement", "fields_from", "fields_of", "ranges_from", "read_program",
]  # fmt: skip
