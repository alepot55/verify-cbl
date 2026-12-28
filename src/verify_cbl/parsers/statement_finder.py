"""Finds the COMPUTE statements of a COBOL source."""

from __future__ import annotations

import re

_VERBS = (
    "ACCEPT|ADD|CALL|CLOSE|COMPUTE|CONTINUE|DISPLAY|DIVIDE|ELSE|END-[A-Z]+|EVALUATE|EXIT|GO|GOBACK"
    "|IF|INITIALIZE|INSPECT|MOVE|MULTIPLY|OPEN|PERFORM|READ|REWRITE|SEARCH|SET|SORT|STOP|STRING"
    "|SUBTRACT|UNSTRING|WHEN|WRITE"
)

# The period that ends a statement is followed by a space: the one in 0.22 is not
_COMPUTE = re.compile(
    r"(?<![\w-])COMPUTE\s+[A-Z][\w-]*(?:\s*\([^)]*\))?\s+(?:ROUNDED\s+)?=\s*"
    rf".+?(?=\.(?:\s|$)|\s(?:{_VERBS})(?![\w-])|$(?![\s\S]))",
    re.IGNORECASE | re.DOTALL,
)


def _without_comments(line: str) -> str:
    """The same line, blank if it is a comment, and without its sequence number."""
    if len(line) > 6 and line[6] in "*/" and not line[:6].strip(" 0123456789"):
        return ""
    if line.startswith("*"):
        return ""
    if line[:6].isdigit():
        line = " " * 6 + line[6:]
    return line.split("*>", 1)[0]


def find_computes(source: str) -> list[tuple[str, int]]:
    """Every COMPUTE of a source, on one line and ended by a period, with its line number.

    Example:
        >>> find_computes("COMPUTE TAX ROUNDED =\\n    AMOUNT * 0.22.")
        [('COMPUTE TAX ROUNDED = AMOUNT * 0.22.', 1)]
    """
    text = "\n".join(_without_comments(line) for line in source.splitlines())
    return [
        (" ".join(match.group().split()) + ".", text.count("\n", 0, match.start()) + 1)
        for match in _COMPUTE.finditer(text)
    ]
