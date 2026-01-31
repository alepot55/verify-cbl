"""Translation pipeline phase implementations.

Each phase handles a specific step in the translation process.
Phases are executed in order by the TranslationPipeline.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal
from typing import TYPE_CHECKING, Protocol

from verify_cbl.agent.pipeline.context import PhaseResult, TranslationContext, VerificationContext

if TYPE_CHECKING:
    from verify_cbl.agent.diagnostics import ErrorDiagnoser
    from verify_cbl.agent.providers import LLMProvider
    from verify_cbl.engine import HybridEngine
    from verify_cbl.parsers import BigDecimalSimplifier


class TranslationPhase(Protocol):
    """Protocol for pipeline phases."""

    @property
    def name(self) -> str:
        """Phase name for logging."""
        ...

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Execute the phase.

        Args:
            ctx: The translation context.

        Returns:
            PhaseResult indicating success/failure.
        """
        ...


class BasePhase(ABC):
    """Base class for pipeline phases."""

    @property
    @abstractmethod
    def name(self) -> str:
        """Phase name for logging."""
        ...

    @abstractmethod
    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Execute the phase."""
        ...


class PreValidationPhase(BasePhase):
    """Validates input before translation.

    Checks:
    - COBOL statement contains COMPUTE keyword
    - Statement is not empty
    """

    @property
    def name(self) -> str:
        return "pre_validation"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Validate the input COBOL statement."""
        if not ctx.cobol_statement:
            return PhaseResult.fail("COBOL statement is empty")

        if "COMPUTE" not in ctx.cobol_statement.upper():
            return PhaseResult.fail("COBOL statement must contain COMPUTE")

        # Set has_rounded flag
        ctx.has_rounded = "ROUNDED" in ctx.cobol_statement.upper()

        return PhaseResult.ok()


class CobolParsingPhase(BasePhase):
    """Parses COBOL statement into IR.

    Creates symbol table, parses expression, and builds
    shared inputs for verification.
    """

    def __init__(
        self,
        symbol_table_factory: type | None = None,
        parser_factory: type | None = None,
    ) -> None:
        """Initialize the phase.

        Args:
            symbol_table_factory: Factory for creating symbol tables.
            parser_factory: Factory for creating COBOL parsers.
        """
        # Lazy imports to avoid circular dependencies
        from verify_cbl.parsers import CobolComputeParser, SymbolTable

        self._symbol_table_factory = symbol_table_factory or SymbolTable
        self._parser_factory = parser_factory or CobolComputeParser

    @property
    def name(self) -> str:
        return "cobol_parsing"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Parse the COBOL statement."""
        from verify_cbl.utils.pic_utils import get_target_scale

        # Create symbol table
        ctx.cobol_symbols = self._symbol_table_factory()

        # Parse variable definitions
        self._parse_cobol_vars(ctx.cobol_vars, ctx.cobol_symbols)

        # Parse COBOL statement
        try:
            parser = self._parser_factory(ctx.cobol_symbols, auto_declare=True)
            result = parser.parse(ctx.cobol_statement)
            ctx.cobol_expr = result.expression
            ctx.cobol_target = result.target
        except Exception as e:
            return PhaseResult.fail(f"Failed to parse COBOL: {e}")

        # Build shared inputs for verification
        ctx.shared_inputs = self._build_shared_inputs(ctx.cobol_symbols)

        # Get expected variable names
        ctx.expected_vars = [v.name for v in ctx.cobol_symbols.all_variables()]

        # Get target scale
        ctx.target_scale = get_target_scale(ctx.cobol_statement, ctx.cobol_vars)

        return PhaseResult.ok()

    def _parse_cobol_vars(self, vars_str: str, symbol_table) -> None:
        """Parse COBOL variable definitions into symbol table."""
        from verify_cbl.utils.pic_utils import extract_scale_from_pic

        if not vars_str:
            return

        parts = vars_str.replace(",", " ").split()
        for part in parts:
            part = part.strip()
            if not part or ":" not in part:
                continue

            name, pic = part.split(":", 1)
            try:
                scale = extract_scale_from_pic(pic)
                symbol_table.declare_with_pic(name.strip(), pic.strip())
            except Exception:
                # Silently skip invalid definitions
                pass

    def _build_shared_inputs(self, symbol_table) -> list:
        """Build shared input variables for Z3 verification.

        The symbol_table.all_variables() method already returns properly
        constructed Variable objects with constraints from PIC clauses.
        """
        return symbol_table.all_variables()


class PromptBuildingPhase(BasePhase):
    """Builds the prompt for LLM generation.

    Uses targeted prompts on retries based on error diagnosis.
    """

    def __init__(self, prompt_builder: "PromptBuilder | None" = None) -> None:
        """Initialize the phase.

        Args:
            prompt_builder: Custom prompt builder. If None, uses default.
        """
        self._prompt_builder = prompt_builder

    @property
    def name(self) -> str:
        return "prompt_building"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Build the prompt for LLM generation."""
        # This phase would normally build the prompt
        # For now, we'll let the generation phase handle this
        # since prompt building is tightly coupled with MigrationAgent
        return PhaseResult.ok()


class CodeGenerationPhase(BasePhase):
    """Generates Java code using the LLM.

    Cleans up LLM output and fixes common mistakes.
    """

    def __init__(
        self,
        llm: "LLMProvider",
        simplifier: "BigDecimalSimplifier",
    ) -> None:
        """Initialize the phase.

        Args:
            llm: LLM provider for code generation.
            simplifier: BigDecimal simplifier for cleanup.
        """
        self._llm = llm
        self._simplifier = simplifier

    @property
    def name(self) -> str:
        return "code_generation"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Generate Java code using the LLM."""
        # This phase is handled in the main loop for now
        # due to tight coupling with prompt building
        return PhaseResult.ok()


class SyntaxValidationPhase(BasePhase):
    """Validates Java code syntax before Z3 verification.

    Checks:
    - BigDecimal usage
    - setScale() call presence
    - RoundingMode correctness
    - Variable names
    """

    @property
    def name(self) -> str:
        return "syntax_validation"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Validate the generated Java code syntax."""
        # This phase would call _validate_java_syntax
        # For now, we'll let the main loop handle this
        return PhaseResult.ok()


class FormalVerificationPhase(BasePhase):
    """Verifies equivalence using Z3/Fuzzer.

    Parses Java to IR and verifies against COBOL expression.
    """

    def __init__(self, verifier: "HybridEngine") -> None:
        """Initialize the phase.

        Args:
            verifier: The verification engine.
        """
        self._verifier = verifier

    @property
    def name(self) -> str:
        return "formal_verification"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Verify equivalence of COBOL and Java expressions."""
        # This phase would handle verification
        # For now, we'll let the main loop handle this
        return PhaseResult.ok()


class ErrorDiagnosisPhase(BasePhase):
    """Diagnoses errors for targeted retry.

    Uses the ErrorDiagnoser to categorize errors and
    provide suggestions for the next attempt.
    """

    def __init__(self, diagnoser: "ErrorDiagnoser") -> None:
        """Initialize the phase.

        Args:
            diagnoser: The error diagnoser.
        """
        self._diagnoser = diagnoser

    @property
    def name(self) -> str:
        return "error_diagnosis"

    def execute(self, ctx: TranslationContext) -> PhaseResult:
        """Diagnose the error for targeted retry."""
        # This phase would handle error diagnosis
        # For now, we'll let the main loop handle this
        return PhaseResult.ok()


class ChainedCalculationDetector:
    """Detects chained calculations with intermediate variables."""

    # Patterns that indicate intermediate/chained calculation variables
    INTERMEDIATE_VAR_PATTERNS = [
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

    def detect(self, cobol_statement: str) -> tuple[bool, list[str]]:
        """Detect if this is a chained calculation.

        Args:
            cobol_statement: The COBOL statement.

        Returns:
            Tuple of (is_chained, list of intermediate variable names).
        """
        import re

        found_vars = []
        for pattern in self.INTERMEDIATE_VAR_PATTERNS:
            matches = re.findall(pattern, cobol_statement.upper())
            found_vars.extend(matches)

        return (len(found_vars) > 0, found_vars)
