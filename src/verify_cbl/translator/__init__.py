"""
Full-file COBOL to Java translator with hybrid verification.

This module translates entire COBOL files to Java, using:
- Z3 formal verification for mathematical statements (COMPUTE, ADD, etc.)
- LLM translation for control flow and I/O (IF, PERFORM, DISPLAY, etc.)

The result is a complete Java class that compiles and has formally verified
financial calculations.

Usage:
    >>> from verify_cbl.translator import FileTranslator
    >>> from verify_cbl.agent import OllamaLLM
    >>> translator = FileTranslator(llm=OllamaLLM())
    >>> result = translator.translate_file("legacy.cbl", "Modern.java")
    >>> print(f"Translated {result.statements_total} statements")
"""

from verify_cbl.translator.types import (
    VerificationLevel,
    TranslatedBlock,
    TranslationResult,
    LLMProvider,
    ProgressPhase,
    ProgressEvent,
    ProgressCallback,
)
from verify_cbl.translator.context import (
    NameMapper,
    TranslationContext,
)
from verify_cbl.translator.code_generator import JavaCodeGenerator
from verify_cbl.translator.file_translator import FileTranslator

# Re-export from parsers for backward compatibility
from verify_cbl.parsers import (
    StatementType,
    CobolStatement,
    CobolParagraph,
    StatementClassifier,
    ProcedureDivisionParser,
)


__all__ = [
    # Types
    "VerificationLevel",
    "TranslatedBlock",
    "TranslationResult",
    "LLMProvider",
    # Progress tracking
    "ProgressPhase",
    "ProgressEvent",
    "ProgressCallback",
    # Context
    "NameMapper",
    "TranslationContext",
    # Generator
    "JavaCodeGenerator",
    # Main translator
    "FileTranslator",
    # Re-exports from parsers (backward compatibility)
    "StatementType",
    "CobolStatement",
    "CobolParagraph",
    "StatementClassifier",
    "ProcedureDivisionParser",
]
