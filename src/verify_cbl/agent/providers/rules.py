"""Java written by a fixed rule, with no model."""

from __future__ import annotations

from verify_cbl.agent.providers.mock import MockLLM
from verify_cbl.exact import UNREAD
from verify_cbl.exact.write import write_java


class RuleWriter(MockLLM):
    """Takes the place of a model: the line for a calculation comes from its formula.

    The agent checks the line as it checks the line of a model. What has no such line, such as a
    `DISPLAY`, is left to `MockLLM`.
    """

    def generate(self, prompt: str, context: dict | None = None) -> str:
        context = context or {}
        if cobol := context.get("cobol_statement"):
            try:
                written = write_java(cobol, context.get("cobol_vars", ""))
            except UNREAD:
                written = None
            if written is not None:
                return written.java
        return super().generate(prompt, context)
