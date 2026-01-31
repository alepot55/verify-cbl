"""
Anthropic LLM Provider.

Provides integration with Anthropic Claude models for COBOL to Java translation.
"""

from __future__ import annotations

from verify_cbl.agent.providers.base import BaseLLM


class AnthropicLLM(BaseLLM):
    """Anthropic Claude integration for production use.

    Supports Claude 3.5 Sonnet, Claude 3 Opus, etc.

    Requires:
        - Anthropic API key (set ANTHROPIC_API_KEY env var or pass directly)
        - anthropic package (`pip install anthropic`)
    """

    def __init__(
        self,
        model: str = "claude-3-5-sonnet-20241022",
        api_key: str | None = None,
        temperature: float = 0.0,
    ) -> None:
        """Initialize Anthropic LLM.

        Args:
            model: Model name (claude-3-5-sonnet-20241022, claude-3-opus-20240229)
            api_key: Anthropic API key. If None, uses ANTHROPIC_API_KEY env var.
            temperature: Sampling temperature (0.0 for deterministic)
        """
        super().__init__()
        self.model = model
        self.temperature = temperature

        try:
            import anthropic
            import os

            self._client = anthropic.Anthropic(
                api_key=api_key or os.environ.get("ANTHROPIC_API_KEY")
            )
        except ImportError as e:
            raise ImportError(
                "anthropic is required for Anthropic integration. "
                "Install with: pip install anthropic"
            ) from e

    def generate(self, prompt: str, context: dict | None = None) -> str:
        """Generate Java code using Anthropic Claude."""
        self.attempt_count += 1
        context = context or {}

        user_content = prompt

        # Add error feedback if this is a retry
        error_feedback = context.get("error_feedback")
        if error_feedback:
            self._last_error = error_feedback
            user_content = f"{prompt}\n\nPREVIOUS ATTEMPT FAILED: {error_feedback}\n\nFix the issue. Output ONLY the corrected Java statement."

        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=500,
                system=self.SYSTEM_PROMPT,
                messages=[{"role": "user", "content": user_content}],
            )

            raw_output = response.content[0].text if response.content else ""
            return self._extract_java_code(raw_output)

        except Exception as e:
            return f"// Error calling Anthropic: {e}"
