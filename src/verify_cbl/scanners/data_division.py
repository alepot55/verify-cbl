"""COBOL DATA DIVISION scanner.

This module scans COBOL source files to extract variable definitions
from the DATA DIVISION section, automatically populating the SymbolTable.

Supported PIC formats:
    - PIC 99V99 (implicit digits)
    - PIC 9(5)V99 (parenthesized count)
    - PIC S9(5)V99 (signed - treated as numeric)
    - PIC 9(5)V9(2) (both parts parenthesized)
    - COMP-3 (packed decimal, treated as regular numeric)

Example usage:
    >>> scanner = DataDivisionScanner()
    >>> symbols = scanner.scan_file("legacy.cbl")
    >>> for var in symbols.all_variables():
    ...     print(f"{var.name}: {var.integer_digits}.{var.decimal_digits}")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from verify_cbl.parsers.cobol import SymbolTable, VariableInfo


@dataclass
class CobolVariable:
    """Extracted COBOL variable definition.

    Attributes:
        name: Variable name (DATA-NAME).
        level: Level number (01, 05, 77, etc.).
        pic: PIC clause string.
        value: Initial VALUE if specified.
        usage: USAGE clause (COMP-3, etc.).
        line_number: Line number in source file.
    """

    name: str
    level: int
    pic: str | None = None
    value: str | None = None
    usage: str | None = None
    line_number: int = 0


@dataclass
class ScanResult:
    """Result of scanning a COBOL file.

    Attributes:
        variables: List of extracted variables.
        symbol_table: Populated SymbolTable ready for use.
        source_file: Path to the scanned file.
        errors: Any parsing errors encountered.
    """

    variables: list[CobolVariable] = field(default_factory=list)
    symbol_table: SymbolTable = field(default_factory=SymbolTable)
    source_file: str = ""
    errors: list[str] = field(default_factory=list)


class DataDivisionScanner:
    """Scanner for COBOL DATA DIVISION sections.

    Extracts variable definitions with PIC clauses and populates
    a SymbolTable for use with the verification engine.

    Example:
        >>> scanner = DataDivisionScanner()
        >>> result = scanner.scan_file("payroll.cbl")
        >>> print(f"Found {len(result.variables)} variables")
        >>> symbols = result.symbol_table
    """

    # Pattern to match DATA DIVISION start
    DATA_DIVISION_PATTERN = re.compile(
        r"^\s*DATA\s+DIVISION\s*\.\s*$", re.IGNORECASE | re.MULTILINE
    )

    # Pattern to match PROCEDURE DIVISION (end of DATA DIVISION)
    PROCEDURE_DIVISION_PATTERN = re.compile(
        r"^\s*PROCEDURE\s+DIVISION", re.IGNORECASE | re.MULTILINE
    )

    # Pattern to match a variable definition line
    # Matches: 01 VAR-NAME PIC 9(5)V99.
    #          05 AMOUNT PIC S9(7)V9(2) VALUE 0.
    #          77 COUNTER PIC 9(5) COMP-3.
    VARIABLE_PATTERN = re.compile(
        r"""
        ^\s*                           # Leading whitespace
        (?P<level>\d{1,2})             # Level number (01-99)
        \s+                            # Required whitespace
        (?P<name>[A-Z][A-Z0-9\-]*)     # Variable name
        \s+                            # Required whitespace
        (?:PIC(?:TURE)?\s+)?           # Optional PIC/PICTURE keyword
        (?P<pic>[S9VXA()\d]+)?         # PIC clause (9(5)V99, etc.)
        (?:\s+VALUE\s+(?P<value>-?\d+(?:\.\d+)?|\"[^\"]*\"|'[^']*'|[A-Z][A-Z0-9-]*))?  # Optional VALUE clause
        (?:\s+(?P<usage>COMP(?:-[0-9])?|BINARY|PACKED-DECIMAL))? # Optional USAGE
        \s*\.?                         # Optional period
        """,
        re.IGNORECASE | re.VERBOSE | re.MULTILINE,
    )

    # Alternative simpler pattern for PIC on separate line or complex formats
    PIC_LINE_PATTERN = re.compile(
        r"""
        ^\s*                           # Leading whitespace
        (?P<level>\d{1,2})             # Level number
        \s+                            # Required whitespace
        (?P<name>[A-Z][A-Z0-9\-]*)     # Variable name
        """,
        re.IGNORECASE | re.VERBOSE,
    )

    PIC_CLAUSE_PATTERN = re.compile(
        r"PIC(?:TURE)?\s+(?P<pic>[S9VXA()\d]+)", re.IGNORECASE
    )

    VALUE_CLAUSE_PATTERN = re.compile(
        r"VALUE\s+(?P<value>-?\d+(?:\.\d+)?|\"[^\"]*\"|'[^']*'|[A-Z][A-Z0-9-]*)", re.IGNORECASE
    )

    USAGE_CLAUSE_PATTERN = re.compile(
        r"(?P<usage>COMP(?:-[0-9])?|BINARY|PACKED-DECIMAL)", re.IGNORECASE
    )

    def __init__(self) -> None:
        """Initialize the scanner."""
        pass

    def scan_file(self, file_path: str | Path) -> ScanResult:
        """Scan a COBOL file and extract variable definitions.

        Args:
            file_path: Path to the COBOL source file.

        Returns:
            ScanResult with variables and populated SymbolTable.
        """
        path = Path(file_path)
        if not path.exists():
            return ScanResult(
                source_file=str(path),
                errors=[f"File not found: {path}"],
            )

        content = path.read_text(encoding="utf-8", errors="replace")
        return self.scan_content(content, source_file=str(path))

    def scan_content(self, content: str, source_file: str = "<string>") -> ScanResult:
        """Scan COBOL content and extract variable definitions.

        Args:
            content: COBOL source code content.
            source_file: Name of the source file (for error messages).

        Returns:
            ScanResult with variables and populated SymbolTable.
        """
        result = ScanResult(source_file=source_file)

        # Find DATA DIVISION section
        data_div_match = self.DATA_DIVISION_PATTERN.search(content)
        if not data_div_match:
            # No DATA DIVISION found - might be a copybook or partial file
            # Try to scan the entire content
            data_section = content
        else:
            # Find end of DATA DIVISION (PROCEDURE DIVISION or end of file)
            proc_div_match = self.PROCEDURE_DIVISION_PATTERN.search(
                content, data_div_match.end()
            )
            if proc_div_match:
                data_section = content[data_div_match.end() : proc_div_match.start()]
            else:
                data_section = content[data_div_match.end() :]

        # Parse variable definitions
        variables = self._parse_variables(data_section, result)
        result.variables = variables

        # Populate symbol table
        for var in variables:
            if var.pic:
                try:
                    result.symbol_table.define(var.name, var.pic)
                except ValueError as e:
                    result.errors.append(f"Line {var.line_number}: {e}")

        return result

    def _parse_variables(
        self, content: str, result: ScanResult
    ) -> list[CobolVariable]:
        """Parse variable definitions from DATA DIVISION content."""
        variables: list[CobolVariable] = []
        lines = content.split("\n")

        current_line = 0
        i = 0

        while i < len(lines):
            line = lines[i]
            current_line = i + 1

            # Skip empty lines and comments (lines starting with * in column 7)
            stripped = line.strip()
            if not stripped or (len(line) > 6 and line[6] == "*"):
                i += 1
                continue

            # Try to match variable pattern
            var = self._parse_variable_line(line, current_line)
            if var:
                # Check if PIC clause continues on next line
                # BUT only if the next line looks like a continuation (not a new variable)
                if not var.pic and i + 1 < len(lines):
                    next_line = lines[i + 1]
                    # Check if next line starts a new variable (has level number)
                    next_stripped = next_line[6:].strip() if len(next_line) > 6 else next_line.strip()
                    if not (next_stripped and next_stripped[0].isdigit()):
                        # Not a new variable, might be continuation
                        pic_match = self.PIC_CLAUSE_PATTERN.search(next_line)
                        if pic_match:
                            var.pic = pic_match.group("pic")
                            i += 1

                            # Also check for VALUE and USAGE on continuation
                            value_match = self.VALUE_CLAUSE_PATTERN.search(next_line)
                            if value_match:
                                var.value = value_match.group("value")

                            usage_match = self.USAGE_CLAUSE_PATTERN.search(next_line)
                            if usage_match:
                                var.usage = usage_match.group("usage")

                # Only include variables with numeric PIC clauses
                if var.pic and self._is_numeric_pic(var.pic):
                    variables.append(var)

            i += 1

        return variables

    def _parse_variable_line(self, line: str, line_number: int) -> CobolVariable | None:
        """Parse a single line for variable definition."""
        # Handle COBOL fixed format (columns 7-72 are code)
        if len(line) > 6:
            # Skip sequence numbers (columns 1-6) and indicator (column 7)
            code_part = line[6:72] if len(line) > 72 else line[6:]
        else:
            code_part = line

        # Try full variable pattern first
        match = self.VARIABLE_PATTERN.match(code_part)
        if match:
            return CobolVariable(
                name=match.group("name").upper(),
                level=int(match.group("level")),
                pic=match.group("pic").upper() if match.group("pic") else None,
                value=match.group("value") if match.group("value") else None,
                usage=match.group("usage").upper() if match.group("usage") else None,
                line_number=line_number,
            )

        # Try simpler pattern (name without PIC on same line)
        match = self.PIC_LINE_PATTERN.match(code_part)
        if match:
            var = CobolVariable(
                name=match.group("name").upper(),
                level=int(match.group("level")),
                line_number=line_number,
            )

            # Look for PIC, VALUE, USAGE in rest of line
            rest = code_part[match.end() :]

            pic_match = self.PIC_CLAUSE_PATTERN.search(rest)
            if pic_match:
                var.pic = pic_match.group("pic").upper()

            value_match = self.VALUE_CLAUSE_PATTERN.search(rest)
            if value_match:
                var.value = value_match.group("value")

            usage_match = self.USAGE_CLAUSE_PATTERN.search(rest)
            if usage_match:
                var.usage = usage_match.group("usage").upper()

            return var

        return None

    def _is_numeric_pic(self, pic: str) -> bool:
        """Check if a PIC clause represents a numeric type.

        Numeric PICs contain 9, V, S, P but not X or A.
        """
        pic_upper = pic.upper()
        # Must contain 9 and not contain X or A
        return "9" in pic_upper and "X" not in pic_upper and "A" not in pic_upper


class JavaAnnotationScanner:
    """Scanner for Java files with @VERIFY-COBOL annotations.

    Extracts verification annotations from Java source files that
    link Java expressions to COBOL COMPUTE statements.

    Annotation format:
        // @VERIFY-COBOL: COMPUTE RESULT ROUNDED = AMOUNT * RATE.

    Example:
        >>> scanner = JavaAnnotationScanner()
        >>> annotations = scanner.scan_file("Calculator.java")
        >>> for ann in annotations:
        ...     print(f"Line {ann.line_number}: {ann.cobol_statement}")
    """

    # Pattern to match @VERIFY-COBOL annotations
    ANNOTATION_PATTERN = re.compile(
        r"""
        //\s*@VERIFY-COBOL\s*:\s*  # Annotation marker
        (?P<cobol>.+?)             # COBOL statement
        (?:\s*$|\s*//)             # End of annotation
        """,
        re.VERBOSE,
    )

    # Pattern to extract Java expression from next line(s)
    # Matches: varName = expression;
    JAVA_EXPRESSION_PATTERN = re.compile(
        r"""
        (?:BigDecimal|double|float|int|long)?\s*  # Optional type
        (?P<target>\w+)\s*=\s*                     # Target variable
        (?P<expression>.+?);                       # Expression
        """,
        re.VERBOSE,
    )

    # Pattern to detect method/class declarations (to skip them)
    METHOD_PATTERN = re.compile(
        r"""
        (?:public|private|protected|static|\s)+  # Modifiers
        (?:void|\w+)\s+                           # Return type
        \w+\s*\(                                  # Method name and paren
        """,
        re.VERBOSE,
    )

    def __init__(self) -> None:
        """Initialize the scanner."""
        pass

    def scan_file(self, file_path: str | Path) -> list[VerificationAnnotation]:
        """Scan a Java file for @VERIFY-COBOL annotations.

        Args:
            file_path: Path to the Java source file.

        Returns:
            List of VerificationAnnotation objects.
        """
        path = Path(file_path)
        if not path.exists():
            return []

        content = path.read_text(encoding="utf-8", errors="replace")
        return self.scan_content(content)

    def scan_content(self, content: str) -> list[VerificationAnnotation]:
        """Scan Java content for @VERIFY-COBOL annotations.

        Args:
            content: Java source code content.

        Returns:
            List of VerificationAnnotation objects.
        """
        annotations: list[VerificationAnnotation] = []
        lines = content.split("\n")

        for i, line in enumerate(lines):
            line_number = i + 1
            match = self.ANNOTATION_PATTERN.search(line)
            if match:
                cobol_statement = match.group("cobol").strip()

                # Look for Java expression in subsequent lines
                # Skip method declarations, class definitions, braces, etc.
                java_expression = None
                for j in range(i + 1, min(i + 10, len(lines))):
                    candidate = lines[j].strip()

                    # Skip empty lines and comments
                    if not candidate or candidate.startswith("//"):
                        continue

                    # Skip method/class declarations
                    if self.METHOD_PATTERN.match(candidate):
                        continue

                    # Skip opening braces
                    if candidate == "{":
                        continue

                    # Skip closing braces
                    if candidate == "}":
                        break  # Hit end of method, stop searching

                    # Look for assignment expression
                    java_match = self.JAVA_EXPRESSION_PATTERN.search(candidate)
                    if java_match:
                        java_expression = (
                            f"{java_match.group('target')} = "
                            f"{java_match.group('expression')}"
                        )
                        break

                annotations.append(
                    VerificationAnnotation(
                        cobol_statement=cobol_statement,
                        java_expression=java_expression,
                        line_number=line_number,
                    )
                )

        return annotations


@dataclass
class VerificationAnnotation:
    """A verification annotation linking COBOL and Java code.

    Attributes:
        cobol_statement: The COBOL COMPUTE statement.
        java_expression: The corresponding Java expression.
        line_number: Line number of the annotation.
    """

    cobol_statement: str
    java_expression: str | None
    line_number: int
