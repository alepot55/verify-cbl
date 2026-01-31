"""
OpenAI LLM Provider.

Provides integration with OpenAI GPT models for COBOL to Java translation.
"""

from __future__ import annotations

from verify_cbl.agent.providers.base import BaseLLM


class OpenAILLM(BaseLLM):
    """OpenAI GPT integration for production use.

    Supports GPT-4, GPT-4-turbo, GPT-3.5-turbo.

    Requires:
        - OpenAI API key (set OPENAI_API_KEY env var or pass directly)
        - openai package (`pip install openai`)
    """

    def __init__(
        self,
        model: str = "gpt-4-turbo-preview",
        api_key: str | None = None,
        temperature: float = 0.0,
    ) -> None:
        """Initialize OpenAI LLM.

        Args:
            model: Model name (gpt-4, gpt-4-turbo-preview, gpt-3.5-turbo)
            api_key: OpenAI API key. If None, uses OPENAI_API_KEY env var.
            temperature: Sampling temperature (0.0 for deterministic)
        """
        super().__init__()
        self.model = model
        self.temperature = temperature

        try:
            import openai
            import os

            self._client = openai.OpenAI(
                api_key=api_key or os.environ.get("OPENAI_API_KEY")
            )
        except ImportError as e:
            raise ImportError(
                "openai is required for OpenAI integration. "
                "Install with: pip install openai"
            ) from e

    def generate(self, prompt: str, context: dict | None = None) -> str:
        """Generate Java code using OpenAI."""
        self.attempt_count += 1
        context = context or {}

        messages = [
            {"role": "system", "content": self.SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]

        # Add error feedback if this is a retry
        error_feedback = context.get("error_feedback")
        if error_feedback:
            self._last_error = error_feedback
            messages.append(
                {
                    "role": "assistant",
                    "content": "I apologize for the error. Let me fix that.",
                }
            )
            messages.append(
                {
                    "role": "user",
                    "content": f"VERIFICATION FAILED: {error_feedback}\n\nFix the issue. Output ONLY the corrected Java statement, nothing else.",
                }
            )

        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=self.temperature,
                max_tokens=500,
            )

            raw_output = response.choices[0].message.content or ""
            return self._extract_java_code(raw_output)

        except Exception as e:
            return f"// Error calling OpenAI: {e}"
