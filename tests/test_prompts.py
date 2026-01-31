"""Tests for the prompts module.

Tests the YAML-based prompt loading and rendering system.
"""

import tempfile
from pathlib import Path

import pytest

from verify_cbl.agent.errors import ErrorCategory
from verify_cbl.prompts import PromptLoadError, PromptLoader, get_default_loader


class TestPromptLoader:
    """Tests for PromptLoader."""

    @pytest.fixture
    def loader(self) -> PromptLoader:
        """Create a PromptLoader with default templates."""
        return PromptLoader()

    def test_loads_default_templates(self, loader: PromptLoader) -> None:
        """Test that default templates are found."""
        system_prompt = loader.get_system_prompt()
        assert len(system_prompt) > 100
        assert "COBOL" in system_prompt
        assert "BigDecimal" in system_prompt

    def test_get_system_prompt_content(self, loader: PromptLoader) -> None:
        """Test system prompt contains expected content."""
        prompt = loader.get_system_prompt()
        assert "CRITICAL RULES" in prompt
        assert "setScale" in prompt
        assert "RoundingMode" in prompt
        assert "HALF_UP" in prompt
        assert "multiply" in prompt

    def test_get_rounded_warning_with_rounded(self, loader: PromptLoader) -> None:
        """Test rounded warning for ROUNDED statement."""
        warning = loader.get_rounded_warning(has_rounded=True, scale=2)
        assert "HALF_UP" in warning
        assert "ROUNDED" in warning

    def test_get_rounded_warning_without_rounded(self, loader: PromptLoader) -> None:
        """Test rounded warning for non-ROUNDED statement."""
        warning = loader.get_rounded_warning(has_rounded=False, scale=4)
        assert "DOWN" in warning
        assert "TRUNCAT" in warning.upper()

    def test_render_initial_translation(self, loader: PromptLoader) -> None:
        """Test initial translation prompt rendering."""
        prompt = loader.render_initial_translation(
            cobol="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            var_mapping="WS-AMOUNT → amount, WS-TAX → tax",
            scale=2,
            has_rounded=True,
        )
        assert "WS-TAX" in prompt
        assert "WS-AMOUNT" in prompt
        assert "HALF_UP" in prompt
        assert "setScale" in prompt

    def test_render_initial_translation_no_rounded(self, loader: PromptLoader) -> None:
        """Test initial translation with no ROUNDED keyword."""
        prompt = loader.render_initial_translation(
            cobol="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            var_mapping="WS-AMOUNT → amount",
            scale=2,
            has_rounded=False,
        )
        assert "DOWN" in prompt
        assert "TRUNCAT" in prompt.upper()

    def test_render_error_retry(self, loader: PromptLoader) -> None:
        """Test error retry prompt rendering."""
        prompt = loader.render_error_retry(
            cobol="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            var_mapping="WS-AMOUNT → amount",
            error_feedback="Missing setScale()",
            scale=2,
            has_rounded=False,
        )
        assert "FAILED" in prompt
        assert "Missing setScale()" in prompt
        assert "WS-TAX" in prompt

    def test_get_fix_instruction_variable_not_found(
        self, loader: PromptLoader
    ) -> None:
        """Test fix instruction for VARIABLE_NOT_FOUND."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.VARIABLE_NOT_FOUND,
            var_mapping="WS-AMOUNT → amount",
        )
        assert "TYPO" in instruction or "variable name" in instruction.lower()

    def test_get_fix_instruction_wrong_rounding(self, loader: PromptLoader) -> None:
        """Test fix instruction for WRONG_ROUNDING with ROUNDED."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.WRONG_ROUNDING,
            scale=2,
            rounding_mode="RoundingMode.HALF_UP",
            has_rounded=True,
        )
        assert "WRONG ROUNDING" in instruction
        assert "HALF_UP" in instruction

    def test_get_fix_instruction_wrong_rounding_no_rounded(
        self, loader: PromptLoader
    ) -> None:
        """Test fix instruction for WRONG_ROUNDING without ROUNDED."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.WRONG_ROUNDING,
            scale=4,
            rounding_mode="RoundingMode.DOWN",
            has_rounded=False,
        )
        assert "DOWN" in instruction
        assert "TRUNCAT" in instruction.upper()

    def test_get_fix_instruction_double_used(self, loader: PromptLoader) -> None:
        """Test fix instruction for DOUBLE_USED."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.DOUBLE_USED,
            scale=2,
            rounding_mode="RoundingMode.DOWN",
        )
        assert "double" in instruction or "float" in instruction

    def test_get_fix_instruction_missing_setscale(self, loader: PromptLoader) -> None:
        """Test fix instruction for MISSING_SETSCALE."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.MISSING_SETSCALE,
            scale=6,
            rounding_mode="RoundingMode.HALF_UP",
        )
        assert "setScale" in instruction
        assert "6" in instruction

    def test_get_fix_instruction_wrong_scale(self, loader: PromptLoader) -> None:
        """Test fix instruction for WRONG_SCALE."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.WRONG_SCALE,
            target_name="WS-TAX",
            target_pic="9(5)V99",
            scale=2,
            rounding_mode="RoundingMode.DOWN",
        )
        assert "WRONG SCALE" in instruction
        assert "WS-TAX" in instruction
        assert "9(5)V99" in instruction

    def test_get_fix_instruction_wrong_operator(self, loader: PromptLoader) -> None:
        """Test fix instruction for WRONG_OPERATOR."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.WRONG_OPERATOR,
            cobol="COMPUTE WS-X = WS-A + WS-B.",
        )
        assert "operator" in instruction.lower()
        assert ".add()" in instruction or "WS-A" in instruction

    def test_get_fix_instruction_chained_calculation(
        self, loader: PromptLoader
    ) -> None:
        """Test fix instruction for CHAINED_CALCULATION."""
        instruction = loader.get_fix_instruction(
            ErrorCategory.CHAINED_CALCULATION,
            scale=2,
            rounding_mode="RoundingMode.HALF_UP",
        )
        assert "INTERMEDIATE" in instruction or "chained" in instruction.lower()
        assert "0.05" in instruction

    def test_render_targeted_correction(self, loader: PromptLoader) -> None:
        """Test full targeted correction prompt."""
        prompt = loader.render_targeted_correction(
            cobol="COMPUTE WS-TAX = WS-AMOUNT * 0.22.",
            previous_code="BigDecimal tax = amount.multiply(rate);",
            error_message="Missing setScale()",
            error_category=ErrorCategory.MISSING_SETSCALE,
            var_mapping="WS-AMOUNT → amount",
            scale=2,
            has_rounded=False,
        )
        assert "FAILED" in prompt
        assert "WS-TAX" in prompt
        assert "previous_code" in prompt.lower() or "BigDecimal tax" in prompt
        assert "setScale" in prompt

    def test_cache_works(self, loader: PromptLoader) -> None:
        """Test that template caching works."""
        # First load
        prompt1 = loader.get_system_prompt()
        # Second load should use cache
        prompt2 = loader.get_system_prompt()
        assert prompt1 == prompt2

    def test_clear_cache(self, loader: PromptLoader) -> None:
        """Test cache clearing."""
        loader.get_system_prompt()
        assert len(loader._cache) > 0
        loader.clear_cache()
        assert len(loader._cache) == 0


class TestPromptLoaderErrors:
    """Tests for error handling in PromptLoader."""

    def test_missing_template_dir_raises(self) -> None:
        """Test that missing template directory raises error."""
        with pytest.raises(PromptLoadError, match="not found"):
            PromptLoader(template_dir="/nonexistent/path")

    def test_custom_template_dir(self) -> None:
        """Test custom template directory works."""
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create minimal system.yaml
            system_yaml = Path(tmpdir) / "system.yaml"
            system_yaml.write_text("system_prompt: Custom prompt\n")

            loader = PromptLoader(template_dir=tmpdir)
            assert loader.get_system_prompt() == "Custom prompt"


class TestDefaultLoader:
    """Tests for get_default_loader singleton."""

    def test_returns_loader(self) -> None:
        """Test that get_default_loader returns a PromptLoader."""
        loader = get_default_loader()
        assert isinstance(loader, PromptLoader)

    def test_singleton(self) -> None:
        """Test that get_default_loader returns same instance."""
        loader1 = get_default_loader()
        loader2 = get_default_loader()
        assert loader1 is loader2


class TestPromptIntegration:
    """Integration tests for prompt templates."""

    @pytest.fixture
    def loader(self) -> PromptLoader:
        return PromptLoader()

    @pytest.mark.parametrize(
        "category",
        [
            ErrorCategory.VARIABLE_NOT_FOUND,
            ErrorCategory.WRONG_ROUNDING,
            ErrorCategory.DOUBLE_USED,
            ErrorCategory.MISSING_SETSCALE,
            ErrorCategory.WRONG_SCALE,
            ErrorCategory.WRONG_OPERATOR,
            ErrorCategory.MISSING_OPERAND,
            ErrorCategory.WRONG_VARIABLE,
            ErrorCategory.SYNTAX_ERROR,
            ErrorCategory.PENNY_DRIFT,
            ErrorCategory.CHAINED_CALCULATION,
        ],
    )
    def test_all_error_categories_have_instructions(
        self, loader: PromptLoader, category: ErrorCategory
    ) -> None:
        """Test that all error categories have fix instructions."""
        instruction = loader.get_fix_instruction(
            category,
            cobol="COMPUTE WS-X = WS-A + WS-B.",
            var_mapping="WS-A → a",
            scale=2,
            rounding_mode="RoundingMode.DOWN",
            target_name="WS-X",
            target_pic="9(5)V99",
        )
        # Each category should have some instruction text
        assert len(instruction) > 10

    def test_full_translation_workflow(self, loader: PromptLoader) -> None:
        """Test a full translation workflow with prompts."""
        # 1. Initial attempt
        initial_prompt = loader.render_initial_translation(
            cobol="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            var_mapping="WS-AMOUNT → amount, WS-TAX → tax",
            scale=2,
            has_rounded=True,
        )
        assert "WS-TAX" in initial_prompt
        assert "HALF_UP" in initial_prompt

        # 2. Error retry
        retry_prompt = loader.render_error_retry(
            cobol="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            var_mapping="WS-AMOUNT → amount",
            error_feedback="Missing setScale()",
            scale=2,
            has_rounded=True,
        )
        assert "FAILED" in retry_prompt

        # 3. Targeted correction
        correction_prompt = loader.render_targeted_correction(
            cobol="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
            previous_code="BigDecimal tax = amount.multiply(rate);",
            error_message="Missing setScale()",
            error_category=ErrorCategory.MISSING_SETSCALE,
            var_mapping="WS-AMOUNT → amount",
            scale=2,
            has_rounded=True,
        )
        assert "setScale" in correction_prompt
