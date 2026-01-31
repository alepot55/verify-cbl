"""Configuration management for verify-cbl.

Centralizes all configuration values in dataclasses that can be:
- Loaded from YAML files
- Set via environment variables
- Passed programmatically

This eliminates hardcoded magic numbers and enables easy customization.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:
    pass


class ConfigError(Exception):
    """Raised when configuration is invalid."""


@dataclass
class EngineConfig:
    """Configuration for verification engines.

    Attributes:
        z3_timeout_ms: Timeout for Z3 SMT solver in milliseconds.
        fuzzing_iterations: Number of Monte Carlo fuzzing iterations.
        enable_caching: Whether to cache verification results.
    """

    z3_timeout_ms: int = 2000
    fuzzing_iterations: int = 100_000
    enable_caching: bool = True

    def __post_init__(self) -> None:
        """Validate configuration values."""
        if self.z3_timeout_ms < 0:
            msg = "z3_timeout_ms must be non-negative"
            raise ConfigError(msg)
        if self.fuzzing_iterations < 0:
            msg = "fuzzing_iterations must be non-negative"
            raise ConfigError(msg)


@dataclass
class AgentConfig:
    """Configuration for the migration agent.

    Attributes:
        max_attempts: Maximum self-correction attempts before giving up.
        chained_drift_tolerance: Acceptable drift for chained calculations.
        intermediate_var_patterns: Regex patterns for intermediate variables.
    """

    max_attempts: int = 5
    chained_drift_tolerance: Decimal = field(default_factory=lambda: Decimal("0.05"))
    intermediate_var_patterns: list[str] = field(
        default_factory=lambda: [
            r"WS-STEP-\d+",
            r"WS-RESULT-\d+",
            r"WS-TEMP-\d+",
            r"WS-CALC-\d+",
            r"WS-ACCUM",
            r"WS-INTERESSE",
            r"WS-PREMIO",
            r"WS-LORDO",
            r"WS-TOTALE",
        ]
    )

    def __post_init__(self) -> None:
        """Validate configuration values."""
        if self.max_attempts < 1:
            msg = "max_attempts must be at least 1"
            raise ConfigError(msg)
        if self.chained_drift_tolerance < 0:
            msg = "chained_drift_tolerance must be non-negative"
            raise ConfigError(msg)


@dataclass
class TranslatorConfig:
    """Configuration for the file translator.

    Attributes:
        max_math_attempts: Max attempts for mathematical verification.
        generate_comments: Whether to generate explanatory comments.
        preserve_cobol_structure: Whether to preserve COBOL structure in output.
    """

    max_math_attempts: int = 3
    generate_comments: bool = True
    preserve_cobol_structure: bool = True


@dataclass
class MigrationConfig:
    """Top-level configuration for COBOL to Java migration.

    Combines all sub-configurations and provides factory methods
    for loading from files or environment.

    Example:
        >>> config = MigrationConfig()  # Use defaults
        >>> config = MigrationConfig.from_yaml("config.yaml")
        >>> config = MigrationConfig.from_env()

    Attributes:
        engine: Verification engine configuration.
        agent: Migration agent configuration.
        translator: File translator configuration.
    """

    engine: EngineConfig = field(default_factory=EngineConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    translator: TranslatorConfig = field(default_factory=TranslatorConfig)

    @classmethod
    def from_yaml(cls, path: Path | str) -> MigrationConfig:
        """Load configuration from a YAML file.

        Args:
            path: Path to YAML configuration file.

        Returns:
            MigrationConfig loaded from file.

        Raises:
            ConfigError: If file cannot be loaded or is invalid.
        """
        path = Path(path)
        if not path.exists():
            msg = f"Configuration file not found: {path}"
            raise ConfigError(msg)

        try:
            with open(path, encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
        except yaml.YAMLError as e:
            msg = f"Invalid YAML in {path}: {e}"
            raise ConfigError(msg) from e

        return cls._from_dict(data)

    @classmethod
    def from_env(cls, prefix: str = "VERIFY_CBL_") -> MigrationConfig:
        """Load configuration from environment variables.

        Environment variables are named with the prefix and uppercase names:
        - VERIFY_CBL_Z3_TIMEOUT_MS
        - VERIFY_CBL_FUZZING_ITERATIONS
        - VERIFY_CBL_MAX_ATTEMPTS
        - VERIFY_CBL_CHAINED_DRIFT_TOLERANCE

        Args:
            prefix: Environment variable prefix.

        Returns:
            MigrationConfig with values from environment (or defaults).
        """
        config = cls()

        # Engine config
        if z3_timeout := os.environ.get(f"{prefix}Z3_TIMEOUT_MS"):
            config.engine.z3_timeout_ms = int(z3_timeout)
        if fuzzing_iters := os.environ.get(f"{prefix}FUZZING_ITERATIONS"):
            config.engine.fuzzing_iterations = int(fuzzing_iters)

        # Agent config
        if max_attempts := os.environ.get(f"{prefix}MAX_ATTEMPTS"):
            config.agent.max_attempts = int(max_attempts)
        if drift_tol := os.environ.get(f"{prefix}CHAINED_DRIFT_TOLERANCE"):
            config.agent.chained_drift_tolerance = Decimal(drift_tol)

        # Translator config
        if max_math := os.environ.get(f"{prefix}MAX_MATH_ATTEMPTS"):
            config.translator.max_math_attempts = int(max_math)

        return config

    @classmethod
    def _from_dict(cls, data: dict) -> MigrationConfig:
        """Create configuration from dictionary.

        Args:
            data: Configuration dictionary.

        Returns:
            MigrationConfig instance.
        """
        engine_data = data.get("engine", {})
        agent_data = data.get("agent", {})
        translator_data = data.get("translator", {})

        # Handle Decimal conversion for drift tolerance
        if "chained_drift_tolerance" in agent_data:
            agent_data["chained_drift_tolerance"] = Decimal(
                str(agent_data["chained_drift_tolerance"])
            )

        return cls(
            engine=EngineConfig(**engine_data),
            agent=AgentConfig(**agent_data),
            translator=TranslatorConfig(**translator_data),
        )

    def to_dict(self) -> dict:
        """Convert configuration to dictionary.

        Returns:
            Dictionary representation of configuration.
        """
        return {
            "engine": {
                "z3_timeout_ms": self.engine.z3_timeout_ms,
                "fuzzing_iterations": self.engine.fuzzing_iterations,
                "enable_caching": self.engine.enable_caching,
            },
            "agent": {
                "max_attempts": self.agent.max_attempts,
                "chained_drift_tolerance": str(self.agent.chained_drift_tolerance),
                "intermediate_var_patterns": self.agent.intermediate_var_patterns,
            },
            "translator": {
                "max_math_attempts": self.translator.max_math_attempts,
                "generate_comments": self.translator.generate_comments,
                "preserve_cobol_structure": self.translator.preserve_cobol_structure,
            },
        }

    def save_yaml(self, path: Path | str) -> None:
        """Save configuration to a YAML file.

        Args:
            path: Path to save configuration to.
        """
        path = Path(path)
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(self.to_dict(), f, default_flow_style=False)


# Default configuration instance
_default_config: MigrationConfig | None = None


def get_config() -> MigrationConfig:
    """Get the default configuration.

    Returns the global default configuration, loading from
    environment variables on first access.

    Returns:
        Default MigrationConfig instance.
    """
    global _default_config
    if _default_config is None:
        _default_config = MigrationConfig.from_env()
    return _default_config


def set_config(config: MigrationConfig) -> None:
    """Set the default configuration.

    Args:
        config: Configuration to use as default.
    """
    global _default_config
    _default_config = config


def reset_config() -> None:
    """Reset to default configuration."""
    global _default_config
    _default_config = None
