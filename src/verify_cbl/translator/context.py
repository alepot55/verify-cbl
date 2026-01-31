"""
Translation context and name mapping.

Provides consistent naming and context across the translation process.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from verify_cbl.utils.naming import cobol_to_java_name

if TYPE_CHECKING:
    from verify_cbl.scanners import ScanResult, CobolVariable
    from verify_cbl.parsers import CobolParagraph


class NameMapper:
    """Deterministic COBOL to Java name mapping.

    Creates a fixed mapping from COBOL variable names to Java field names.
    This ensures consistent naming across all LLM calls.

    Example:
        >>> mapper = NameMapper()
        >>> mapper.add_variable("WS-GROSS-PAY")
        >>> print(mapper.to_java("WS-GROSS-PAY"))
        'grossPay'
        >>> print(mapper.to_java_field("WS-GROSS-PAY"))
        'this.grossPay'
    """

    def __init__(self) -> None:
        self._cobol_to_java: dict[str, str] = {}
        self._java_to_cobol: dict[str, str] = {}

    def add_variable(self, cobol_name: str) -> str:
        """Add a COBOL variable and return its Java name."""
        cobol_upper = cobol_name.upper()
        if cobol_upper in self._cobol_to_java:
            return self._cobol_to_java[cobol_upper]

        java_name = cobol_to_java_name(cobol_upper)
        self._cobol_to_java[cobol_upper] = java_name
        self._java_to_cobol[java_name] = cobol_upper
        return java_name

    def add_variables(self, variables: list[CobolVariable]) -> None:
        """Add multiple COBOL variables."""
        for var in variables:
            self.add_variable(var.name)

    def to_java(self, cobol_name: str) -> str:
        """Get Java variable name for a COBOL name."""
        return self._cobol_to_java.get(cobol_name.upper(), cobol_to_java_name(cobol_name))

    def to_java_field(self, cobol_name: str) -> str:
        """Get Java field reference (this.varName) for a COBOL name."""
        return f"this.{self.to_java(cobol_name)}"

    def to_cobol(self, java_name: str) -> str | None:
        """Get COBOL variable name for a Java name."""
        return self._java_to_cobol.get(java_name)

    def get_mapping_context(self) -> str:
        """Generate the variable mapping context for LLM prompts.

        Returns a formatted string listing all COBOL->Java mappings.
        """
        if not self._cobol_to_java:
            return "No variables defined."

        lines = []
        for cobol, java in sorted(self._cobol_to_java.items()):
            lines.append(f"- {cobol} -> this.{java}")
        return "\n".join(lines)

    def get_all_java_names(self) -> list[str]:
        """Get all Java variable names."""
        return list(self._cobol_to_java.values())


@dataclass
class TranslationContext:
    """Context for translation, passed to all components.

    This ensures consistent naming and structure across the entire translation.
    """

    class_name: str
    source_file: str
    name_mapper: NameMapper
    scan_result: ScanResult
    paragraphs: list[CobolParagraph] = field(default_factory=list)

    @property
    def variable_mapping_prompt(self) -> str:
        """Generate the variable mapping context for LLM prompts."""
        return f"""**VARIABLE MAPPING CONTEXT (MUST USE EXACTLY):**
You MUST use these exact Java variable names. Do NOT declare local variables for these.
Use the class fields directly with 'this.' prefix:

{self.name_mapper.get_mapping_context()}

IMPORTANT:
- Do NOT use 'BigDecimal varName = ...' for these variables
- Use 'this.varName = ...' for assignments
- Use 'this.varName' when reading values"""

    @property
    def variable_list_str(self) -> str:
        """Get comma-separated list of Java variable names."""
        return ", ".join(f"this.{name}" for name in self.name_mapper.get_all_java_names())
