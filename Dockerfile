# verify-cbl Docker image
# Multi-stage build for minimal final image
#
# Usage:
#   # Build CLI image
#   docker build -t verify-cbl .
#
#   # Build API server image
#   docker build --target api -t verify-cbl-api .
#
#   # Run API server
#   docker run -p 127.0.0.1:8000:8000 verify-cbl-api
#
#   # Health check
#   curl http://localhost:8000/health

# Stage 1: Builder
FROM python:3.12-slim AS builder

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml uv.lock README.md ./
COPY src/ src/

# The versions of uv.lock, without the Streamlit demo and the test tools
RUN uv sync --frozen --no-dev --no-editable \
    --extra agent --extra reports --extra api --extra mcp

# Stage 2: Runtime (CLI mode)
FROM python:3.12-slim AS runtime

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv

# Set environment
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Create non-root user for security
RUN useradd --create-home --shell /bin/bash verifycbl
USER verifycbl

# Default command: show help
ENTRYPOINT ["python", "-m", "verify_cbl.cli"]
CMD ["--help"]

# Labels
LABEL org.opencontainers.image.title="verify-cbl"
LABEL org.opencontainers.image.description="Formal verification for COBOL to Java migration"
LABEL org.opencontainers.image.version="0.2.0"
LABEL org.opencontainers.image.authors="Alessandro Potenza <ap.alessandro.potenza@gmail.com>"


# Stage 3: API Server
FROM runtime AS api

# Expose API port
EXPOSE 8000

# Health check for API mode - check HTTP endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

# Run API server
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
