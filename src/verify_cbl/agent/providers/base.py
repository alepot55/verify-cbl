"""
Base LLM Provider.

Abstract base class for all LLM providers with shared functionality.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from typing import Protocol


class LLMProvider(Protocol):
    """Protocol for LLM providers (real or mocked)."""

    def generate(self, prompt: str, context: dict | None = None) -> str:
        """Generate a response from the LLM."""
        ...


class BaseLLM(ABC):
    """Abstract base class for LLM providers.

    Provides shared functionality for code extraction and state management.
    """

    SYSTEM_PROMPT = """You are an expert COBOL to Java migration architect.
Your task is to translate COBOL COMPUTE statements to equivalent Java code.

CRITICAL RULES:
1. Output ONLY the Java statement, nothing else - no explanations
2. Use BigDecimal for ALL financial calculations, NEVER double or float
3. When COBOL uses ROUNDED, use .setScale(N, RoundingMode.HALF_UP) where N is the decimal scale
4. When COBOL does NOT use ROUNDED, use .setScale(N, RoundingMode.DOWN)
5. SCALE MUST MATCH THE TARGET VARIABLE'S PIC CLAUSE:
   - PIC 9(5)V99 means 2 decimal places -> setScale(2, ...)
   - PIC 9(5)V9999 means 4 decimal places -> setScale(4, ...)
   - PIC 9(5)V999999 means 6 decimal places -> setScale(6, ...)
6. Variable names should be camelCase (e.g., WS-AMOUNT -> amount)
7. For multiplication: use .multiply()
8. For division: use .divide(divisor, 10, RoundingMode.HALF_UP) then setScale
9. For addition: use .add()
10. For subtraction: use .subtract()
11. For chained operations like A - B - C, use A.subtract(B).subtract(C) - NOT A.subtract(B.subtract(C))
12. Always end with semicolon

Example (2 decimal places):
COBOL: COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.  (WS-TAX PIC 9(5)V99)
Java: BigDecimal tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);

Example (6 decimal places):
COBOL: COMPUTE WS-RATE ROUNDED = WS-A * WS-B.  (WS-RATE PIC 9(5)V999999)
Java: BigDecimal rate = a.multiply(b).setScale(6, RoundingMode.HALF_UP);
"""

    def __init__(self) -> None:
        """Initialize base LLM state."""
        self.attempt_count = 0
        self._last_error: str | None = None

    @abstractmethod
    def generate(self, prompt: str, context: dict | None = None) -> str:
        """Generate a response from the LLM."""
        ...

    def _extract_java_code(self, raw_output: str) -> str:
        """Extract Java code from LLM response.

        Handles markdown code blocks and raw output.
        """
        # Try to extract from markdown code block
        code_block_match = re.search(
            r"```(?:java)?\s*\n?(.*?)\n?```",
            raw_output,
            re.DOTALL | re.IGNORECASE
        )
        if code_block_match:
            return code_block_match.group(1).strip()

        # Look for a line that looks like Java code
        for line in raw_output.split("\n"):
            line = line.strip()
            if line and (
                line.startswith("BigDecimal ")
                or line.startswith("double ")
                or line.startswith("float ")
                or line.startswith("this.")
                or ("=" in line and ";" in line)
            ):
                return line

        # Return raw output stripped
        return raw_output.strip()

    def reset(self) -> None:
        """Reset the LLM state."""
        self.attempt_count = 0
        self._last_error = None
