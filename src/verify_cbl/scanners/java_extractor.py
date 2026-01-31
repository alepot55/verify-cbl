"""Java arithmetic statement extractor.

This module extracts arithmetic statements from Java source code
without requiring @VERIFY-COBOL annotations. It identifies:
- BigDecimal operations (multiply, divide, add, subtract, setScale)
- Primitive arithmetic (*, /, +, -)
- Assignments to numeric fields

The extractor maps Java variable names to COBOL conventions:
    grossPay -> WS-GROSS-PAY
    taxAmount -> WS-TAX-AMOUNT
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class JavaArithmeticStatement:
    """An extracted Java arithmetic statement.

    Attributes:
        target: The target variable name (Java convention).
        expression: The full expression string.
        line_number: Line number in source file.
        line_content: Full line content.
        rounding_mode: Detected rounding mode (if setScale used).
        is_bigdecimal: Whether BigDecimal operations are used.
        method_name: Containing method name.
        inferred_cobol_vars: Set of inferred COBOL variable names.
    """

    target: str
    expression: str
    line_number: int
    line_content: str
    rounding_mode: str | None = None
    is_bigdecimal: bool = False
    method_name: str | None = None
    inferred_cobol_vars: set[str] = field(default_factory=set)


@dataclass
class JavaField:
    """A Java class field.

    Attributes:
        name: Field name.
        type: Field type (BigDecimal, double, etc.).
        initial_value: Initial value if specified.
        line_number: Line number.
    """

    name: str
    type: str
    initial_value: str | None = None
    line_number: int = 0


@dataclass
class JavaExtractionResult:
    """Result of extracting from a Java file.

    Attributes:
        statements: List of arithmetic statements.
        fields: List of class fields.
        class_name: Detected class name.
        source_file: Source file path.
        errors: Any extraction errors.
    """

    statements: list[JavaArithmeticStatement] = field(default_factory=list)
    fields: list[JavaField] = field(default_factory=list)
    class_name: str | None = None
    source_file: str = ""
    errors: list[str] = field(default_factory=list)


def java_to_cobol_name(java_name: str) -> str:
    """Convert Java camelCase to COBOL WS-NAME-STYLE.

    Args:
        java_name: Java variable name (e.g., grossPay, taxAmount).

    Returns:
        COBOL-style name (e.g., WS-GROSS-PAY, WS-TAX-AMOUNT).

    Examples:
        >>> java_to_cobol_name("grossPay")
        'WS-GROSS-PAY'
        >>> java_to_cobol_name("netSalary")
        'WS-NET-SALARY'
        >>> java_to_cobol_name("this.grossPay")
        'WS-GROSS-PAY'
    """
    # Remove 'this.' prefix
    if java_name.startswith("this."):
        java_name = java_name[5:]

    # Handle already-COBOL names
    if java_name.upper() == java_name and "-" in java_name:
        return java_name

    # Convert camelCase to UPPER-KEBAB
    result = []
    for i, char in enumerate(java_name):
        if char.isupper() and i > 0:
            result.append("-")
        result.append(char.upper())

    name = "".join(result)

    # Add WS- prefix if not present
    if not name.startswith("WS-"):
        name = "WS-" + name

    return name


def cobol_to_java_name(cobol_name: str) -> str:
    """Convert COBOL WS-NAME-STYLE to Java camelCase.

    Args:
        cobol_name: COBOL variable name (e.g., WS-GROSS-PAY).

    Returns:
        Java-style name (e.g., grossPay).

    Examples:
        >>> cobol_to_java_name("WS-GROSS-PAY")
        'grossPay'
        >>> cobol_to_java_name("WS-NET-SALARY")
        'netSalary'
    """
    # Remove WS- prefix
    name = cobol_name.upper()
    if name.startswith("WS-"):
        name = name[3:]

    # Split by dash and convert to camelCase
    parts = name.split("-")
    if not parts:
        return cobol_name.lower()

    result = parts[0].lower()
    for part in parts[1:]:
        result += part.capitalize()

    return result


class JavaStatementExtractor:
    """Extract arithmetic statements from Java source code.

    This extractor finds all numeric computations without requiring
    annotations, enabling automatic comparison with COBOL statements.

    Example:
        >>> extractor = JavaStatementExtractor()
        >>> result = extractor.extract_file("Payroll.java")
        >>> for stmt in result.statements:
        ...     print(f"Line {stmt.line_number}: {stmt.target} = {stmt.expression}")
    """

    # Class declaration pattern
    CLASS_PATTERN = re.compile(
        r"(?:public|private|protected)?\s*class\s+(\w+)",
        re.IGNORECASE,
    )

    # Method declaration pattern
    METHOD_PATTERN = re.compile(
        r"(?:public|private|protected|static|\s)+"
        r"(?:void|\w+)\s+(\w+)\s*\(",
        re.IGNORECASE,
    )

    # Field declaration pattern
    FIELD_PATTERN = re.compile(
        r"private\s+"
        r"(BigDecimal|double|float|int|long)\s+"
        r"(\w+)\s*"
        r"(?:=\s*(.+?))?\s*;",
        re.IGNORECASE,
    )

    # BigDecimal assignment pattern
    BIGDECIMAL_ASSIGNMENT = re.compile(
        r"(?:this\.)?(\w+)\s*=\s*"
        r"(?:this\.)?(\w+)\s*\."
        r"(multiply|divide|add|subtract)\s*\("
        r"(.+?)\s*\)"
        r"(?:\s*\.setScale\s*\(\s*(\d+)\s*,\s*RoundingMode\.(\w+)\s*\))?\s*;",
        re.IGNORECASE,
    )

    # Simple arithmetic assignment pattern
    ARITHMETIC_ASSIGNMENT = re.compile(
        r"(?:double|float|BigDecimal)?\s*"
        r"(?:this\.)?(\w+)\s*=\s*"
        r"(?:this\.)?(.+?)\s*;",
        re.IGNORECASE,
    )

    # setScale pattern for rounding detection
    SETSCALE_PATTERN = re.compile(
        r"setScale\s*\(\s*(\d+)\s*,\s*RoundingMode\.(\w+)\s*\)",
        re.IGNORECASE,
    )

    # BigDecimal method call pattern
    BIGDECIMAL_METHOD = re.compile(
        r"\.\s*(multiply|divide|add|subtract)\s*\(",
        re.IGNORECASE,
    )

    # Variable reference pattern (for extracting used variables)
    VARIABLE_REF = re.compile(r"(?:this\.)?([a-zA-Z_]\w*)")

    def __init__(self) -> None:
        """Initialize the extractor."""
        self._known_methods = {
            "multiply",
            "divide",
            "add",
            "subtract",
            "setScale",
            "valueOf",
            "compareTo",
            "equals",
            "toString",
            "doubleValue",
            "intValue",
        }
        self._known_types = {
            "BigDecimal",
            "double",
            "float",
            "int",
            "long",
            "String",
            "void",
        }
        self._known_keywords = {
            "new",
            "this",
            "return",
            "if",
            "else",
            "for",
            "while",
            "public",
            "private",
            "protected",
            "static",
            "final",
            "class",
            "import",
            "package",
        }

    def extract_file(self, file_path: str | Path) -> JavaExtractionResult:
        """Extract arithmetic statements from a Java file.

        Args:
            file_path: Path to the Java source file.

        Returns:
            JavaExtractionResult with statements and fields.
        """
        path = Path(file_path)
        if not path.exists():
            return JavaExtractionResult(
                source_file=str(path),
                errors=[f"File not found: {path}"],
            )

        content = path.read_text(encoding="utf-8", errors="replace")
        return self.extract_content(content, source_file=str(path))

    def extract_content(
        self, content: str, source_file: str = "<string>"
    ) -> JavaExtractionResult:
        """Extract arithmetic statements from Java content.

        Args:
            content: Java source code content.
            source_file: Name of the source file.

        Returns:
            JavaExtractionResult with statements and fields.
        """
        result = JavaExtractionResult(source_file=source_file)
        lines = content.split("\n")

        # Detect class name
        class_match = self.CLASS_PATTERN.search(content)
        if class_match:
            result.class_name = class_match.group(1)

        current_method: str | None = None

        for i, line in enumerate(lines):
            line_number = i + 1
            stripped = line.strip()

            # Skip empty lines and comments
            if not stripped or stripped.startswith("//") or stripped.startswith("/*"):
                continue

            # Track current method
            method_match = self.METHOD_PATTERN.search(line)
            if method_match:
                current_method = method_match.group(1)

            # Extract fields
            field_match = self.FIELD_PATTERN.search(line)
            if field_match:
                result.fields.append(
                    JavaField(
                        name=field_match.group(2),
                        type=field_match.group(1),
                        initial_value=field_match.group(3),
                        line_number=line_number,
                    )
                )
                continue

            # Extract arithmetic statements
            stmt = self._extract_statement(line, line_number, current_method)
            if stmt:
                result.statements.append(stmt)

        return result

    def _extract_statement(
        self,
        line: str,
        line_number: int,
        method_name: str | None,
    ) -> JavaArithmeticStatement | None:
        """Extract an arithmetic statement from a line."""
        stripped = line.strip()

        # Skip non-assignment lines
        if "=" not in stripped or stripped.startswith("if") or stripped.startswith("return"):
            return None

        # Skip comparisons (==, !=, <=, >=)
        if "==" in stripped or "!=" in stripped:
            return None

        # Check for BigDecimal operations
        is_bigdecimal = bool(self.BIGDECIMAL_METHOD.search(stripped))

        # Try BigDecimal pattern first
        bd_match = self.BIGDECIMAL_ASSIGNMENT.search(stripped)
        if bd_match:
            target = bd_match.group(1)
            operand1 = bd_match.group(2)
            operation = bd_match.group(3)
            operand2 = bd_match.group(4)
            scale = bd_match.group(5)
            rounding = bd_match.group(6)

            # Build expression string
            expression = f"{operand1}.{operation}({operand2})"
            if scale and rounding:
                expression += f".setScale({scale}, RoundingMode.{rounding})"

            stmt = JavaArithmeticStatement(
                target=target,
                expression=expression,
                line_number=line_number,
                line_content=stripped,
                rounding_mode=rounding,
                is_bigdecimal=True,
                method_name=method_name,
            )

            # Infer COBOL variable names
            stmt.inferred_cobol_vars = self._extract_cobol_vars(expression, target)
            return stmt

        # Try simple arithmetic pattern
        arith_match = self.ARITHMETIC_ASSIGNMENT.match(stripped)
        if arith_match:
            target = arith_match.group(1)
            expression = arith_match.group(2)

            # Skip if expression is just a literal or constructor
            if expression.strip().startswith("new "):
                return None
            if expression.strip().startswith("BigDecimal."):
                return None
            if re.match(r"^[\d.]+$", expression.strip()):
                return None

            # Check for setScale
            setscale_match = self.SETSCALE_PATTERN.search(expression)
            rounding_mode = setscale_match.group(2) if setscale_match else None

            # Skip if no arithmetic operations
            has_arithmetic = any(
                op in expression for op in ["*", "/", "+", "-", "multiply", "divide", "add", "subtract"]
            )
            if not has_arithmetic:
                return None

            stmt = JavaArithmeticStatement(
                target=target,
                expression=expression,
                line_number=line_number,
                line_content=stripped,
                rounding_mode=rounding_mode,
                is_bigdecimal=is_bigdecimal,
                method_name=method_name,
            )

            stmt.inferred_cobol_vars = self._extract_cobol_vars(expression, target)
            return stmt

        return None

    def _extract_cobol_vars(self, expression: str, target: str) -> set[str]:
        """Extract and convert variable names to COBOL format."""
        cobol_vars: set[str] = set()

        # Add target variable
        cobol_vars.add(java_to_cobol_name(target))

        # Find all variable references
        for match in self.VARIABLE_REF.finditer(expression):
            var_name = match.group(1)

            # Skip known methods, types, and keywords
            if var_name.lower() in self._known_methods:
                continue
            if var_name in self._known_types:
                continue
            if var_name.lower() in self._known_keywords:
                continue
            if var_name == "RoundingMode":
                continue

            # Skip if it looks like a method call (followed by '(')
            pos = match.end()
            if pos < len(expression) and expression[pos] == "(":
                continue

            cobol_vars.add(java_to_cobol_name(var_name))

        return cobol_vars
