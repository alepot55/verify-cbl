"""
COBOL Statement Types and Data Classes.

Provides enums and dataclasses for classifying and representing COBOL statements
during translation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto


class StatementType(Enum):
    """Classification of COBOL statement types."""

    # Mathematical - requires Z3 verification
    COMPUTE = auto()
    ADD = auto()
    SUBTRACT = auto()
    MULTIPLY = auto()
    DIVIDE = auto()

    # Control flow - LLM translation
    IF = auto()
    ELSE = auto()
    END_IF = auto()
    EVALUATE = auto()
    WHEN = auto()
    END_EVALUATE = auto()
    PERFORM = auto()
    GO_TO = auto()
    EXIT = auto()
    CONTINUE = auto()

    # I/O operations - LLM translation
    READ = auto()
    WRITE = auto()
    DISPLAY = auto()
    ACCEPT = auto()
    OPEN = auto()
    CLOSE = auto()
    CALL = auto()
    RETURN = auto()

    # Data manipulation - LLM translation
    MOVE = auto()
    INITIALIZE = auto()
    STRING = auto()
    UNSTRING = auto()
    INSPECT = auto()
    SET = auto()
    SEARCH = auto()
    SORT = auto()

    # Procedure markers
    SECTION = auto()
    PARAGRAPH = auto()
    STOP_RUN = auto()

    # Unknown/other
    UNKNOWN = auto()


# Statement types that require Z3 verification
MATH_STATEMENT_TYPES = frozenset({
    StatementType.COMPUTE,
    StatementType.ADD,
    StatementType.SUBTRACT,
    StatementType.MULTIPLY,
    StatementType.DIVIDE,
})


@dataclass
class CobolStatement:
    """A parsed COBOL statement with classification."""

    type: StatementType
    text: str
    line_number: int
    variables_used: list[str] = field(default_factory=list)
    target_variable: str | None = None
    is_mathematical: bool = False

    @property
    def is_verified_math(self) -> bool:
        """Returns True if this statement needs Z3 verification."""
        return self.type in MATH_STATEMENT_TYPES


@dataclass
class CobolParagraph:
    """A logical paragraph/section of COBOL code."""

    name: str
    statements: list[CobolStatement] = field(default_factory=list)
    line_start: int = 0
    line_end: int = 0

    @property
    def has_math(self) -> bool:
        """Returns True if this paragraph contains mathematical statements."""
        return any(s.is_verified_math for s in self.statements)
