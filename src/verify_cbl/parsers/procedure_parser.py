"""
COBOL Procedure Division Parser.

Parses the PROCEDURE DIVISION of COBOL programs into paragraphs and
classifies individual statements.
"""

from __future__ import annotations

import re

from verify_cbl.parsers.statement_types import (
    StatementType,
    CobolStatement,
    CobolParagraph,
)


class StatementClassifier:
    """Classifies COBOL statements by type."""

    # Keywords that identify mathematical statements
    MATH_KEYWORDS = {
        "COMPUTE": StatementType.COMPUTE,
        "ADD": StatementType.ADD,
        "SUBTRACT": StatementType.SUBTRACT,
        "MULTIPLY": StatementType.MULTIPLY,
        "DIVIDE": StatementType.DIVIDE,
    }

    # Keywords for control flow
    CONTROL_KEYWORDS = {
        "IF": StatementType.IF,
        "ELSE": StatementType.ELSE,
        "END-IF": StatementType.END_IF,
        "EVALUATE": StatementType.EVALUATE,
        "WHEN": StatementType.WHEN,
        "END-EVALUATE": StatementType.END_EVALUATE,
        "PERFORM": StatementType.PERFORM,
        "GO": StatementType.GO_TO,
        "EXIT": StatementType.EXIT,
        "CONTINUE": StatementType.CONTINUE,
    }

    # Keywords for I/O
    IO_KEYWORDS = {
        "READ": StatementType.READ,
        "WRITE": StatementType.WRITE,
        "DISPLAY": StatementType.DISPLAY,
        "ACCEPT": StatementType.ACCEPT,
        "OPEN": StatementType.OPEN,
        "CLOSE": StatementType.CLOSE,
        "CALL": StatementType.CALL,
        "RETURN": StatementType.RETURN,
    }

    # Keywords for data manipulation
    DATA_KEYWORDS = {
        "MOVE": StatementType.MOVE,
        "INITIALIZE": StatementType.INITIALIZE,
        "STRING": StatementType.STRING,
        "UNSTRING": StatementType.UNSTRING,
        "INSPECT": StatementType.INSPECT,
        "SET": StatementType.SET,
        "SEARCH": StatementType.SEARCH,
        "SORT": StatementType.SORT,
    }

    # Patterns for extracting variables
    VARIABLE_PATTERN = re.compile(r"\b([A-Z][A-Z0-9\-]*)\b", re.IGNORECASE)
    TARGET_PATTERN = re.compile(
        r"(?:COMPUTE|ADD|SUBTRACT|MULTIPLY|DIVIDE)\s+([A-Z][A-Z0-9\-]*)",
        re.IGNORECASE,
    )

    # Keywords to exclude when extracting variables
    EXCLUDED_KEYWORDS = frozenset({
        "COMPUTE", "ADD", "SUBTRACT", "MULTIPLY", "DIVIDE",
        "TO", "FROM", "BY", "GIVING", "ROUNDED",
        "IF", "ELSE", "END-IF", "THEN",
        "PERFORM", "UNTIL", "VARYING", "TIMES",
        "MOVE", "DISPLAY", "ACCEPT", "READ", "WRITE", "INTO",
        "EVALUATE", "WHEN", "OTHER", "END-EVALUATE",
        "TRUE", "FALSE", "NOT", "AND", "OR", "SECTION",
        "CALL", "USING", "RETURNING", "EXIT", "CONTINUE",
        "SET", "SEARCH", "SORT", "INITIALIZE", "STRING", "UNSTRING",
        "INSPECT", "REPLACING", "TALLYING", "LEADING", "TRAILING",
        "OPEN", "CLOSE", "INPUT", "OUTPUT", "EXTEND", "RETURN",
        "GO", "GOBACK", "STOP", "RUN", "THRU", "THROUGH",
        "EQUAL", "GREATER", "LESS", "THAN", "ZERO", "ZEROS", "ZEROES",
        "SPACE", "SPACES", "HIGH-VALUES", "LOW-VALUES", "QUOTE", "QUOTES",
        "ALL", "LENGTH", "FUNCTION", "UPON", "CONSOLE",
    })

    def classify(self, statement: str, line_number: int = 0) -> CobolStatement:
        """Classify a COBOL statement and extract metadata."""
        statement_upper = statement.upper().strip()

        # Remove leading/trailing periods
        if statement_upper.endswith("."):
            statement_upper = statement_upper[:-1].strip()

        # Get first word
        words = statement_upper.split()
        if not words:
            return CobolStatement(
                type=StatementType.UNKNOWN,
                text=statement,
                line_number=line_number,
            )

        first_word = words[0]

        # Check for section/paragraph markers
        if statement_upper.endswith("SECTION"):
            return CobolStatement(
                type=StatementType.SECTION,
                text=statement,
                line_number=line_number,
            )

        if "STOP RUN" in statement_upper:
            return CobolStatement(
                type=StatementType.STOP_RUN,
                text=statement,
                line_number=line_number,
            )

        # Check math keywords
        if first_word in self.MATH_KEYWORDS:
            stmt = CobolStatement(
                type=self.MATH_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                is_mathematical=True,
            )
            stmt.variables_used = self._extract_variables(statement)
            stmt.target_variable = self._extract_target(statement)
            return stmt

        # Check control keywords
        if first_word in self.CONTROL_KEYWORDS:
            return CobolStatement(
                type=self.CONTROL_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                variables_used=self._extract_variables(statement),
            )

        # Check I/O keywords
        if first_word in self.IO_KEYWORDS:
            return CobolStatement(
                type=self.IO_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                variables_used=self._extract_variables(statement),
            )

        # Check data keywords
        if first_word in self.DATA_KEYWORDS:
            return CobolStatement(
                type=self.DATA_KEYWORDS[first_word],
                text=statement,
                line_number=line_number,
                variables_used=self._extract_variables(statement),
            )

        # Check if it looks like a paragraph name (word followed by period or nothing)
        if len(words) == 1 or (len(words) == 2 and words[1] == "."):
            return CobolStatement(
                type=StatementType.PARAGRAPH,
                text=statement,
                line_number=line_number,
            )

        return CobolStatement(
            type=StatementType.UNKNOWN,
            text=statement,
            line_number=line_number,
            variables_used=self._extract_variables(statement),
        )

    def _extract_variables(self, statement: str) -> list[str]:
        """Extract variable names from a statement."""
        matches = self.VARIABLE_PATTERN.findall(statement)
        return [m.upper() for m in matches if m.upper() not in self.EXCLUDED_KEYWORDS]

    def _extract_target(self, statement: str) -> str | None:
        """Extract target variable from a math statement."""
        match = self.TARGET_PATTERN.search(statement)
        return match.group(1).upper() if match else None


class ProcedureDivisionParser:
    """Parses the PROCEDURE DIVISION into paragraphs and statements."""

    PROCEDURE_DIV_PATTERN = re.compile(
        r"PROCEDURE\s+DIVISION", re.IGNORECASE
    )

    PARAGRAPH_PATTERN = re.compile(
        r"^\s*([A-Z][A-Z0-9\-]*)\s*(?:SECTION)?\.?\s*$", re.IGNORECASE
    )

    # Keywords that start statements (not paragraph names)
    STATEMENT_KEYWORDS = [
        "IF ", "PERFORM ", "MOVE ", "COMPUTE ",
        "ADD ", "SUBTRACT ", "MULTIPLY ", "DIVIDE ", "DISPLAY ",
        "ACCEPT ", "READ ", "WRITE ", "EVALUATE ", "WHEN ", "GO ", "STOP "
    ]

    # Keywords that can appear alone (with just a period)
    STANDALONE_KEYWORDS = frozenset({"ELSE", "END-IF", "END-EVALUATE", "END-PERFORM"})

    def __init__(self) -> None:
        self.classifier = StatementClassifier()

    def parse_file(self, content: str) -> list[CobolParagraph]:
        """Parse PROCEDURE DIVISION into paragraphs."""
        # Find PROCEDURE DIVISION
        match = self.PROCEDURE_DIV_PATTERN.search(content)
        if not match:
            return []

        proc_content = content[match.end():]
        return self._parse_paragraphs(proc_content)

    def _parse_paragraphs(self, content: str) -> list[CobolParagraph]:
        """Parse content into paragraphs."""
        paragraphs: list[CobolParagraph] = []
        lines = content.split("\n")

        current_paragraph: CobolParagraph | None = None
        current_statement_lines: list[str] = []
        statement_start_line = 0

        for i, line in enumerate(lines):
            line_number = i + 1

            # Handle COBOL fixed format
            if len(line) > 6:
                # Skip comment lines (column 7 is *)
                if line[6] == "*":
                    continue
                # Extract code area (columns 7-80)
                code_part = line[6:80] if len(line) > 80 else line[6:]
            else:
                code_part = line

            stripped = code_part.strip()
            if not stripped:
                continue

            # Check for paragraph/section header
            para_match = self.PARAGRAPH_PATTERN.match(stripped)
            stripped_upper = stripped.upper().rstrip(".")

            is_keyword_statement = (
                any(stripped.upper().startswith(kw) for kw in self.STATEMENT_KEYWORDS) or
                stripped.upper().startswith("END-") or
                stripped_upper in self.STANDALONE_KEYWORDS
            )

            if para_match and not is_keyword_statement:
                # Save any pending statement
                if current_statement_lines and current_paragraph:
                    stmt_text = " ".join(current_statement_lines)
                    stmt = self.classifier.classify(stmt_text, statement_start_line)
                    current_paragraph.statements.append(stmt)
                    current_statement_lines = []

                # Start new paragraph
                if current_paragraph:
                    current_paragraph.line_end = line_number - 1
                    paragraphs.append(current_paragraph)

                current_paragraph = CobolParagraph(
                    name=para_match.group(1).upper(),
                    line_start=line_number,
                )
                continue

            # Initialize default paragraph if none exists
            if current_paragraph is None:
                current_paragraph = CobolParagraph(
                    name="MAIN",
                    line_start=line_number,
                )

            # Accumulate statement lines
            if not current_statement_lines:
                statement_start_line = line_number

            current_statement_lines.append(stripped)

            # Check if statement is complete (ends with period)
            if stripped.endswith("."):
                stmt_text = " ".join(current_statement_lines)
                # Skip trivial statements (just "." or empty)
                if stmt_text.strip() not in (".", ""):
                    stmt = self.classifier.classify(stmt_text, statement_start_line)
                    current_paragraph.statements.append(stmt)
                current_statement_lines = []

        # Handle last paragraph
        if current_statement_lines and current_paragraph:
            stmt_text = " ".join(current_statement_lines)
            stmt = self.classifier.classify(stmt_text, statement_start_line)
            current_paragraph.statements.append(stmt)

        if current_paragraph:
            current_paragraph.line_end = len(lines)
            paragraphs.append(current_paragraph)

        return paragraphs
