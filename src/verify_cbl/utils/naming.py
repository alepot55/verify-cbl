"""
Variable Naming Utilities.

Provides functions for converting COBOL variable names to Java naming
conventions and parsing variable definition strings.

COBOL Naming Convention:
    - Uppercase with hyphens: WS-AMOUNT-DUE, WK-TAX-RATE
    - Common prefixes: WS- (Working Storage), WK- (Work), W-

Java Naming Convention:
    - camelCase: amountDue, taxRate
    - No prefixes
"""

from __future__ import annotations

import re


# Common COBOL variable prefixes to remove
COBOL_PREFIXES = ("WS-", "WK-", "W-")

# Words that Java does not accept as the name of a variable
JAVA_KEYWORDS = frozenset(
    "abstract assert boolean break byte case catch char class const continue default do double "
    "else enum extends false final finally float for goto if implements import instanceof int "
    "interface long native new null package private protected public return short static "
    "strictfp super switch synchronized this throw throws transient true try void volatile "
    "while _".split()
)


def cobol_to_java_name(cobol_name: str) -> str:
    """Convert a COBOL variable name to Java camelCase.

    Removes common prefixes (WS-, WK-, W-) and converts hyphenated
    names to camelCase.

    Args:
        cobol_name: COBOL variable name (e.g., "WS-AMOUNT-DUE").

    Returns:
        Java-style camelCase name (e.g., "amountDue").

    Examples:
        >>> cobol_to_java_name("WS-AMOUNT")
        'amount'
        >>> cobol_to_java_name("WS-TAX-RATE")
        'taxRate'
        >>> cobol_to_java_name("WK-TOTAL-DUE")
        'totalDue'
        >>> cobol_to_java_name("AMOUNT")
        'amount'
        >>> cobol_to_java_name("WS-FINAL")
        'final_'
    """
    name = cobol_name.upper()

    # Remove common prefixes
    for prefix in COBOL_PREFIXES:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break

    # Convert to camelCase
    parts = name.lower().split("-")

    # First part stays lowercase, rest get title case
    result = parts[0]
    for part in parts[1:]:
        if part:  # Skip empty parts
            result += part.title()

    return f"{result}_" if result in JAVA_KEYWORDS else result


def parse_cobol_vars_string(cobol_vars: str) -> dict[str, str]:
    """Parse a cobol_vars string to extract variable -> PIC clause mapping.

    Args:
        cobol_vars: Variable definitions in format "VAR-NAME:PIC, VAR2:PIC2".
            The PIC part can be just the pattern (9(5)V99) or include the
            PIC keyword (PIC 9(5)V99).

    Returns:
        Dictionary mapping uppercase variable names to their PIC clauses.

    Examples:
        >>> parse_cobol_vars_string("WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99")
        {'WS-TAX': '9(5)V99', 'WS-AMOUNT': '9(7)V99'}
        >>> parse_cobol_vars_string("WS-RATE:PIC 9V999999")
        {'WS-RATE': '9V999999'}
    """
    var_pic_map: dict[str, str] = {}

    if not cobol_vars:
        return var_pic_map

    for var_def in cobol_vars.split(","):
        var_def = var_def.strip()
        if ":" not in var_def:
            continue

        parts = var_def.split(":", 1)
        var_name = parts[0].strip().upper()
        pic_part = parts[1].strip().upper()

        # Extract just the PIC pattern if "PIC" keyword is present
        pic_match = re.search(r"PIC\s+([^\s,]+)", pic_part)
        if pic_match:
            var_pic_map[var_name] = pic_match.group(1)
        elif re.match(r"^[9VXS()]+\.?$", pic_part):
            # Already just the PIC pattern
            var_pic_map[var_name] = pic_part.rstrip(".")
        else:
            # Use as-is
            var_pic_map[var_name] = pic_part

    return var_pic_map


def normalize_cobol_name(name: str) -> str:
    """Normalize a COBOL variable name for comparison.

    Converts to uppercase and removes common prefixes.

    Args:
        name: COBOL variable name.

    Returns:
        Normalized name in uppercase without prefix.

    Examples:
        >>> normalize_cobol_name("ws-amount")
        'AMOUNT'
        >>> normalize_cobol_name("WK-TAX-RATE")
        'TAX-RATE'
    """
    name_upper = name.upper()

    for prefix in COBOL_PREFIXES:
        if name_upper.startswith(prefix):
            return name_upper[len(prefix):]

    return name_upper
