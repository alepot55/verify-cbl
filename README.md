# verify-cbl

**Neuro-Symbolic Formal Verification Engine for COBOL to Java Migration**

Detects **penny drift** (rounding differences) between COBOL and Java financial calculations using Z3 SMT solver with Monte Carlo fuzzing fallback. The self-correcting LLM agent translates COBOL to mathematically proven Java code.

## Key Features

- **Z3 Formal Proof** - Mathematical proof of equivalence, not just testing
- **Hybrid Verification** - Falls back to 100k Monte Carlo fuzzing when Z3 times out
- **Self-Correcting Agent** - LLM translation with automatic fix when verification fails
- **100% Accuracy** - Proven on 42 benchmark cases covering payroll, insurance, banking
- **Full-File Translation** - Translates complete COBOL programs to Java classes
- **Template-Based Handlers** - COBOL intrinsic functions (NUMVAL, ANNUITY) verified deterministically

---

## Table of Contents

- [Why verify-cbl?](#why-verify-cbl)
- [Quick Start](#quick-start)
- [Installation](#installation)
- [Usage](#usage)
  - [CLI Commands](#cli-commands)
  - [Python API](#python-api)
  - [REST API](#rest-api)
  - [Streamlit Demo](#streamlit-demo)
- [Architecture](#architecture)
- [Supported COBOL Features](#supported-cobol-features)
- [LLM Providers](#llm-providers)
- [Configuration](#configuration)
- [Testing](#testing)
- [Docker Deployment](#docker-deployment)
- [Benchmarks](#benchmarks)
- [Contributing](#contributing)
- [License](#license)

---

## Why verify-cbl?

When migrating COBOL to Java, standard LLM translation produces code that **looks correct but isn't financially equivalent**. The problem:

| COBOL                                        | Naive Java                        | Difference        |
|----------------------------------------------|-----------------------------------|-------------------|
| `COMPUTE TAX ROUNDED = AMOUNT * 0.22.`       | `double tax = amount * 0.22;`     | ±$0.01 per transaction |
| HALF_UP rounding at 2 decimals               | IEEE 754 floating-point truncation | Millions in annual drift |

**verify-cbl solves this** by:

1. Parsing COBOL COMPUTE statements to an IR (Intermediate Representation)
2. Having an LLM generate Java BigDecimal code
3. **Formally verifying** the Java is mathematically equivalent to COBOL
4. If drift is detected, feeding the counter-example back to the LLM for self-correction

The result: **Java code that is proven equivalent**, not just "probably correct."

---

## Quick Start

```bash
# Install with uv (recommended)
uv pip install -e ".[all]"

# Or with pip
pip install -e ".[all]"

# Run demo
uv run verify-cbl demo

# Translate a COBOL file (demo mode)
uv run verify-cbl translate -s tests/industrial_cases/case1_payroll_complex.cbl -o Payroll.java

# Start Streamlit demo
uv run streamlit run demo/streamlit_app.py
```

---

## Installation

### Prerequisites

- Python 3.12+
- [uv](https://github.com/astral-sh/uv) (recommended) or pip

### Install Options

```bash
# Clone repository
git clone https://github.com/yourusername/verify-cbl.git
cd verify-cbl

# Core only (Z3 verification, CLI)
uv pip install -e .

# With LLM translation
uv pip install -e ".[agent]"

# With REST API
uv pip install -e ".[api]"

# With Streamlit demo
uv pip install -e ".[demo]"

# Everything
uv pip install -e ".[all]"
```

### Dependencies

| Package | Purpose |
|---------|---------|
| `z3-solver` | Core SMT solver for formal verification |
| `pydantic` | Data validation and settings |
| `typer` | CLI framework |
| `rich` | Beautiful terminal output |
| `litellm` | LLM integration (agent) |
| `fastapi` | REST API server (api) |
| `streamlit` | Web demo (demo) |

---

## Usage

### CLI Commands

```bash
# Verify single statement
verify-cbl check \
  --cobol "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22." \
  --cobol-vars "WS-AMOUNT:9(7)V99,WS-TAX:9(6)V99" \
  --java "double tax = amount * 0.22;"

# Translate COBOL file to Java
verify-cbl translate \
  -s payroll.cbl \
  -o Payroll.java \
  --llm ollama \
  --model deepseek-coder-v2

# Compare existing COBOL and Java files
verify-cbl compare --cobol legacy.cbl --java Modern.java

# Batch verify multiple statements
verify-cbl batch statements.cbl -o report.json

# Scan COBOL file for variables
verify-cbl scan payroll.cbl

# Start REST API server
verify-cbl serve --port 8000

# Start Streamlit demo
verify-cbl demo-streamlit

# Show all features
verify-cbl info
```

### Python API

```python
from decimal import Decimal
from verify_cbl import (
    SymbolicEngine, Variable, NumericType, RangeConstraint,
    CobolComputeParser, SymbolTable, MigrationAgent, MockLLM
)

# 1. Direct verification
engine = SymbolicEngine()
amount = Variable(
    name="amount",
    type_=NumericType.DECIMAL,
    constraints=[RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("1000"))]
)

# Parse and verify
symbols = SymbolTable()
symbols.define("WS-AMOUNT", "9(7)V99")
symbols.define("WS-TAX", "9(6)V99")
parser = CobolComputeParser(symbols)
cobol_expr = parser.parse("COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.").expression

result = engine.verify_equivalence(cobol_expr, java_expr, [amount])
print(f"Equivalent: {result.is_equivalent}")
if not result.is_equivalent:
    print(f"Counter-example: {result.counter_example}")

# 2. LLM-powered translation with verification
agent = MigrationAgent(llm=MockLLM(), max_attempts=5)
result = agent.translate(
    "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
    "WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99"
)
print(f"Java: {result.java_code}")
print(f"Verified: {result.success}")

# 3. Full file translation
from verify_cbl import FileTranslator
from verify_cbl.agent import OllamaLLM

translator = FileTranslator(
    llm=OllamaLLM(model="deepseek-coder-v2"),
    max_math_attempts=5,
)
result = translator.translate_file("legacy.cbl", "Modern.java")
print(f"Statements verified: {result.statements_verified}/{result.statements_total}")
```

### REST API

Start the server:
```bash
verify-cbl serve --port 8000
```

Endpoints:

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Health check |
| POST | `/check` | Verify single COBOL/Java statement |
| POST | `/translate` | Translate COBOL to verified Java |
| POST | `/compare` | Compare COBOL and Java files |
| POST | `/batch` | Batch verify multiple statements |

Example:
```bash
curl -X POST http://localhost:8000/check \
  -H "Content-Type: application/json" \
  -d '{
    "cobol": "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
    "java": "BigDecimal tax = amount.multiply(new BigDecimal(\"0.22\")).setScale(2, RoundingMode.HALF_UP);",
    "cobol_vars": "WS-AMOUNT:9(7)V99,WS-TAX:9(6)V99"
  }'
```

### Streamlit Demo

Interactive web UI for exploring verify-cbl:

```bash
uv run streamlit run demo/streamlit_app.py
```

Features:
- Upload COBOL files or paste code
- Select industrial case studies
- Real-time Z3/Fuzzing verification
- Financial impact analysis (ROI calculator)
- Side-by-side COBOL/Java comparison

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        User Input                               │
│              (COBOL Statement + Variable Definitions)           │
└─────────────────────┬───────────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                    CobolComputeParser                           │
│         Lexer → Parser → IR Expression Tree                     │
└─────────────────────┬───────────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                    MigrationAgent                               │
│   ┌─────────────┐    ┌─────────────┐    ┌─────────────┐        │
│   │ LLM Prompt  │───▶│ Java Code   │───▶│  Simplifier │        │
│   │ Generation  │    │ Generation  │    │ BigDecimal  │        │
│   └─────────────┘    └─────────────┘    └─────────────┘        │
└─────────────────────┬───────────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                    HybridEngine                                  │
│   ┌─────────────────────┐    ┌─────────────────────────────┐   │
│   │   Z3 SMT Solver     │    │   Monte Carlo Fuzzing       │   │
│   │   (2s timeout)      │───▶│   (100k random tests)       │   │
│   │   Formal Proof      │    │   Statistical Validation    │   │
│   └─────────────────────┘    └─────────────────────────────┘   │
└─────────────────────┬───────────────────────────────────────────┘
                      │
                      ▼
┌─────────────────────────────────────────────────────────────────┐
│                 VerificationResult                               │
│   • is_equivalent: bool                                         │
│   • counter_example: {inputs, outputs, difference}              │
│   • method: FORMAL | FUZZING | HYBRID                           │
│   • verification_time_ms: float                                 │
└─────────────────────────────────────────────────────────────────┘
                      │
                      ▼ (if drift detected)
┌─────────────────────────────────────────────────────────────────┐
│                    Self-Correction Loop                          │
│   Counter-example fed back to LLM with error diagnosis          │
│   Retry up to max_attempts (default: 5)                         │
└─────────────────────────────────────────────────────────────────┘
```

### Directory Structure

```
verify-cbl/
├── src/verify_cbl/
│   ├── __init__.py              # Public API exports
│   ├── cli.py                   # Typer CLI (15 commands)
│   ├── api.py                   # FastAPI REST server
│   ├── config.py                # Configuration & DI
│   ├── agent/                   # Neuro-symbolic migration agent
│   │   ├── migration.py         # MigrationAgent (self-correcting)
│   │   ├── providers/           # LLM providers (Mock, Ollama, OpenAI, Anthropic)
│   │   ├── diagnostics/         # Error diagnosis (Strategy pattern)
│   │   └── pipeline/            # Translation pipeline (6 phases)
│   ├── engine/                  # Verification engines
│   │   ├── symbolic.py          # Z3 SMT solver
│   │   ├── fuzzing.py           # Monte Carlo fuzzing
│   │   └── hybrid.py            # Combined strategy
│   ├── ir/                      # Intermediate Representation
│   │   ├── expressions.py       # Expression tree nodes
│   │   ├── constraints.py       # Variable constraints
│   │   └── types.py             # Numeric types & rounding
│   ├── parsers/                 # Language parsers
│   │   ├── cobol.py             # COBOL COMPUTE parser
│   │   ├── java.py              # Java expression parser
│   │   └── bigdecimal_simplifier.py  # BigDecimal → arithmetic
│   ├── translator/              # Full-file translation
│   │   ├── file_translator.py   # Main orchestrator
│   │   └── code_generator.py    # Java class generation
│   ├── scanners/                # Static analysis
│   ├── prompts/                 # LLM prompt templates (YAML)
│   └── compare/                 # COBOL vs Java comparison
├── tests/                       # 421+ tests
│   ├── industrial_cases/        # 8 complex real-world cases
│   └── cobol_samples/           # 10 sample COBOL programs
├── demo/                        # Streamlit web demo
├── benchmarks/                  # 42 benchmark cases
├── Dockerfile                   # Multi-stage Docker build
└── docker-compose.yml           # API + CLI containers
```

---

## Supported COBOL Features

### Statements

| Statement | Status | Example |
|-----------|--------|---------|
| COMPUTE | ✅ Full support | `COMPUTE TAX ROUNDED = AMT * 0.22.` |
| ADD | ✅ Normalized to COMPUTE | `ADD A TO B GIVING C.` |
| SUBTRACT | ✅ Normalized to COMPUTE | `SUBTRACT X FROM Y.` |
| MULTIPLY | ✅ Normalized to COMPUTE | `MULTIPLY A BY B GIVING C.` |
| DIVIDE | ✅ Normalized to COMPUTE | `DIVIDE A BY B GIVING C.` |
| MOVE | ✅ Supported | `MOVE X TO Y.` |
| IF/ELSE | ✅ Nested support | `IF X > Y COMPUTE Z = X ELSE COMPUTE Z = Y END-IF.` |
| PERFORM VARYING | ✅ Loop translation | `PERFORM ... VARYING I FROM 1 BY 1 UNTIL I > N.` |

### Intrinsic Functions

| Function | Status | Java Translation |
|----------|--------|------------------|
| NUMVAL | ✅ Template | `new BigDecimal(x.trim())` |
| NUMVAL-C | ✅ Template | Currency string parsing |
| ABS | ✅ Template | `x.abs()` |
| INTEGER | ✅ Template | `x.setScale(0, RoundingMode.DOWN)` |
| ANNUITY | ✅ Template | Complex annuity formula |
| PRESENT-VALUE | ✅ Template | NPV calculation |

### PIC Clauses

```
PIC 9(5)V99    → 5 integer digits, 2 decimal places
PIC S9(7)V9(4) → Signed, 7 integer, 4 decimal
PIC 9(2)       → Integer only (no V = no decimals)
```

### Rounding Modes

| COBOL | Java | Mode |
|-------|------|------|
| `ROUNDED` | `RoundingMode.HALF_UP` | 0.5 rounds up |
| (none) | `RoundingMode.DOWN` | Truncation |

---

## LLM Providers

| Provider | Model | Setup |
|----------|-------|-------|
| **Mock** | Demo mode | No setup needed |
| **Ollama** | deepseek-coder-v2, qwen2.5-coder | `ollama serve` locally |
| **OpenAI** | gpt-4-turbo, gpt-4o | `OPENAI_API_KEY` env var |
| **Anthropic** | claude-3-5-sonnet | `ANTHROPIC_API_KEY` env var |

### Using Ollama (Recommended for Local)

```bash
# Install Ollama
curl -fsSL https://ollama.ai/install.sh | sh

# Pull model
ollama pull deepseek-coder-v2

# Translate with local LLM
verify-cbl translate -s legacy.cbl -o Modern.java --llm ollama
```

### Using OpenAI

```bash
export OPENAI_API_KEY=sk-...
verify-cbl translate -s legacy.cbl -o Modern.java --llm openai --model gpt-4-turbo
```

### Using Anthropic

```bash
export ANTHROPIC_API_KEY=sk-ant-...
verify-cbl translate -s legacy.cbl -o Modern.java --llm anthropic
```

---

## Configuration

### Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `OPENAI_API_KEY` | OpenAI API key | - |
| `ANTHROPIC_API_KEY` | Anthropic API key | - |
| `OLLAMA_HOST` | Ollama server URL | `http://localhost:11434` |

### YAML Configuration

```yaml
# config.yaml
engine:
  z3_timeout_ms: 2000
  fuzzing_iterations: 100000

agent:
  max_attempts: 5
  chained_drift_tolerance: 0.05
```

```python
from verify_cbl.config import MigrationConfig

config = MigrationConfig.from_yaml("config.yaml")
```

---

## Testing

```bash
# Run all tests (421 tests)
uv run pytest tests/ -v

# Run specific test file
uv run pytest tests/test_translator.py -v

# Run with coverage
uv run pytest --cov=src/verify_cbl --cov-report=html

# Run benchmarks
uv run python -m benchmarks.runner --quiet
```

### Industrial Test Cases

| Case | Scenario | Key Challenge |
|------|----------|---------------|
| case1 | Payroll Complex | Taxes, overtime, bonuses |
| case2 | Insurance Premium | Risk factors, compound interest |
| case3 | Loan Amortization | French amortization, APR |
| case4 | Chained Rounding | Multiple sequential rounds |
| case5 | Forex Settlement | Multi-currency spreads |
| case6 | Interest Calculation | ACT/365 daily interest |
| case7 | Tax Withholding | Nested IF-ELSE min/max |
| case8 | Multi-Currency FX | Bid/ask spread + commission |

---

## Docker Deployment

### Build and Run

```bash
# Build CLI image
docker build -t verify-cbl .

# Build API server image
docker build --target api -t verify-cbl-api .

# Run API server
docker run -p 8000:8000 verify-cbl-api

# Health check
curl http://localhost:8000/health
```

### Docker Compose

```bash
# Start API server
docker-compose up api

# Run batch processing
docker-compose --profile batch up verify-cbl

# With Ollama integration
docker-compose --profile ollama up api-with-ollama
```

### Volume Mounts for Batch Processing

```yaml
volumes:
  - ./input:/app/input:ro   # COBOL files to process
  - ./output:/app/output    # Generated Java files
```

---

## Benchmarks

42 benchmark cases covering realistic COBOL calculations:

| Category | Cases | Description |
|----------|-------|-------------|
| Simple Arithmetic | 6 | ADD, SUB, chain operations |
| Multiplication | 8 | VAT, interest, discount, commission |
| Division | 6 | Division by 3, 7, 11 (repeating decimals) |
| Complex | 10 | Payroll, insurance, amortization |
| Edge Cases | 12 | Rounding boundaries, precision limits |

Run benchmarks:
```bash
uv run python -m benchmarks.runner --quiet
# Expected: 42/42 PASS, 0 FAIL
```

---

## Use Cases

### Banking & Finance

- **Loan origination systems** - Verify interest and amortization calculations
- **Payment processing** - Ensure transaction amounts match exactly
- **FX trading platforms** - Validate currency conversion with spreads

### Insurance

- **Premium calculation** - Verify risk factor multiplication
- **Claims processing** - Ensure payout calculations are correct
- **Actuarial systems** - Validate complex financial models

### Enterprise Migration

- **Mainframe modernization** - Migrate COBOL with mathematical proof
- **Regulatory compliance** - Provide audit trail of verification
- **Risk reduction** - Eliminate penny drift before production

---

## Contributing

1. Fork the repository
2. Create a feature branch: `git checkout -b feature/my-feature`
3. Run tests: `uv run pytest tests/ -v`
4. Run linting: `uv run ruff check src/`
5. Submit a pull request

### Development Setup

```bash
# Clone and install dev dependencies
git clone https://github.com/yourusername/verify-cbl.git
cd verify-cbl
uv pip install -e ".[all,dev]"

# Run tests with coverage
uv run pytest --cov=src/verify_cbl --cov-report=term-missing
```

---

## License

MIT License

---

## Author

Alessandro Potenza (ap.alessandro.potenza@gmail.com)

---

## Links

- **Technical Documentation**: See [CLAUDE.md](CLAUDE.md) for detailed implementation details
- **Benchmarks**: `benchmarks/cases.py` - 42 test cases with expected results

---

**Built with Z3 SMT Solver, Python 3.12, and a commitment to mathematical correctness.**
