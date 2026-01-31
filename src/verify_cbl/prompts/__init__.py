"""Prompt management for COBOL to Java translation.

This module provides YAML-based prompt templates for:
- System prompts for LLM providers
- Initial translation prompts
- Error correction prompts (targeted by error category)

The prompts are externalized to YAML files for easy customization
without modifying Python code.

Example:
    >>> from verify_cbl.prompts import PromptLoader
    >>> loader = PromptLoader()
    >>> system_prompt = loader.get_system_prompt()
    >>> prompt = loader.render_initial_translation(
    ...     cobol="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
    ...     var_mapping="WS-AMOUNT → amount, WS-TAX → tax",
    ...     scale=2,
    ...     has_rounded=False,
    ... )
"""

from verify_cbl.prompts.loader import (
    PromptLoadError,
    PromptLoader,
    get_default_loader,
)

__all__ = [
    "PromptLoadError",
    "PromptLoader",
    "get_default_loader",
]
