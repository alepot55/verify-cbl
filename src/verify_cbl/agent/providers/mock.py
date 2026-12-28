"""
Mock LLM Provider.

Provides a mock LLM for testing and demonstration without API costs.
"""

from __future__ import annotations

import re

from verify_cbl.utils.naming import cobol_to_java_name as _cobol_to_java
from verify_cbl.utils.pic_utils import get_target_scale


class MockLLM:
    """Mock LLM for demonstration without API costs.

    Simulates typical LLM behavior:
    - First attempt: Returns naive code with `double` (common GPT mistake)
    - Second attempt: After seeing verification error, switches to BigDecimal
    - Third attempt: Fine-tunes rounding mode if needed

    Note: Does not inherit from BaseLLM to maintain independence for testing.
    """

    def __init__(self) -> None:
        self.attempt_count = 0
        self._last_error: str | None = None

    def generate(self, prompt: str, context: dict | None = None) -> str:
        """Generate Java code based on COBOL input and feedback."""
        self.attempt_count += 1
        context = context or {}

        # Extract variable names from the COBOL statement
        cobol = context.get("cobol_statement", "")
        cobol_vars = context.get("cobol_vars", "")
        var_names = self._extract_variables(cobol)

        # Extract scale from target variable's PIC clause
        scale = self._extract_target_scale(cobol, cobol_vars)
        var_names["scale"] = scale

        # Check if this is a retry with error feedback
        error_feedback = context.get("error_feedback")
        if error_feedback:
            self._last_error = error_feedback

        # When ROUNDED is present, a well-trained LLM should use BigDecimal directly
        has_rounded = "ROUNDED" in cobol.upper()

        if has_rounded:
            # ROUNDED requires BigDecimal with correct scale - no mistakes
            return self._generate_bigdecimal_rounded(cobol, var_names)

        # Without ROUNDED, simulate learning process
        if self.attempt_count == 1:
            # First attempt: Naive double implementation
            return self._generate_naive_double(cobol, var_names)
        elif self.attempt_count == 2:
            # Second attempt: Switch to BigDecimal
            return self._generate_bigdecimal(cobol, var_names)
        else:
            # Third+ attempt: Add proper rounding
            return self._generate_bigdecimal_rounded(cobol, var_names)

    def _extract_variables(self, cobol: str) -> dict[str, str]:
        """Extract variable names from COBOL statement."""
        # Simple extraction - find words that look like variables
        variables: dict[str, str] = {}

        # Find the target variable (after COMPUTE, before =)
        target_match = re.search(r"COMPUTE\s+(\w+(?:-\w+)*)", cobol, re.IGNORECASE)
        if target_match:
            cobol_name = target_match.group(1)
            java_name = self._cobol_to_java_name(cobol_name)
            variables["target"] = java_name

        # Find variables after = (source variables)
        after_eq = cobol.split("=", 1)[-1] if "=" in cobol else ""
        # Match COBOL-style names (with hyphens)
        for match in re.finditer(r"\b([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*)\b", after_eq):
            cobol_name = match.group(1)
            # Skip numeric literals
            if not cobol_name.replace("-", "").isdigit():
                java_name = self._cobol_to_java_name(cobol_name)
                if java_name not in variables.values():
                    variables[cobol_name] = java_name

        return variables

    def _cobol_to_java_name(self, cobol_name: str) -> str:
        """Convert COBOL variable name to Java camelCase.

        Delegates to the centralized utility function.
        """
        return _cobol_to_java(cobol_name)

    def _extract_target_scale(self, cobol: str, cobol_vars: str) -> int:
        """Extract the decimal scale from the target variable's PIC clause.

        Delegates to the centralized utility function.
        """
        return get_target_scale(cobol, cobol_vars)

    def _extract_expression(self, cobol: str) -> str:
        """Extract the full expression from COBOL COMPUTE statement.

        Returns the right-hand side of the COMPUTE statement as a string.
        """
        after_eq = cobol.split("=", 1)[-1].strip() if "=" in cobol else ""
        return after_eq.rstrip(".")

    def _parse_expression_to_bigdecimal(
        self, expr: str, with_rounding: bool = False, has_rounded: bool = False, scale: int = 2
    ) -> str:
        """Parse a COBOL expression and convert to BigDecimal method chain.

        IMPORTANT: Operators are applied LEFT-TO-RIGHT (like COBOL).
        A - B - C becomes A.subtract(B).subtract(C), NOT A.subtract(B.subtract(C))

        The difference:
        - A.subtract(B).subtract(C) = (A - B) - C  (CORRECT)
        - A.subtract(B.subtract(C)) = A - (B - C) = A - B + C  (WRONG!)
        """
        # Tokenize: split by operators and parentheses
        # IMPORTANT: In COBOL, operators have spaces around them, while hyphens in names don't
        # - `WS-AMOUNT * 0.22` -> ['WS-AMOUNT', '*', '0.22']
        # - `WS-A - WS-B` -> ['WS-A', '-', 'WS-B']
        # We need to distinguish between:
        # - `-` as operator: has space before or after
        # - `-` as part of name: no spaces around it
        # Split on: +, *, /, (, ) always, and - only when surrounded by spaces
        tokens = re.split(r"(\s+[\+\-]\s+|\s*[\*\/\(\)]\s*)", expr)
        tokens = [t.strip() for t in tokens if t.strip()]

        if not tokens:
            return "BigDecimal.ZERO"

        op_map = {"+": "add", "-": "subtract", "*": "multiply", "/": "divide"}

        def to_bigdecimal(token: str) -> str:
            """Convert a token to BigDecimal format."""
            # Check if numeric literal
            cleaned = token.replace(".", "").replace("-", "").lstrip("-")
            if cleaned.isdigit():
                return f'new BigDecimal("{token}")'
            elif token.startswith("("):
                return token
            else:
                # It's a variable - convert to Java naming
                return self._cobol_to_java_name(token)

        def parse_tokens(toks: list[str]) -> str:
            """Parse tokens with correct LEFT-TO-RIGHT precedence."""
            if not toks:
                return "BigDecimal.ZERO"

            i = 0

            # Get first operand
            if toks[i] == "(":
                # Find matching closing paren
                depth = 1
                inner_start = i + 1
                i += 1
                while i < len(toks) and depth > 0:
                    if toks[i] == "(":
                        depth += 1
                    elif toks[i] == ")":
                        depth -= 1
                    i += 1
                inner_tokens = toks[inner_start : i - 1]
                result_expr = f"({parse_tokens(inner_tokens)})"
            else:
                result_expr = to_bigdecimal(toks[i])
                i += 1

            # Process operator-operand pairs LEFT-TO-RIGHT
            while i < len(toks):
                if toks[i] in "+-*/":
                    op = toks[i]
                    i += 1

                    if i >= len(toks):
                        break

                    # Get next operand
                    if toks[i] == "(":
                        depth = 1
                        inner_start = i + 1
                        i += 1
                        while i < len(toks) and depth > 0:
                            if toks[i] == "(":
                                depth += 1
                            elif toks[i] == ")":
                                depth -= 1
                            i += 1
                        inner_tokens = toks[inner_start : i - 1]
                        operand = f"({parse_tokens(inner_tokens)})"
                    else:
                        operand = to_bigdecimal(toks[i])
                        i += 1

                    # Chain the operation (KEY: this is left-to-right)
                    method = op_map.get(op, "multiply")
                    if op == "/":
                        operand = f"{operand}, 20, RoundingMode.HALF_UP"
                    result_expr = f"{result_expr}.{method}({operand})"
                elif toks[i] == ")":
                    break
                else:
                    i += 1

            return result_expr

        java_expr = parse_tokens(tokens)

        # Add rounding if needed
        if with_rounding:
            rounding = "RoundingMode.HALF_UP" if has_rounded else "RoundingMode.DOWN"
            java_expr = f"{java_expr}.setScale({scale}, {rounding})"

        return java_expr

    def _extract_operation(self, cobol: str) -> tuple[str, str, str]:
        """Extract operation from COBOL COMPUTE statement.

        NOTE: This is kept for backward compatibility but is limited to binary ops.
        For complex expressions, use _parse_expression_to_bigdecimal instead.
        """
        # Look for pattern: VAR = EXPR
        after_eq = cobol.split("=", 1)[-1].strip() if "=" in cobol else ""
        after_eq = after_eq.rstrip(".")

        # Simple pattern matching for common operations
        if "*" in after_eq:
            parts = after_eq.split("*")
            left = self._cobol_to_java_name(parts[0].strip())
            right = parts[1].strip()
            # Check if right is a literal or variable
            if right.replace(".", "").replace("-", "").isdigit():
                return left, "*", right
            else:
                return left, "*", self._cobol_to_java_name(right)
        elif "/" in after_eq:
            parts = after_eq.split("/")
            left = self._cobol_to_java_name(parts[0].strip())
            right = parts[1].strip()
            if right.replace(".", "").replace("-", "").isdigit():
                return left, "/", right
            else:
                return left, "/", self._cobol_to_java_name(right)
        elif "+" in after_eq:
            parts = after_eq.split("+")
            left = self._cobol_to_java_name(parts[0].strip())
            right = parts[1].strip()
            return left, "+", self._cobol_to_java_name(right)
        elif "-" in after_eq and not after_eq.startswith("-"):
            # Careful with hyphens in variable names
            parts = re.split(r"\s+-\s+", after_eq)
            if len(parts) == 2:
                left = self._cobol_to_java_name(parts[0].strip())
                right = self._cobol_to_java_name(parts[1].strip())
                return left, "-", right

        # Default fallback
        return "amount", "*", "0.22"

    def _generate_naive_double(self, cobol: str, var_names: dict[str, str]) -> str:
        """Generate naive double-based Java code (typical LLM mistake)."""
        target = var_names.get("target", "result")
        left, op, right = self._extract_operation(cobol)

        return f"double {target} = {left} {op} {right};"

    def _generate_bigdecimal(self, cobol: str, var_names: dict[str, str]) -> str:
        """Generate BigDecimal-based Java code.

        Uses the new expression parser to handle complex expressions correctly.
        """
        target = var_names.get("target", "result")
        expr = self._extract_expression(cobol)

        # Use the new parser for correct operator precedence
        java_expr = self._parse_expression_to_bigdecimal(expr, with_rounding=False)

        return f"BigDecimal {target} = {java_expr};"

    def _generate_bigdecimal_rounded(self, cobol: str, var_names: dict[str, str]) -> str:
        """Generate BigDecimal with explicit rounding (matches COBOL ROUNDED).

        Uses the new expression parser to handle complex expressions correctly.
        A - B - C becomes A.subtract(B).subtract(C), NOT A.subtract(B.subtract(C))
        """
        target = var_names.get("target", "result")
        scale = var_names.get("scale", 2)
        has_rounded = "ROUNDED" in cobol.upper()
        expr = self._extract_expression(cobol)

        # Use the new parser for correct operator precedence and correct scale
        java_expr = self._parse_expression_to_bigdecimal(
            expr, with_rounding=True, has_rounded=has_rounded, scale=scale
        )

        return f"BigDecimal {target} = {java_expr};"

    def reset(self) -> None:
        """Reset the mock LLM state."""
        self.attempt_count = 0
        self._last_error = None
