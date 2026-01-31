"""
PIC Clause Utilities.

Provides functions for parsing COBOL PIC (PICTURE) clauses and extracting
numeric precision information. This consolidates logic previously duplicated
across agent.py, streamlit_app.py, and other modules.

PIC Clause Format:
    9(n)    - n integer digits
    V       - Implied decimal point
    9(n)    - n decimal digits after V
    S       - Signed number

Examples:
    PIC 9(5)V99     -> 5 integer digits, 2 decimal digits
    PIC 9V999999    -> 1 integer digit, 6 decimal digits
    PIC S9(7)V9(4)  -> Signed, 7 integer digits, 4 decimal digits
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class PicInfo:
    """Information extracted from a PIC clause."""

    integer_digits: int
    decimal_digits: int
    is_signed: bool = False
    raw_clause: str = ""

    @property
    def scale(self) -> int:
        """Number of decimal places (alias for decimal_digits)."""
        return self.decimal_digits

    @property
    def precision(self) -> int:
        """Total number of digits."""
        return self.integer_digits + self.decimal_digits


def extract_scale_from_pic(pic_clause: str) -> int:
    """Extract the decimal scale (number of decimal places) from a PIC clause.

    This is the most commonly needed operation - extracting just the number
    of digits after the decimal point for setScale() calls.

    Args:
        pic_clause: COBOL PIC clause string (e.g., "9(5)V99", "9V999999")

    Returns:
        Number of decimal places. Defaults to 2 if parsing fails.
        Returns 0 if no 'V' (no decimal places).

    Examples:
        >>> extract_scale_from_pic("9V99")
        2
        >>> extract_scale_from_pic("9(5)V99")
        2
        >>> extract_scale_from_pic("9V999999")
        6
        >>> extract_scale_from_pic("9(7)V9(4)")
        4
        >>> extract_scale_from_pic("9(9)")
        0
    """
    if not pic_clause:
        return 2  # Default

    pic_upper = pic_clause.upper().strip()

    # No decimal point means no decimal places
    if "V" not in pic_upper:
        return 0

    # Get the part after V
    parts = pic_upper.split("V", 1)
    if len(parts) < 2:
        return 0

    decimal_part = parts[1]

    # Remove trailing period if present
    decimal_part = decimal_part.rstrip(".")

    # Count 9s after V, handling (n) notation
    return _count_digits(decimal_part)


def _count_digits(digit_string: str) -> int:
    """Count digit occurrences in a PIC pattern.

    Handles both expanded (999) and compressed (9(3)) notation.

    Args:
        digit_string: The digit portion of a PIC clause.

    Returns:
        Total count of 9 digits represented.
    """
    count = 0
    i = 0

    while i < len(digit_string):
        char = digit_string[i]

        if char == "9":
            # Check for (n) multiplier
            if i + 1 < len(digit_string) and digit_string[i + 1] == "(":
                # Find closing paren
                end = digit_string.find(")", i + 2)
                if end != -1:
                    try:
                        multiplier = int(digit_string[i + 2:end])
                        count += multiplier
                    except ValueError:
                        count += 1  # Fallback to 1 if parse fails
                    i = end + 1
                    continue
            count += 1
        i += 1

    return count


def parse_pic_clause(pic_clause: str) -> PicInfo:
    """Parse a complete PIC clause and extract all information.

    Args:
        pic_clause: COBOL PIC clause string.

    Returns:
        PicInfo with integer_digits, decimal_digits, and is_signed.

    Examples:
        >>> info = parse_pic_clause("S9(5)V99")
        >>> info.integer_digits
        5
        >>> info.decimal_digits
        2
        >>> info.is_signed
        True
    """
    if not pic_clause:
        return PicInfo(integer_digits=0, decimal_digits=2)

    pic_upper = pic_clause.upper().strip()

    # Check for sign
    is_signed = "S" in pic_upper

    # Remove S for easier parsing
    pic_clean = pic_upper.replace("S", "")

    # Split on V
    if "V" in pic_clean:
        parts = pic_clean.split("V", 1)
        integer_part = parts[0]
        decimal_part = parts[1].rstrip(".")

        integer_digits = _count_digits(integer_part)
        decimal_digits = _count_digits(decimal_part)
    else:
        # No decimal part
        integer_digits = _count_digits(pic_clean.rstrip("."))
        decimal_digits = 0

    return PicInfo(
        integer_digits=integer_digits,
        decimal_digits=decimal_digits,
        is_signed=is_signed,
        raw_clause=pic_clause,
    )


def get_target_scale(cobol_statement: str, cobol_vars: str) -> int:
    """Extract the decimal scale for the target variable of a COMPUTE statement.

    Parses the COMPUTE statement to find the target variable name, then looks
    up its PIC clause in the cobol_vars string to determine the correct scale.

    Args:
        cobol_statement: COBOL COMPUTE statement.
        cobol_vars: Variable definitions in format "VAR:PIC, VAR2:PIC2, ...".

    Returns:
        Number of decimal places for the target variable. Defaults to 2.

    Examples:
        >>> get_target_scale(
        ...     "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
        ...     "WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99"
        ... )
        2
        >>> get_target_scale(
        ...     "COMPUTE WS-RATE ROUNDED = WS-A + WS-B.",
        ...     "WS-RATE:9V999999"
        ... )
        6
    """
    # Find the target variable name from COMPUTE statement
    target_match = re.search(
        r"COMPUTE\s+(\w+(?:-\w+)*)",
        cobol_statement,
        re.IGNORECASE
    )
    if not target_match:
        return 2  # Default

    target_name = target_match.group(1).upper()

    # Parse cobol_vars to find the target's PIC clause
    for var_def in cobol_vars.split(","):
        var_def = var_def.strip()
        if ":" not in var_def:
            continue

        var_name, pic = var_def.split(":", 1)
        if var_name.strip().upper() == target_name:
            return extract_scale_from_pic(pic.strip())

    return 2  # Default
