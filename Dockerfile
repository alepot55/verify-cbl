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
#   docker run -p 8000:8000 verify-cbl-api
#
#   # Health check
#   curl http://localhost:8000/health

# Stage 1: Builder
FROM python:3.12-slim as builder

WORKDIR /app

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Install uv for fast dependency resolution
RUN pip install --no-cache-dir uv

# Copy project files
COPY pyproject.toml uv.lock* ./
COPY src/ src/

# Create virtual environment and install dependencies
RUN uv venv && \
    . .venv/bin/activate && \
    uv pip install -e ".[all]" || \
    pip install --no-cache-dir -e ".[all]"

# Stage 2: Runtime (CLI mode)
FROM python:3.12-slim as runtime

WORKDIR /app

# Copy virtual environment from builder
COPY --from=builder /app/.venv /app/.venv

# Copy source code
COPY src/ src/
COPY examples/ examples/

# Set environment
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH="/app/src:$PYTHONPATH"
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

# Create non-root user for security
RUN useradd --create-home --shell /bin/bash verifycbl
USER verifycbl

# Health check for CLI mode
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD python -c "import verify_cbl; print('OK')" || exit 1

# Default command: show help
ENTRYPOINT ["python", "-m", "verify_cbl.cli"]
CMD ["--help"]

# Labels
LABEL org.opencontainers.image.title="verify-cbl"
LABEL org.opencontainers.image.description="Formal verification for COBOL to Java migration"
LABEL org.opencontainers.image.version="0.1.0"
LABEL org.opencontainers.image.authors="Alessandro Potenza <ap.alessandro.potenza@gmail.com>"


# Stage 3: API Server
FROM runtime as api

# Expose API port
EXPOSE 8000

# Health check for API mode - check HTTP endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

# Run API server
CMD ["serve", "--host", "0.0.0.0", "--port", "8000"]
