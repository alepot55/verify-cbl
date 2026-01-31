"""
Agent State Management.

Defines the possible states of the migration agent.
"""

from enum import Enum


class AgentState(str, Enum):
    """State of the migration agent."""

    GENERATING = "generating"
    VERIFYING = "verifying"
    ANALYZING_ERROR = "analyzing_error"
    SUCCESS = "success"
    FAILED = "failed"
