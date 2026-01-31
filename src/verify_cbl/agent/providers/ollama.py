"""
Ollama LLM Provider.

Provides integration with local Ollama models for COBOL to Java translation.
"""

from __future__ import annotations

from verify_cbl.agent.providers.base import BaseLLM


class OllamaLLM(BaseLLM):
    """Real LLM integration using Ollama with local models.

    Supports DeepSeek-Coder, Qwen2.5-Coder, CodeLlama, and other models
    available through Ollama.

    Requires:
        - Ollama running locally (default: http://localhost:11434)
        - A coding model installed (e.g., `ollama pull deepseek-coder-v2`)

    Note: Uses direct HTTP API calls - no additional dependencies required!
    """

    def __init__(
        self,
        model: str = "ollama/deepseek-coder-v2",
        api_base: str = "http://localhost:11434",
        temperature: float = 0.0,
    ) -> None:
        """Initialize Ollama LLM.

        Args:
            model: Model name (e.g., "ollama/deepseek-coder-v2" or "deepseek-coder-v2")
            api_base: Ollama API base URL
            temperature: Sampling temperature (0.0 for deterministic)
        """
        super().__init__()
        # Extract model name (remove "ollama/" prefix if present)
        self.model = model.replace("ollama/", "")
        self.api_base = api_base.rstrip("/")
        self.temperature = temperature

        # Test connection
        try:
            import urllib.request
            import json

            req = urllib.request.Request(f"{self.api_base}/api/tags")
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode())
                models = [m["name"] for m in data.get("models", [])]
                if not any(self.model in m for m in models):
                    available = ", ".join(models[:5])
                    raise ValueError(
                        f"Model '{self.model}' not found in Ollama. "
                        f"Available: {available}. "
                        f"Install with: ollama pull {self.model}"
                    )
        except urllib.error.URLError as e:
            raise ConnectionError(
                f"Cannot connect to Ollama at {self.api_base}. "
                f"Make sure Ollama is running: ollama serve"
            ) from e

    def generate(self, prompt: str, context: dict | None = None) -> str:
        """Generate Java code using Ollama's native API."""
        import urllib.request
        import json

        self.attempt_count += 1
        context = context or {}

        # Build the full prompt with system message
        full_prompt = f"{self.SYSTEM_PROMPT}\n\n{prompt}"

        # Add error feedback if this is a retry
        error_feedback = context.get("error_feedback")
        if error_feedback:
            self._last_error = error_feedback
            full_prompt += f"\n\nPREVIOUS ERROR: {error_feedback}\nPlease fix the issue and output ONLY the corrected Java statement."

        # Prepare request to Ollama API
        payload = {
            "model": self.model,
            "prompt": full_prompt,
            "stream": False,
            "options": {
                "temperature": self.temperature,
            },
        }

        try:
            req = urllib.request.Request(
                f"{self.api_base}/api/generate",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )

            with urllib.request.urlopen(req, timeout=60) as resp:
                data = json.loads(resp.read().decode())
                raw_output = data.get("response", "")

            # Extract Java code from response
            return self._extract_java_code(raw_output)

        except Exception as e:
            # Fallback to a simple response on error
            return f"// Error calling Ollama: {e}"
