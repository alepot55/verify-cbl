"""FastAPI REST API for verify-cbl.

Exposes core verification functionality as HTTP endpoints for integration
with external systems, CI/CD pipelines, and AI agents.

Usage:
    uvicorn verify_cbl.api:app --reload
    # or
    verify-cbl serve --port 8000
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from verify_cbl import __version__
from verify_cbl.exact import GNUCOBOL, UNREAD, Check, Limits, check_statement, fields_from, ranges_from
from verify_cbl.parsers import find_computes

# Lazy import FastAPI to avoid import errors when not installed
try:
    from fastapi import FastAPI, HTTPException
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import HTMLResponse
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
    engine: str = "algebra, every input, Z3"


class CheckRequest(BaseModel):
    """Request for checking COBOL/Java equivalence."""
    cobol: str = Field(..., description="COBOL COMPUTE statement")
    java: str = Field(..., description="Java expression")
    cobol_vars: str = Field(default="", description="COBOL variable definitions (e.g., 'AMT:9(5)V99')")
    java_vars: str = Field(
        default="", description="name:min:max, for a variable with fewer values than its PIC allows"
    )
    java_rounding: str = Field(
        default="none", description="What the program does later to a line that does not round"
    )
    dialect: str = Field(default=GNUCOBOL, description="'gnucobol', 'ibm' or 'ibm-extend'")
    assume_fits: bool = Field(
        default=False, description="Take for granted that the result fits its COBOL field"
    )
    timeout_ms: int = Field(default=2000, description="Milliseconds for each call to Z3")


class CheckResponse(BaseModel):
    """Response for equivalence check."""
    is_equivalent: bool
    is_unknown: bool = False
    method: str  # "algebra", "every input", "Z3" or "inputs tried"
    verification_time_ms: float
    counter_example: dict | None = None
    severity: str | None = None  # "critical", "warning", "info"
    message: str
    too_long: bool = False
    """The two differ only because the result does not fit its COBOL field."""
    assumed: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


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
    java_rounding: str = Field(
        default="none", description="What the program does later to a line that does not round"
    )
    dialect: str = Field(default=GNUCOBOL, description="'gnucobol', 'ibm' or 'ibm-extend'")
    assume_fits: bool = Field(default=False, description="Take for granted that each result fits")
    timeout_ms: int = Field(default=2000, description="Milliseconds for each call to Z3")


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
    """A line of Java that is proved the same."""
    error: str | None = None


class CompareResponse(BaseModel):
    """Response for comparison."""
    success: bool
    summary: dict
    matches: list[MatchResult]
    errors: list[str] = Field(default_factory=list)


class BatchRequest(BaseModel):
    """Request for looking at COBOL statements alone."""
    statements: list[str] = Field(..., description="COBOL COMPUTE or MOVE statements")
    cobol_vars: str = Field(default="", description="NAME:PIC of the fields")
    timeout_ms: int = Field(default=2000, description="Milliseconds for each call to Z3")


class BatchResponse(BaseModel):
    """What a translation has to take care of, statement by statement."""
    summary: dict[str, int]
    results: list[dict[str, Any]]


# =============================================================================
# Create FastAPI App
# =============================================================================


def as_json(found: Check, assume_fits: bool) -> dict[str, Any]:
    """An answer, as the API and the MCP server give it."""
    result = found.result(assume_fits)
    example = None
    if ce := result.counter_example:
        example = {
            "inputs": {k: f"{v:f}" for k, v in ce.inputs.items()},
            "cobol_output": f"{ce.output_a:f}",
            "java_output": None if ce.output_b is None else f"{ce.output_b:f}",
            "difference": f"{ce.difference:f}",
            "difference_cents": ce.difference_cents,
        }
    if result.is_equivalent:
        message = "The same on every input"
    elif result.is_unknown:
        message = "Not decided"
    else:
        message = "Penny drift detected"
    return {
        "is_equivalent": result.is_equivalent,
        "is_unknown": result.is_unknown,
        "method": str(result.z3_statistics["how"]),
        "verification_time_ms": result.verification_time_ms,
        "counter_example": example,
        "severity": result.severity.value if example else None,
        "message": message,
        "too_long": found.overflow is not None and not assume_fits,
        "assumed": list(found.assumed),
        "notes": list(found.notes),
    }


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
            "try": "/try",
            "docs": "/docs",
            "health": "/health",
        }

    @app.get("/try", response_class=HTMLResponse, include_in_schema=False)
    async def page() -> str:
        """A form for `/check`."""
        return (Path(__file__).parent / "page.html").read_text(encoding="utf-8")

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
            found = check_statement(
                request.cobol,
                request.java,
                request.cobol_vars,
                ranges=ranges_from(request.java_vars),
                dialect=request.dialect,
                java_rounding=request.java_rounding,
                limits=Limits(solver_seconds=request.timeout_ms / 1000),
            )
        except UNREAD as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return CheckResponse(**as_json(found, request.assume_fits))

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
            from verify_cbl.agent import RuleWriter
            from verify_cbl.translator import FileTranslator

            # Create LLM backend
            llm = None
            backend = request.llm_backend.lower()
            if backend in ("openai", "anthropic") and not request.model:
                raise HTTPException(status_code=400, detail=f"Name a model for {backend}")

            if backend == "ollama":
                from verify_cbl.agent import OllamaLLM
                model_name = request.model or "deepseek-coder-v2"
                if not model_name.startswith("ollama/"):
                    model_name = f"ollama/{model_name}"
                llm = OllamaLLM(model=model_name, temperature=0.0)

            elif backend == "openai":
                try:
                    from verify_cbl.agent import OpenAILLM
                    llm = OpenAILLM(model=request.model, temperature=0.0)
                except ImportError:
                    raise HTTPException(
                        status_code=500,
                        detail="openai required. Install with: pip install openai"
                    )

            elif backend == "anthropic":
                try:
                    from verify_cbl.agent import AnthropicLLM
                    llm = AnthropicLLM(model=request.model, temperature=0.0)
                except ImportError:
                    raise HTTPException(
                        status_code=500,
                        detail="anthropic required. Install with: pip install anthropic"
                    )

            else:
                llm = RuleWriter()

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
            from verify_cbl.compare import StatementMatcher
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
                cobol_statements = find_computes(request.cobol_source)

                # Extract Java statements
                java_extractor = JavaStatementExtractor()
                java_result = java_extractor.extract_file(java_path)

                # Match and verify
                matcher = StatementMatcher(
                    z3_timeout_ms=request.timeout_ms,
                    java_rounding=request.java_rounding,
                    dialect=request.dialect,
                    assume_fits=request.assume_fits,
                )

                match_result = matcher.match_and_verify(
                    cobol_result=cobol_result,
                    java_result=java_result,
                    cobol_statements=cobol_statements,
                )

                matches = []
                for detail in match_result.verifications:
                    pair = detail.matched_pair
                    example = None
                    if detail.counter_example is not None:
                        example = {
                            "inputs": {k: f"{v:f}" for k, v in detail.counter_example.items()},
                            "cobol_output": str(detail.cobol_result),
                            "java_output": str(detail.java_result),
                        }
                    matches.append(MatchResult(
                        cobol_statement=pair.cobol_statement,
                        cobol_line=pair.cobol_line,
                        java_statement=pair.java_statement and pair.java_statement.line_content,
                        java_line=pair.java_line,
                        is_equivalent=None if detail.error else detail.is_equivalent,
                        method=None if detail.error else detail.verification_method,
                        counter_example=example,
                        fix_suggestion=detail.proved_java,
                        error=detail.error,
                    ))

                return CompareResponse(
                    success=True,
                    summary=match_result.summary,
                    matches=matches,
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
        Look at COBOL statements alone, before any Java is written.

        For each: whether rounding matters, whether the result can be too long for its field,
        whether IBM and GnuCOBOL differ, and a line of Java that is proved.
        """
        from verify_cbl.audit import audit_statement, summary_of

        try:
            fields = fields_from(request.cobol_vars)
        except UNREAD as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        limits = Limits(solver_seconds=request.timeout_ms / 1000)
        results = [
            {"id": n, **audit_statement(text, fields, limits)}
            for n, text in enumerate(request.statements, 1)
        ]
        return BatchResponse(summary=summary_of(results), results=results)

    return app


# Create app instance (for uvicorn)
if FASTAPI_AVAILABLE:
    app = create_app()
else:
    app = None
