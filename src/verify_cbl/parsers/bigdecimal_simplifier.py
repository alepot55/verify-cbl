"""BigDecimal simplification for Z3 verification.

This module converts Java BigDecimal method chains to arithmetic notation
that can be parsed and verified by the Z3 SMT solver.

Example:
    amount.add(tax).multiply(rate).setScale(2, RoundingMode.HALF_UP)
    → (amount + tax) * rate

The SimplificationResult also captures the final rounding mode and scale
from the last setScale() call for verification purposes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from verify_cbl.ir.types import RoundingMode


@dataclass
class SimplifierConfig:
    """Configuration for BigDecimal simplification."""

    handle_pow_intvalue: bool = True
    """Auto-fix .pow(var) to .pow(var.intValue())"""

    preserve_setscale_info: bool = True
    """Extract rounding mode and scale from setScale() calls"""

    max_iterations: int = 20
    """Maximum iterations for iterative simplification"""


@dataclass
class SimplificationResult:
    """Result of BigDecimal simplification."""

    simplified_code: str
    """The arithmetic notation code"""

    rounding_mode: str | None = None
    """Extracted rounding mode from final setScale() (e.g., 'HALF_UP', 'DOWN')"""

    scale: int | None = None
    """Extracted scale from final setScale()"""

    constants_replaced: list[str] = field(default_factory=list)
    """List of BigDecimal constants that were replaced (ONE, ZERO, TEN)"""


class BigDecimalSimplifier:
    """Simplifies BigDecimal method chains to arithmetic notation.

    This class handles the conversion of Java BigDecimal expressions
    to a simplified arithmetic form that can be parsed by Z3.

    Handles:
    - Method chains: a.add(b).multiply(c) → (a + b) * c
    - Constants: BigDecimal.ONE → 1, BigDecimal.ZERO → 0
    - Constructors: new BigDecimal("0.5") → 0.5
    - setScale extraction: captures final rounding mode and scale
    - pow with intValue: .pow(var) → .pow(var.intValue())
    """

    # Method to operator mapping
    METHOD_TO_OP = {
        'add': '+',
        'subtract': '-',
        'multiply': '*',
        'divide': '/',
        'pow': '**',
    }

    # BigDecimal constant replacements
    BD_CONSTANTS = {
        r'\bBigDecimal\.ONE\b': '1',
        r'\bBigDecimal\.ZERO\b': '0',
        r'\bBigDecimal\.TEN\b': '10',
    }

    def __init__(self, config: SimplifierConfig | None = None) -> None:
        """Initialize the simplifier.

        Args:
            config: Optional configuration. Uses defaults if not provided.
        """
        self.config = config or SimplifierConfig()

    def simplify(self, code: str) -> SimplificationResult:
        """Simplify BigDecimal code to arithmetic notation.

        Args:
            code: Java code containing BigDecimal expressions.

        Returns:
            SimplificationResult with simplified code and extracted metadata.
        """
        constants_replaced: list[str] = []

        # Extract rounding info BEFORE removing setScale
        rounding_mode, scale = self._extract_final_rounding(code)

        # Remove setScale calls
        code = self._remove_setscale(code)

        # Replace BigDecimal constants
        code, replaced = self._replace_constants(code)
        constants_replaced.extend(replaced)

        # Simplify constructors
        code = self._simplify_constructors(code)

        # Simplify method chains
        code = self._simplify_method_chains(code)

        return SimplificationResult(
            simplified_code=code,
            rounding_mode=rounding_mode,
            scale=scale,
            constants_replaced=constants_replaced,
        )

    def _extract_final_rounding(self, code: str) -> tuple[str | None, int | None]:
        """Extract rounding mode and scale from the FINAL setScale() call.

        The final setScale() determines the COBOL equivalence:
        - ROUNDED keyword → RoundingMode.HALF_UP
        - No ROUNDED → RoundingMode.DOWN (truncation)

        Args:
            code: Java code with potential setScale() calls.

        Returns:
            Tuple of (rounding_mode, scale) or (None, None) if not found.
        """
        # Find all setScale calls
        setscale_pattern = r'\.setScale\s*\(\s*(\d+)\s*,\s*RoundingMode\.(\w+)'
        matches = list(re.finditer(setscale_pattern, code))

        if not matches:
            return None, None

        # Use the LAST match (final setScale determines rounding)
        final_match = matches[-1]
        scale = int(final_match.group(1))
        rounding_mode = final_match.group(2)

        return rounding_mode, scale

    def _remove_setscale(self, code: str) -> str:
        """Remove .setScale(...) calls, handling nested parentheses.

        Args:
            code: Java code with setScale() calls.

        Returns:
            Code with setScale() calls removed.
        """
        while True:
            match = re.search(r'\.setScale\s*\(', code)
            if not match:
                break

            # Find matching closing paren
            start = match.start()
            paren_start = match.end() - 1
            depth = 1
            i = paren_start + 1

            while i < len(code) and depth > 0:
                if code[i] == '(':
                    depth += 1
                elif code[i] == ')':
                    depth -= 1
                i += 1

            # Remove from .setScale to closing paren
            code = code[:start] + code[i:]

        return code

    def _replace_constants(self, code: str) -> tuple[str, list[str]]:
        """Replace BigDecimal constants with numeric literals.

        Args:
            code: Java code with BigDecimal constants.

        Returns:
            Tuple of (modified code, list of replaced constants).
        """
        replaced = []
        for pattern, replacement in self.BD_CONSTANTS.items():
            if re.search(pattern, code):
                replaced.append(replacement)
                code = re.sub(pattern, replacement, code)
        return code, replaced

    def _simplify_constructors(self, code: str) -> str:
        """Simplify BigDecimal constructor patterns.

        Handles:
        - new BigDecimal("0.5") → 0.5
        - BigDecimal.valueOf(x) → x
        - new BigDecimal(String.valueOf(x)) → x
        - new BigDecimal(varName) → varName

        Args:
            code: Java code with BigDecimal constructors.

        Returns:
            Simplified code.
        """
        # new BigDecimal("literal") → literal
        code = re.sub(r'new\s+BigDecimal\s*\(\s*"([^"]+)"\s*\)', r'\1', code)

        # BigDecimal.valueOf(x) → x
        code = re.sub(
            r'BigDecimal\.valueOf\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)',
            r'\1',
            code,
        )

        # new BigDecimal(String.valueOf(x)) → x
        code = re.sub(
            r'new\s+BigDecimal\s*\(\s*String\.valueOf\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)\s*\)',
            r'\1',
            code,
        )

        # new BigDecimal(varName) → varName (but not string literals)
        code = re.sub(
            r'new\s+BigDecimal\s*\(\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\)',
            r'\1',
            code,
        )

        return code

    def _simplify_method_chains(self, code: str) -> str:
        """Simplify BigDecimal method chains to arithmetic.

        Converts patterns like:
        - a.add(b) → (a + b)
        - a.subtract(b) → (a - b)
        - a.multiply(b) → (a * b)
        - a.divide(b) → (a / b)
        - a.pow(n) → (a ** n)

        Handles nested and chained calls correctly.

        Args:
            code: Java code with BigDecimal method chains.

        Returns:
            Arithmetic notation code.
        """
        prev_code = ""

        for _ in range(self.config.max_iterations):
            if code == prev_code:
                break
            prev_code = code

            for method, op in self.METHOD_TO_OP.items():
                result = self._find_method_call(code, method)
                if result:
                    start, end, receiver, argument = result

                    # Recursively simplify receiver and argument
                    receiver_simplified = self._simplify_expression(receiver)
                    arg_simplified = self._simplify_expression(argument)
                    arg_value = self._extract_value(arg_simplified)

                    # Wrap in parens to preserve order of operations
                    replacement = f'({receiver_simplified} {op} {arg_value})'
                    code = code[:start] + replacement + code[end:]
                    break  # Restart with updated code

        return code

    def _simplify_expression(self, expr: str) -> str:
        """Recursively simplify a BigDecimal expression to arithmetic.

        Args:
            expr: Expression to simplify.

        Returns:
            Simplified arithmetic expression.
        """
        # Remove any remaining setScale calls
        expr = self._remove_setscale(expr)

        # Replace constants
        for pattern, replacement in self.BD_CONSTANTS.items():
            expr = re.sub(pattern, replacement, expr)

        # Simplify constructors
        expr = self._simplify_constructors(expr)

        # Iteratively process method calls
        prev_expr = ""
        for _ in range(self.config.max_iterations):
            if expr == prev_expr:
                break
            prev_expr = expr

            # Only process non-pow methods here (pow handled in main loop)
            for method in ['add', 'subtract', 'multiply', 'divide']:
                op = self.METHOD_TO_OP[method]
                result = self._find_method_call(expr, method)
                if result:
                    start, end, receiver, argument = result
                    arg_simplified = self._simplify_expression(argument)
                    arg_value = self._extract_value(arg_simplified)
                    replacement = f'({receiver} {op} {arg_value})'
                    expr = expr[:start] + replacement + expr[end:]
                    break

        return expr

    def _find_method_call(self, code: str, method: str) -> tuple[int, int, str, str] | None:
        """Find a method call like .add(...) handling nested parentheses.

        Args:
            code: Code to search in.
            method: Method name to find (e.g., 'add', 'multiply').

        Returns:
            Tuple of (start_pos, end_pos, receiver, argument) or None.
        """
        pattern = f'.{method}('
        pos = code.find(pattern)
        if pos == -1:
            return None

        # Find the start of the receiver
        receiver_end = pos
        if receiver_end > 0:
            if code[receiver_end - 1] == ')':
                # Find matching open paren for expression receiver
                depth = 1
                i = receiver_end - 2
                while i >= 0 and depth > 0:
                    if code[i] == ')':
                        depth += 1
                    elif code[i] == '(':
                        depth -= 1
                    i -= 1
                receiver_start = i + 1
            else:
                # Find word start for simple variable receiver
                i = receiver_end - 1
                while i >= 0 and (code[i].isalnum() or code[i] == '_'):
                    i -= 1
                receiver_start = i + 1
        else:
            return None

        # Find the argument (content inside parens, handling nesting)
        arg_start = pos + len(pattern)
        depth = 1
        i = arg_start
        while i < len(code) and depth > 0:
            if code[i] == '(':
                depth += 1
            elif code[i] == ')':
                depth -= 1
            i += 1

        if depth != 0:
            return None

        arg_end = i - 1  # Position of closing paren
        receiver = code[receiver_start:receiver_end]
        argument = code[arg_start:arg_end]

        return (receiver_start, i, receiver, argument)

    def _extract_value(self, arg_str: str) -> str:
        """Extract the actual value from BigDecimal constructor or literal.

        Also handles multi-parameter calls like divide(b, 10, RoundingMode.HALF_UP)
        by extracting only the first parameter.

        Args:
            arg_str: Argument string to extract value from.

        Returns:
            Extracted value.
        """
        arg_str = arg_str.strip()

        # Handle multi-parameter case: extract only first param
        if ',' in arg_str:
            # Find first comma that's not inside parentheses
            depth = 0
            for i, ch in enumerate(arg_str):
                if ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
                elif ch == ',' and depth == 0:
                    arg_str = arg_str[:i].strip()
                    break

        # new BigDecimal("0.005") -> 0.005
        bd_match = re.search(r'new\s+BigDecimal\s*\(\s*"([^"]+)"\s*\)', arg_str)
        if bd_match:
            return bd_match.group(1)

        # Just a quoted string "0.005" -> 0.005
        if arg_str.startswith('"') and arg_str.endswith('"'):
            return arg_str[1:-1]

        # Handle var.intValue() -> var (for .pow() arguments)
        int_value_match = re.match(r'([a-zA-Z_][a-zA-Z0-9_]*)\.intValue\s*\(\s*\)', arg_str)
        if int_value_match:
            return int_value_match.group(1)

        # Variable name or number
        return arg_str

    def fix_pow_with_variable(self, java_code: str) -> str:
        """Fix .pow(variable) patterns - BigDecimal.pow() only takes int.

        For integer COBOL variables (PIC 9(n) without V), converts:
        - .pow(years) → .pow(years.intValue())
        - .pow(wsYears) → .pow(wsYears.intValue())

        This is a common LLM mistake when translating COBOL exponentiation.

        Args:
            java_code: Java code with potential .pow(var) patterns.

        Returns:
            Fixed Java code.
        """
        if not self.config.handle_pow_intvalue:
            return java_code

        if ".pow(" not in java_code:
            return java_code

        # Find all .pow(something) patterns where 'something' is a variable name
        pow_pattern = r'\.pow\s*\(\s*([a-zA-Z][a-zA-Z0-9_]*)\s*\)'

        def replace_pow(match: re.Match[str]) -> str:
            var_name = match.group(1)
            # Check if it's already an intValue() call or a literal number
            if var_name == "intValue" or var_name.isdigit():
                return match.group(0)  # Leave as-is
            # Convert to .pow(var.intValue())
            return f".pow({var_name}.intValue())"

        return re.sub(pow_pattern, replace_pow, java_code)

    def clean_llm_output(self, output: str) -> str:
        """Clean up LLM output to extract only the Java code.

        LLMs sometimes include:
        - COBOL statements echoed back
        - Arrow symbols (→) separating COBOL from Java
        - Markdown code blocks
        - Explanatory text

        This function extracts just the Java BigDecimal statement.

        Args:
            output: Raw LLM output.

        Returns:
            Cleaned Java code.
        """
        if not output:
            return output

        # Remove markdown code blocks
        output = re.sub(r'```(?:java)?\n?', '', output)
        output = re.sub(r'```', '', output)

        # If output contains → (arrow), take only the Java part (after arrow)
        if '→' in output:
            parts = output.split('→')
            output = parts[-1].strip()

        # If output contains "BigDecimal", extract just that line
        lines = output.strip().split('\n')
        java_lines = []
        for line in lines:
            line = line.strip()
            # Skip lines that look like COBOL (start with COMPUTE, contain WS-)
            if line.upper().startswith('COMPUTE'):
                continue
            # Keep lines that look like Java
            if 'BigDecimal' in line or line.startswith('//') or not line:
                java_lines.append(line)
            elif java_lines and (line.startswith('.') or line.startswith(')')):
                # Continuation of previous line
                java_lines[-1] += ' ' + line

        # If we found Java lines, use them; otherwise return cleaned original
        if java_lines:
            output = '\n'.join(java_lines)

        return output.strip()
