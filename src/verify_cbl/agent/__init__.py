"""
Neuro-Symbolic Migration Agent Package.

This package implements a self-healing code translation agent that uses
formal verification as ground truth feedback to correct LLM-generated code.

The agent demonstrates how symbolic verification can "tame" LLM outputs
by providing mathematically rigorous feedback loops.
"""

from verify_cbl.agent.errors import ErrorCategory
from verify_cbl.agent.migration import MigrationAgent
from verify_cbl.agent.results import TranslationAttempt, TranslationResult
from verify_cbl.agent.state import AgentState
from verify_cbl.agent.providers import (
    BaseLLM,
    LLMProvider,
    MockLLM,
    RuleWriter,
    OllamaLLM,
    OpenAILLM,
    AnthropicLLM,
)

__all__ = [
    # Error categories
    "ErrorCategory",
    # Main agent
    "MigrationAgent",
    # Results
    "TranslationAttempt",
    "TranslationResult",
    # State
    "AgentState",
    # LLM Providers
    "BaseLLM",
    "LLMProvider",
    "MockLLM",
    "RuleWriter",
    "OllamaLLM",
    "OpenAILLM",
    "AnthropicLLM",
]
