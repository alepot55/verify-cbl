"""Prompt loader for YAML-based prompt templates.

This module provides a flexible prompt loading system that:
- Loads prompts from YAML files
- Supports template variable substitution
- Caches loaded templates for performance
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    from verify_cbl.agent.errors import ErrorCategory


class PromptLoadError(Exception):
    """Raised when a prompt cannot be loaded."""


class PromptLoader:
    """Loads and renders prompt templates from YAML files.

    The loader looks for templates in the following order:
    1. Custom directory (if provided)
    2. Default templates directory (src/verify_cbl/prompts/templates)

    Example:
        >>> loader = PromptLoader()
        >>> system_prompt = loader.get_system_prompt()
        >>> generation_prompt = loader.render_initial_translation(
        ...     cobol="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
        ...     scale=2,
        ...     has_rounded=False
        ... )
    """

    DEFAULT_TEMPLATE_DIR = Path(__file__).parent / "templates"

    def __init__(self, template_dir: Path | str | None = None) -> None:
        """Initialize the prompt loader.

        Args:
            template_dir: Optional custom template directory.
                         Falls back to default templates if not provided.
        """
        if template_dir:
            self._template_dir = Path(template_dir)
        else:
            self._template_dir = self.DEFAULT_TEMPLATE_DIR

        if not self._template_dir.exists():
            msg = f"Template directory not found: {self._template_dir}"
            raise PromptLoadError(msg)

        # Cache for loaded YAML files
        self._cache: dict[str, dict] = {}

    def _load_yaml(self, name: str) -> dict:
        """Load a YAML file from the templates directory.

        Args:
            name: Template name (without .yaml extension).

        Returns:
            Parsed YAML content as dictionary.

        Raises:
            PromptLoadError: If the file cannot be loaded.
        """
        if name in self._cache:
            return self._cache[name]

        path = self._template_dir / f"{name}.yaml"
        if not path.exists():
            msg = f"Template file not found: {path}"
            raise PromptLoadError(msg)

        try:
            with open(path, encoding="utf-8") as f:
                content = yaml.safe_load(f)
                self._cache[name] = content
                return content
        except yaml.YAMLError as e:
            msg = f"Failed to parse YAML file {path}: {e}"
            raise PromptLoadError(msg) from e

    def get_system_prompt(self) -> str:
        """Get the system prompt for LLM providers.

        Returns:
            The system prompt string.
        """
        data = self._load_yaml("system")
        return data.get("system_prompt", "")

    def get_rounded_warning(self, has_rounded: bool, scale: int) -> str:
        """Get the ROUNDED/non-ROUNDED warning message.

        Args:
            has_rounded: Whether COBOL statement has ROUNDED keyword.
            scale: Decimal scale for setScale().

        Returns:
            Warning message about rounding mode.
        """
        data = self._load_yaml("generation")
        if has_rounded:
            template = data.get("rounded_warning_with_rounded", "")
        else:
            template = data.get("rounded_warning_without_rounded", "")
        return template.format(scale=scale)

    def render_initial_translation(
        self,
        cobol: str,
        var_mapping: str,
        scale: int,
        has_rounded: bool,
    ) -> str:
        """Render the initial translation prompt.

        Args:
            cobol: COBOL statement to translate.
            var_mapping: Variable name mapping string.
            scale: Decimal scale for setScale().
            has_rounded: Whether COBOL has ROUNDED keyword.

        Returns:
            Rendered prompt string.
        """
        data = self._load_yaml("generation")
        template = data.get("initial_translation", "")

        rounding_mode = "RoundingMode.HALF_UP" if has_rounded else "RoundingMode.DOWN"
        rounded_warning = self.get_rounded_warning(has_rounded, scale)

        return template.format(
            cobol=cobol,
            var_mapping=var_mapping,
            rounded_warning=rounded_warning,
            scale=scale,
            rounding_mode=rounding_mode,
            has_rounded=has_rounded,
            rounded_note="ROUNDED detected" if has_rounded else "NO ROUNDED = truncation",
            rounds_or_truncates="rounds" if has_rounded else "TRUNCATES",
            rounded_label="ROUNDED" if has_rounded else "NON-ROUNDED (TRUNCATION)",
            with_without="WITH" if has_rounded else "WITHOUT",
            rounded_keyword="ROUNDED " if has_rounded else "",
        )

    def render_error_retry(
        self,
        cobol: str,
        var_mapping: str,
        error_feedback: str,
        scale: int,
        has_rounded: bool,
    ) -> str:
        """Render the error retry prompt.

        Args:
            cobol: COBOL statement to translate.
            var_mapping: Variable name mapping string.
            error_feedback: Error message from previous attempt.
            scale: Decimal scale for setScale().
            has_rounded: Whether COBOL has ROUNDED keyword.

        Returns:
            Rendered prompt string.
        """
        data = self._load_yaml("generation")
        template = data.get("error_retry", "")

        rounding_mode = "RoundingMode.HALF_UP" if has_rounded else "RoundingMode.DOWN"
        rounded_warning = self.get_rounded_warning(has_rounded, scale)

        return template.format(
            cobol=cobol,
            var_mapping=var_mapping,
            rounded_warning=rounded_warning,
            error_feedback=error_feedback,
            scale=scale,
            rounding_mode=rounding_mode,
        )

    def get_fix_instruction(
        self,
        error_category: "ErrorCategory",
        *,
        cobol: str = "",
        var_mapping: str = "",
        scale: int = 2,
        rounding_mode: str = "RoundingMode.DOWN",
        has_rounded: bool = False,
        target_name: str = "",
        target_pic: str = "",
    ) -> str:
        """Get fix instruction for a specific error category.

        Args:
            error_category: The error category to get instructions for.
            cobol: COBOL statement.
            var_mapping: Variable mapping string.
            scale: Decimal scale.
            rounding_mode: Rounding mode string.
            has_rounded: Whether COBOL has ROUNDED.
            target_name: Target variable name.
            target_pic: Target variable PIC clause.

        Returns:
            Fix instruction string.
        """
        data = self._load_yaml("correction")
        fix_instructions = data.get("fix_instructions", {})
        template = fix_instructions.get(error_category.name, "")

        # Build rounding-specific text
        if has_rounded:
            has_rounded_text = "HAS ROUNDED"
            rounding_instruction = "→ Use RoundingMode.HALF_UP (standard rounding)"
            rounding_example = f"Example: amount.divide(count, 20, RoundingMode.HALF_UP).setScale({scale}, RoundingMode.HALF_UP);"
        else:
            has_rounded_text = "does NOT have ROUNDED"
            rounding_instruction = "→ Use RoundingMode.DOWN (TRUNCATION - cuts off decimals, no rounding!)"
            rounding_example = f"Example: amount.divide(count, 20, RoundingMode.HALF_UP).setScale({scale}, RoundingMode.DOWN);"

        return template.format(
            cobol=cobol,
            var_mapping=var_mapping,
            scale=scale,
            rounding_mode=rounding_mode,
            has_rounded_text=has_rounded_text,
            rounding_instruction=rounding_instruction,
            rounding_example=rounding_example,
            target_name=target_name,
            target_pic=target_pic,
        )

    def render_targeted_correction(
        self,
        cobol: str,
        previous_code: str,
        error_message: str,
        error_category: "ErrorCategory",
        var_mapping: str,
        scale: int,
        has_rounded: bool,
        target_name: str = "",
        target_pic: str = "",
    ) -> str:
        """Render a targeted correction prompt for error recovery.

        Args:
            cobol: COBOL statement.
            previous_code: Previous failed Java code.
            error_message: Error message.
            error_category: Error category for targeted fix.
            var_mapping: Variable mapping string.
            scale: Decimal scale.
            has_rounded: Whether COBOL has ROUNDED.
            target_name: Target variable name.
            target_pic: Target variable PIC clause.

        Returns:
            Rendered targeted correction prompt.
        """
        data = self._load_yaml("correction")
        template = data.get("targeted_correction", "")

        rounding_mode = "RoundingMode.HALF_UP" if has_rounded else "RoundingMode.DOWN"

        fix_instruction = self.get_fix_instruction(
            error_category,
            cobol=cobol,
            var_mapping=var_mapping,
            scale=scale,
            rounding_mode=rounding_mode,
            has_rounded=has_rounded,
            target_name=target_name,
            target_pic=target_pic,
        )

        return template.format(
            cobol=cobol,
            previous_code=previous_code,
            error_message=error_message,
            fix_instruction=fix_instruction,
            var_mapping=var_mapping,
            scale=scale,
            rounding_mode=rounding_mode,
        )

    def clear_cache(self) -> None:
        """Clear the template cache."""
        self._cache.clear()


@lru_cache(maxsize=1)
def get_default_loader() -> PromptLoader:
    """Get the default prompt loader (singleton).

    Returns:
        Default PromptLoader instance.
    """
    return PromptLoader()
