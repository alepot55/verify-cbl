"""Tests for the configuration module.

Tests configuration loading, validation, and serialization.
"""

import os
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest

from verify_cbl.config import (
    AgentConfig,
    ConfigError,
    EngineConfig,
    MigrationConfig,
    TranslatorConfig,
    get_config,
    reset_config,
    set_config,
)


class TestEngineConfig:
    """Tests for EngineConfig."""

    def test_default_values(self) -> None:
        """Test default configuration values."""
        config = EngineConfig()
        assert config.z3_timeout_ms == 2000
        assert config.fuzzing_iterations == 100_000
        assert config.enable_caching is True

    def test_custom_values(self) -> None:
        """Test custom configuration values."""
        config = EngineConfig(
            z3_timeout_ms=5000,
            fuzzing_iterations=200_000,
            enable_caching=False,
        )
        assert config.z3_timeout_ms == 5000
        assert config.fuzzing_iterations == 200_000
        assert config.enable_caching is False

    def test_negative_timeout_raises(self) -> None:
        """Test that negative timeout raises error."""
        with pytest.raises(ConfigError, match="z3_timeout_ms"):
            EngineConfig(z3_timeout_ms=-1)

    def test_negative_iterations_raises(self) -> None:
        """Test that negative iterations raises error."""
        with pytest.raises(ConfigError, match="fuzzing_iterations"):
            EngineConfig(fuzzing_iterations=-1)

    def test_zero_values_allowed(self) -> None:
        """Test that zero values are allowed."""
        config = EngineConfig(z3_timeout_ms=0, fuzzing_iterations=0)
        assert config.z3_timeout_ms == 0
        assert config.fuzzing_iterations == 0


class TestAgentConfig:
    """Tests for AgentConfig."""

    def test_default_values(self) -> None:
        """Test default configuration values."""
        config = AgentConfig()
        assert config.max_attempts == 5
        assert config.chained_drift_tolerance == Decimal("0.05")
        assert len(config.intermediate_var_patterns) > 0

    def test_custom_values(self) -> None:
        """Test custom configuration values."""
        config = AgentConfig(
            max_attempts=10,
            chained_drift_tolerance=Decimal("0.1"),
            intermediate_var_patterns=[r"WS-CUSTOM-\d+"],
        )
        assert config.max_attempts == 10
        assert config.chained_drift_tolerance == Decimal("0.1")
        assert config.intermediate_var_patterns == [r"WS-CUSTOM-\d+"]

    def test_zero_attempts_raises(self) -> None:
        """Test that zero attempts raises error."""
        with pytest.raises(ConfigError, match="max_attempts"):
            AgentConfig(max_attempts=0)

    def test_negative_drift_tolerance_raises(self) -> None:
        """Test that negative drift tolerance raises error."""
        with pytest.raises(ConfigError, match="chained_drift_tolerance"):
            AgentConfig(chained_drift_tolerance=Decimal("-0.01"))

    def test_default_patterns_include_common(self) -> None:
        """Test that default patterns include common intermediate variable names."""
        config = AgentConfig()
        patterns_str = " ".join(config.intermediate_var_patterns)
        assert "WS-STEP" in patterns_str
        assert "WS-TEMP" in patterns_str
        assert "WS-RESULT" in patterns_str


class TestTranslatorConfig:
    """Tests for TranslatorConfig."""

    def test_default_values(self) -> None:
        """Test default configuration values."""
        config = TranslatorConfig()
        assert config.max_math_attempts == 3
        assert config.generate_comments is True
        assert config.preserve_cobol_structure is True

    def test_custom_values(self) -> None:
        """Test custom configuration values."""
        config = TranslatorConfig(
            max_math_attempts=5,
            generate_comments=False,
            preserve_cobol_structure=False,
        )
        assert config.max_math_attempts == 5
        assert config.generate_comments is False
        assert config.preserve_cobol_structure is False


class TestMigrationConfig:
    """Tests for MigrationConfig."""

    def test_default_values(self) -> None:
        """Test default configuration values."""
        config = MigrationConfig()
        assert config.engine.z3_timeout_ms == 2000
        assert config.agent.max_attempts == 5
        assert config.translator.max_math_attempts == 3

    def test_custom_sub_configs(self) -> None:
        """Test with custom sub-configurations."""
        config = MigrationConfig(
            engine=EngineConfig(z3_timeout_ms=5000),
            agent=AgentConfig(max_attempts=10),
        )
        assert config.engine.z3_timeout_ms == 5000
        assert config.agent.max_attempts == 10

    def test_to_dict(self) -> None:
        """Test conversion to dictionary."""
        config = MigrationConfig()
        data = config.to_dict()

        assert "engine" in data
        assert "agent" in data
        assert "translator" in data
        assert data["engine"]["z3_timeout_ms"] == 2000
        assert data["agent"]["max_attempts"] == 5


class TestMigrationConfigYaml:
    """Tests for YAML loading and saving."""

    def test_from_yaml(self) -> None:
        """Test loading configuration from YAML."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write(
                """
engine:
  z3_timeout_ms: 3000
  fuzzing_iterations: 50000
agent:
  max_attempts: 7
  chained_drift_tolerance: 0.03
translator:
  max_math_attempts: 4
"""
            )
            f.flush()

            config = MigrationConfig.from_yaml(f.name)

            assert config.engine.z3_timeout_ms == 3000
            assert config.engine.fuzzing_iterations == 50000
            assert config.agent.max_attempts == 7
            assert config.agent.chained_drift_tolerance == Decimal("0.03")
            assert config.translator.max_math_attempts == 4

            os.unlink(f.name)

    def test_from_yaml_partial(self) -> None:
        """Test loading partial YAML configuration."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write(
                """
engine:
  z3_timeout_ms: 1000
"""
            )
            f.flush()

            config = MigrationConfig.from_yaml(f.name)

            # Custom value
            assert config.engine.z3_timeout_ms == 1000
            # Default values
            assert config.engine.fuzzing_iterations == 100_000
            assert config.agent.max_attempts == 5

            os.unlink(f.name)

    def test_from_yaml_empty_file(self) -> None:
        """Test loading empty YAML file."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write("")
            f.flush()

            config = MigrationConfig.from_yaml(f.name)
            # All defaults
            assert config.engine.z3_timeout_ms == 2000

            os.unlink(f.name)

    def test_from_yaml_missing_file(self) -> None:
        """Test error when YAML file doesn't exist."""
        with pytest.raises(ConfigError, match="not found"):
            MigrationConfig.from_yaml("/nonexistent/config.yaml")

    def test_from_yaml_invalid_yaml(self) -> None:
        """Test error on invalid YAML."""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write("invalid: yaml: content:")
            f.flush()

            with pytest.raises(ConfigError, match="Invalid YAML"):
                MigrationConfig.from_yaml(f.name)

            os.unlink(f.name)

    def test_save_yaml(self) -> None:
        """Test saving configuration to YAML."""
        config = MigrationConfig(
            engine=EngineConfig(z3_timeout_ms=4000),
        )

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            path = Path(f.name)

        config.save_yaml(path)

        # Load it back
        loaded = MigrationConfig.from_yaml(path)
        assert loaded.engine.z3_timeout_ms == 4000

        os.unlink(path)


class TestMigrationConfigEnv:
    """Tests for environment variable loading."""

    def test_from_env_empty(self) -> None:
        """Test loading from empty environment."""
        # Clear any existing env vars
        for key in list(os.environ.keys()):
            if key.startswith("VERIFY_CBL_"):
                del os.environ[key]

        config = MigrationConfig.from_env()
        assert config.engine.z3_timeout_ms == 2000  # Default

    def test_from_env_with_values(self) -> None:
        """Test loading from environment variables."""
        try:
            os.environ["VERIFY_CBL_Z3_TIMEOUT_MS"] = "5000"
            os.environ["VERIFY_CBL_MAX_ATTEMPTS"] = "8"
            os.environ["VERIFY_CBL_CHAINED_DRIFT_TOLERANCE"] = "0.02"

            config = MigrationConfig.from_env()

            assert config.engine.z3_timeout_ms == 5000
            assert config.agent.max_attempts == 8
            assert config.agent.chained_drift_tolerance == Decimal("0.02")
        finally:
            # Clean up
            for key in ["Z3_TIMEOUT_MS", "MAX_ATTEMPTS", "CHAINED_DRIFT_TOLERANCE"]:
                if f"VERIFY_CBL_{key}" in os.environ:
                    del os.environ[f"VERIFY_CBL_{key}"]

    def test_from_env_custom_prefix(self) -> None:
        """Test loading with custom prefix."""
        try:
            os.environ["MYAPP_Z3_TIMEOUT_MS"] = "3000"

            config = MigrationConfig.from_env(prefix="MYAPP_")
            assert config.engine.z3_timeout_ms == 3000
        finally:
            if "MYAPP_Z3_TIMEOUT_MS" in os.environ:
                del os.environ["MYAPP_Z3_TIMEOUT_MS"]


class TestGlobalConfig:
    """Tests for global configuration management."""

    def setup_method(self) -> None:
        """Reset config before each test."""
        reset_config()

    def teardown_method(self) -> None:
        """Reset config after each test."""
        reset_config()

    def test_get_config_returns_default(self) -> None:
        """Test that get_config returns default configuration."""
        config = get_config()
        assert isinstance(config, MigrationConfig)

    def test_get_config_singleton(self) -> None:
        """Test that get_config returns same instance."""
        config1 = get_config()
        config2 = get_config()
        assert config1 is config2

    def test_set_config(self) -> None:
        """Test setting custom configuration."""
        custom = MigrationConfig(
            engine=EngineConfig(z3_timeout_ms=9999),
        )
        set_config(custom)

        assert get_config().engine.z3_timeout_ms == 9999

    def test_reset_config(self) -> None:
        """Test resetting configuration."""
        custom = MigrationConfig(
            engine=EngineConfig(z3_timeout_ms=9999),
        )
        set_config(custom)
        reset_config()

        # Should get fresh default
        assert get_config().engine.z3_timeout_ms == 2000


class TestConfigIntegration:
    """Integration tests for configuration."""

    def test_roundtrip_yaml(self) -> None:
        """Test saving and loading configuration."""
        original = MigrationConfig(
            engine=EngineConfig(z3_timeout_ms=3333, fuzzing_iterations=77777),
            agent=AgentConfig(max_attempts=9),
            translator=TranslatorConfig(generate_comments=False),
        )

        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            path = Path(f.name)

        original.save_yaml(path)
        loaded = MigrationConfig.from_yaml(path)

        assert loaded.engine.z3_timeout_ms == 3333
        assert loaded.engine.fuzzing_iterations == 77777
        assert loaded.agent.max_attempts == 9
        assert loaded.translator.generate_comments is False

        os.unlink(path)

    def test_config_with_intermediate_patterns(self) -> None:
        """Test configuration with custom intermediate patterns."""
        yaml_content = """\
agent:
  intermediate_var_patterns:
    - 'WS-CUSTOM-\\d+'
    - 'WS-SPECIAL-.*'
"""
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".yaml", delete=False
        ) as f:
            f.write(yaml_content)
            f.flush()

            config = MigrationConfig.from_yaml(f.name)
            assert len(config.agent.intermediate_var_patterns) == 2
            assert r"WS-CUSTOM-\d+" in config.agent.intermediate_var_patterns

            os.unlink(f.name)
