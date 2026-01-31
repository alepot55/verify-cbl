"""FastAPI REST API for verify-cbl.

Exposes core verification functionality as HTTP endpoints for integration
with external systems, CI/CD pipelines, and AI agents.

Usage:
    uvicorn verify_cbl.api:app --reload
    # or
    verify-cbl serve --port 8000
"""

from __future__ import annotations

import hashlib
import re
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from verify_cbl import __version__
from verify_cbl.engine import HybridConfig, HybridEngine, SymbolicEngine
from verify_cbl.ir import NumericType, RangeConstraint, RoundingMode, Variable
from verify_cbl.parsers import (
    CobolComputeParser,
    JavaMathParser,
    JavaSymbolTable,
    JavaVariableInfo,
    SymbolTable,
)
from verify_cbl.reporting import Severity, VerificationMethod

# Lazy import FastAPI to avoid import errors when not installed
try:
    from fastapi import FastAPI, HTTPException, UploadFile, File, Form
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse
    FASTAPI_AVAILABLE = True
except ImportError:
    FASTAPI_AVAILABLE = False
    FastAPI = None  # type: ignore


# =============================================================================
# Pydantic Models for Request/Response
# =============================================================================


class HealthResponse(BaseModel):
    """Health check response."""
    status: str = "healthy"
    version: str = __version__
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    engine: str = "Z3 SMT Solver + Monte Carlo Fuzzing"


class CheckRequest(BaseModel):
    """Request for checking COBOL/Java equivalence."""
    cobol: str = Field(..., description="COBOL COMPUTE statement")
    java: str = Field(..., description="Java expression")
    cobol_vars: str = Field(default="", description="COBOL variable definitions (e.g., 'AMT:9(5)V99')")
    java_rounding: str = Field(default="down", description="Java rounding mode: 'none', 'down', 'half_up'")
    timeout_ms: int = Field(default=2000, description="Z3 solver timeout in milliseconds")
    use_hybrid: bool = Field(default=True, description="Use hybrid verification (Z3 + fuzzing fallback)")


class CheckResponse(BaseModel):
    """Response for equivalence check."""
    is_equivalent: bool
    method: str  # "formal" or "fuzzing"
    verification_time_ms: float
    counter_example: dict | None = None
    severity: str | None = None  # "critical", "warning", "info"
    message: str


class TranslateRequest(BaseModel):
    """Request for COBOL to Java translation."""
    cobol_source: str = Field(..., description="COBOL source code")
    class_name: str = Field(default="Translated", description="Java class name for output")
    llm_backend: str = Field(default="mock", description="LLM backend: 'mock', 'ollama', 'openai', 'anthropic'")
    model: str = Field(default="", description="Model name for the LLM backend")
    max_attempts: int = Field(default=3, description="Max self-correction attempts for math verification")
    run_validation: bool = Field(default=True, description="Run comparison validation after translation")


class TranslateResponse(BaseModel):
    """Response for translation."""
    success: bool
    java_code: str | None = None
    statements_total: int = 0
    statements_verified: int = 0
    statements_llm: int = 0
    verification_rate: float = 0.0
    audit: dict | None = None
    errors: list[str] = Field(default_factory=list)


class CompareRequest(BaseModel):
    """Request for comparing COBOL and Java files."""
    cobol_source: str = Field(..., description="COBOL source code")
    java_source: str = Field(..., description="Java source code")
    java_rounding: str = Field(default="down", description="Assumed Java rounding mode")
    timeout_ms: int = Field(default=2000, description="Z3 solver timeout per statement")
    transactions_per_year: int = Field(default=1_000_000, description="Transaction volume for risk calculation")


class MatchResult(BaseModel):
    """Result for a single matched statement pair."""
    cobol_statement: str
    cobol_line: int
    java_statement: str | None
    java_line: int | None
    is_equivalent: bool | None  # None if not matched/verified
    method: str | None
    counter_example: dict | None = None
    fix_suggestion: str | None = None


class CompareResponse(BaseModel):
    """Response for comparison."""
    success: bool
    summary: dict
    matches: list[MatchResult]
    annual_risk_eur: float = 0.0
    errors: list[str] = Field(default_factory=list)


class BatchRequest(BaseModel):
    """Request for batch verification."""
    statements: list[str] = Field(..., description="List of COBOL COMPUTE statements")
    timeout_ms: int = Field(default=2000, description="Z3 timeout per statement")
    transactions_per_year: int = Field(default=1_000_000, description="Annual transaction volume")


class BatchResult(BaseModel):
    """Result for a single statement in batch."""
    id: int
    statement: str
    status: str  # "verified", "drift", "error"
    drift_detected: bool = False
    counter_example: dict | None = None
    business_impact: dict | None = None
    time_ms: float = 0.0


class BatchResponse(BaseModel):
    """Response for batch verification."""
    total_statements: int
    verified: int
    drift_detected: int
    errors: int
    total_annual_risk_eur: float
    results: list[BatchResult]


# =============================================================================
# Helper Functions
# =============================================================================


def cobol_to_java_name(cobol_name: str) -> str:
    """Convert COBOL variable name to Java camelCase."""
    name = cobol_name.upper()
    for prefix in ["WS-", "WK-", "W-"]:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    parts = name.lower().split("-")
    if not parts:
        return cobol_name.lower()
    result = parts[0]
    for part in parts[1:]:
        result += part.title()
    return result


def parse_cobol_vars(vars_str: str, symbol_table: SymbolTable) -> None:
    """Parse COBOL variable definitions."""
    if not vars_str:
        return
    parts = vars_str.replace(",", " ").split()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"Invalid variable format: '{part}'. Expected 'NAME:PIC'")
        name, pic = part.split(":", 1)
        symbol_table.define(name.strip(), pic.strip())


def get_rounding_mode(mode_str: str) -> RoundingMode | None:
    """Convert rounding mode string to enum."""
    modes = {
        "none": None,
        "down": RoundingMode.DOWN,
        "half_up": RoundingMode.HALF_UP,
        "floor": RoundingMode.FLOOR,
        "ceil": RoundingMode.CEILING,
    }
    return modes.get(mode_str.lower())


# =============================================================================
# Create FastAPI App
# =============================================================================


def create_app() -> "FastAPI":
    """Create and configure the FastAPI application."""
    if not FASTAPI_AVAILABLE:
        raise ImportError(
            "FastAPI not installed. Install with: pip install fastapi uvicorn"
        )

    app = FastAPI(
        title="verify-cbl API",
        description="Formal verification engine for COBOL to Java migration - detects penny drift",
        version=__version__,
        docs_url="/docs",
        redoc_url="/redoc",
    )

    # CORS middleware for browser-based clients
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],  # Configure appropriately for production
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # =========================================================================
    # Health Check
    # =========================================================================

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    async def health_check():
        """Check API health status."""
        return HealthResponse()

    @app.get("/", tags=["System"])
    async def root():
        """API root - returns basic info."""
        return {
            "name": "verify-cbl",
            "version": __version__,
            "docs": "/docs",
            "health": "/health",
        }

    # =========================================================================
    # Check Endpoint - Single Statement Verification
    # =========================================================================

    @app.post("/check", response_model=CheckResponse, tags=["Verification"])
    async def check_equivalence(request: CheckRequest):
        """
        Check if COBOL and Java expressions are semantically equivalent.

        Detects penny drift caused by rounding mode differences.
        """
        try:
            # Parse COBOL
            cobol_symbols = SymbolTable()
            parse_cobol_vars(request.cobol_vars, cobol_symbols)

            cobol_parser = CobolComputeParser(cobol_symbols, auto_declare=True)
            cobol_result = cobol_parser.parse(request.cobol)
            cobol_expr = cobol_result.expression

            # Build shared inputs from COBOL variables
            shared_inputs = []
            for var in cobol_symbols.all_variables():
                var_info = cobol_symbols._variables.get(var.name.upper())
                shared_var = Variable(
                    name=var.name,
                    type_=NumericType.DECIMAL,
                    constraints=(
                        RangeConstraint(
                            min_value=Decimal("0.01"),
                            max_value=Decimal("100.00"),
                        ),
                    ),
                )
                shared_inputs.append(shared_var)

            # Build Java symbol table
            java_symbols = JavaSymbolTable(default_type=NumericType.DECIMAL)
            for var in shared_inputs:
                java_symbols.define(
                    var.name,
                    type_=NumericType.DECIMAL,
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                )
                if var.name.lower() != var.name:
                    lower_info = JavaVariableInfo(
                        name=var.name,
                        type_=NumericType.DECIMAL,
                        min_value=Decimal("0.01"),
                        max_value=Decimal("100.00"),
                    )
                    java_symbols._variables[var.name.lower()] = lower_info

            # Parse Java
            java_code = request.java
            for type_kw in ["double ", "float ", "Double ", "Float "]:
                java_code = java_code.replace(type_kw, "")

            java_parser = JavaMathParser(
                symbol_table=java_symbols,
                default_type=NumericType.DECIMAL,
                auto_declare=False,
            )
            java_result = java_parser.parse(java_code)
            java_expr = java_result.expression

            # Apply rounding
            rounding_mode = get_rounding_mode(request.java_rounding)
            if rounding_mode is not None:
                from verify_cbl.ir import RoundingOp
                java_expr = RoundingOp(operand=java_expr, scale=2, mode=rounding_mode)

            # Verify
            if request.use_hybrid:
                config = HybridConfig(
                    z3_timeout_ms=min(request.timeout_ms, 2000),
                    fuzzing_iterations=100_000,
                )
                engine = HybridEngine(config)
            else:
                engine = SymbolicEngine(timeout_ms=request.timeout_ms)

            result = engine.verify_equivalence(
                expr_a=cobol_expr,
                expr_b=java_expr,
                shared_inputs=shared_inputs,
            )

            # Build response
            counter_example = None
            if result.counter_example:
                ce = result.counter_example
                counter_example = {
                    "inputs": {k: str(v) for k, v in ce.inputs.items()},
                    "cobol_output": str(ce.output_a),
                    "java_output": str(ce.output_b),
                    "difference": str(ce.difference),
                    "difference_cents": ce.difference_cents,
                }

            severity = None
            if not result.is_equivalent and result.severity:
                severity = result.severity.value

            message = "Equivalent" if result.is_equivalent else "Penny drift detected"
            if result.is_unknown:
                message = "Verification timeout"

            return CheckResponse(
                is_equivalent=result.is_equivalent,
                method=result.method.value if result.method else "unknown",
                verification_time_ms=result.verification_time_ms,
                counter_example=counter_example,
                severity=severity,
                message=message,
            )

        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    # =========================================================================
    # Translate Endpoint - Full File Translation
    # =========================================================================

    @app.post("/translate", response_model=TranslateResponse, tags=["Translation"])
    async def translate_cobol(request: TranslateRequest):
        """
        Translate COBOL source code to Java with formal verification.

        Mathematical statements are verified with Z3 SMT solver.
        Control flow is translated using LLM.
        """
        try:
            from verify_cbl.agent import MockLLM
            from verify_cbl.translator import FileTranslator

            # Create LLM backend
            llm = None
            backend = request.llm_backend.lower()

            if backend == "ollama":
                try:
                    from verify_cbl.agent import OllamaLLM
                    model_name = request.model or "deepseek-coder-v2"
                    if not model_name.startswith("ollama/"):
                        model_name = f"ollama/{model_name}"
                    llm = OllamaLLM(model=model_name, temperature=0.0)
                except ImportError:
                    raise HTTPException(
                        status_code=500,
                        detail="litellm required for Ollama. Install with: pip install litellm"
                    )

            elif backend == "openai":
                try:
                    from verify_cbl.agent import OpenAILLM
                    model_name = request.model or "gpt-4-turbo-preview"
                    llm = OpenAILLM(model=model_name, temperature=0.0)
                except ImportError:
                    raise HTTPException(
                        status_code=500,
                        detail="openai required. Install with: pip install openai"
                    )

            elif backend == "anthropic":
                try:
                    from verify_cbl.agent import AnthropicLLM
                    model_name = request.model or "claude-3-5-sonnet-20241022"
                    llm = AnthropicLLM(model=model_name, temperature=0.0)
                except ImportError:
                    raise HTTPException(
                        status_code=500,
                        detail="anthropic required. Install with: pip install anthropic"
                    )

            else:
                llm = MockLLM()

            # Create temp files for translation
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".cbl", delete=False
            ) as cobol_file:
                cobol_file.write(request.cobol_source)
                cobol_path = cobol_file.name

            # Generate output path
            java_filename = f"{request.class_name}.java"
            java_path = Path(tempfile.gettempdir()) / java_filename

            # Create translator and run
            translator = FileTranslator(
                llm=llm,
                max_math_attempts=request.max_attempts,
                verbose=False,
            )

            # Create audit path
            audit_path = Path(tempfile.gettempdir()) / "audit.json"
            result = translator.translate_file(
                str(cobol_path),
                str(java_path),
                audit_path=audit_path,
            )

            # Read outputs
            java_code = None
            if java_path.exists():
                java_code = java_path.read_text()

            audit_data = None
            if audit_path.exists():
                import json
                audit_data = json.loads(audit_path.read_text())

            # Cleanup
            Path(cobol_path).unlink(missing_ok=True)

            verification_rate = (
                (result.statements_verified / result.statements_total * 100)
                if result.statements_total > 0
                else 0
            )

            return TranslateResponse(
                success=result.success,
                java_code=java_code,
                statements_total=result.statements_total,
                statements_verified=result.statements_verified,
                statements_llm=result.statements_llm,
                verification_rate=verification_rate,
                audit=audit_data,
                errors=result.errors,
            )

        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # =========================================================================
    # Compare Endpoint - Compare COBOL and Java
    # =========================================================================

    @app.post("/compare", response_model=CompareResponse, tags=["Verification"])
    async def compare_cobol_java(request: CompareRequest):
        """
        Compare COBOL source with Java translation for penny drift.

        Automatically matches statements and detects semantic differences.
        """
        try:
            from verify_cbl.compare import CompareReportGenerator, StatementMatcher
            from verify_cbl.scanners import DataDivisionScanner, JavaStatementExtractor

            # Create temp files
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".cbl", delete=False
            ) as cobol_file:
                cobol_file.write(request.cobol_source)
                cobol_path = cobol_file.name

            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".java", delete=False
            ) as java_file:
                java_file.write(request.java_source)
                java_path = java_file.name

            try:
                # Scan COBOL
                cobol_scanner = DataDivisionScanner()
                cobol_result = cobol_scanner.scan_file(cobol_path)

                # Extract COMPUTE statements
                compute_pattern = re.compile(
                    r"COMPUTE\s+[A-Z][A-Z0-9\-]*\s+(?:ROUNDED\s+)?=\s*[^.]+\.",
                    re.IGNORECASE | re.MULTILINE,
                )
                cobol_statements: list[tuple[str, int]] = []
                for i, line in enumerate(request.cobol_source.split("\n"), 1):
                    for match in compute_pattern.finditer(line):
                        cobol_statements.append((match.group().strip(), i))

                # Extract Java statements
                java_extractor = JavaStatementExtractor()
                java_result = java_extractor.extract_file(java_path)

                # Match and verify
                rounding_mode = get_rounding_mode(request.java_rounding) or RoundingMode.DOWN
                matcher = StatementMatcher(
                    z3_timeout_ms=request.timeout_ms,
                    java_rounding=rounding_mode,
                )

                match_result = matcher.match_and_verify(
                    cobol_result=cobol_result,
                    java_result=java_result,
                    cobol_statements=cobol_statements,
                )

                # Build response
                matches = []
                for m in match_result.matches:
                    counter_example = None
                    if hasattr(m, 'counter_example') and m.counter_example:
                        counter_example = {
                            "inputs": {k: str(v) for k, v in m.counter_example.items()},
                        }

                    matches.append(MatchResult(
                        cobol_statement=m.cobol_statement,
                        cobol_line=m.cobol_line,
                        java_statement=m.java_statement,
                        java_line=m.java_line,
                        is_equivalent=m.is_equivalent,
                        method=m.method.value if m.method else None,
                        counter_example=counter_example,
                        fix_suggestion=m.fix_suggestion if hasattr(m, 'fix_suggestion') else None,
                    ))

                # Calculate annual risk
                annual_risk = 0.0
                for m in match_result.matches:
                    if not m.is_equivalent and hasattr(m, 'drift_amount'):
                        # Assume 1% occurrence rate
                        annual_risk += float(m.drift_amount or 0) * request.transactions_per_year * 0.01

                return CompareResponse(
                    success=True,
                    summary=match_result.summary,
                    matches=matches,
                    annual_risk_eur=annual_risk,
                )

            finally:
                # Cleanup
                Path(cobol_path).unlink(missing_ok=True)
                Path(java_path).unlink(missing_ok=True)

        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    # =========================================================================
    # Batch Endpoint - Batch Verification
    # =========================================================================

    @app.post("/batch", response_model=BatchResponse, tags=["Verification"])
    async def batch_verify(request: BatchRequest):
        """
        Batch verify multiple COBOL COMPUTE statements.

        Returns verification results and business impact analysis.
        """
        try:
            from verify_cbl.ir import RoundingOp
            from verify_cbl.parsers import ComputeStatement, MoveStatement

            config = HybridConfig(
                z3_timeout_ms=request.timeout_ms,
                fuzzing_iterations=50_000,
            )
            engine = HybridEngine(config)
            symbols = SymbolTable()
            parser = CobolComputeParser(symbols, auto_declare=True)

            results = []
            total_risk = 0.0
            verified_count = 0
            drift_count = 0
            error_count = 0

            for i, stmt in enumerate(request.statements, 1):
                result_entry = BatchResult(
                    id=i,
                    statement=stmt,
                    status="unknown",
                )

                try:
                    # Determine statement type
                    stmt_upper = stmt.upper().strip()
                    if stmt_upper.startswith("COMPUTE"):
                        parsed = parser.parse(stmt)
                    elif stmt_upper.startswith("MOVE"):
                        parsed = parser.parse_move(stmt)
                    else:
                        result_entry.status = "error"
                        error_count += 1
                        results.append(result_entry)
                        continue

                    # Create Java equivalent with DOWN rounding
                    if isinstance(parsed, ComputeStatement):
                        cobol_expr = parsed.expression
                        if isinstance(cobol_expr, RoundingOp):
                            java_expr = RoundingOp(
                                operand=cobol_expr.operand,
                                scale=cobol_expr.scale,
                                mode=RoundingMode.DOWN,
                            )
                        else:
                            java_expr = cobol_expr
                    elif isinstance(parsed, MoveStatement):
                        cobol_expr = parsed.expression
                        java_expr = cobol_expr
                    else:
                        result_entry.status = "error"
                        error_count += 1
                        results.append(result_entry)
                        continue

                    # Get variables
                    shared_inputs = symbols.all_variables()

                    # Verify
                    import time
                    start = time.time()
                    vresult = engine.verify_equivalence(cobol_expr, java_expr, shared_inputs)
                    elapsed = (time.time() - start) * 1000

                    result_entry.time_ms = elapsed

                    if vresult.is_equivalent:
                        result_entry.status = "verified"
                        verified_count += 1
                    else:
                        result_entry.status = "drift"
                        result_entry.drift_detected = True
                        drift_count += 1

                        if vresult.counter_example:
                            ce = vresult.counter_example
                            result_entry.counter_example = {
                                "inputs": {k: str(v) for k, v in ce.inputs.items()},
                                "cobol_output": str(ce.output_a),
                                "java_output": str(ce.output_b),
                            }

                            # Calculate business impact
                            drift_per_tx = abs(ce.output_a - ce.output_b)
                            annual_impact = float(drift_per_tx) * request.transactions_per_year * 0.01
                            result_entry.business_impact = {
                                "drift_per_transaction": str(drift_per_tx),
                                "estimated_annual_impact_eur": round(annual_impact, 2),
                            }
                            total_risk += annual_impact

                except Exception as e:
                    result_entry.status = "error"
                    error_count += 1

                results.append(result_entry)

            return BatchResponse(
                total_statements=len(request.statements),
                verified=verified_count,
                drift_detected=drift_count,
                errors=error_count,
                total_annual_risk_eur=round(total_risk, 2),
                results=results,
            )

        except Exception as e:
            raise HTTPException(status_code=500, detail=str(e))

    return app


# Create app instance (for uvicorn)
if FASTAPI_AVAILABLE:
    app = create_app()
else:
    app = None
