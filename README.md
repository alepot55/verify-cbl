# verify-cbl

Formal verification engine for COBOL to Java migration. Detects **penny drift** using Z3 SMT solver.

## Overview

verify-cbl is a neuro-symbolic tool that combines LLM-powered code translation with formal verification to ensure COBOL-to-Java migrations preserve exact numeric semantics.

**Key Features:**
- Z3 SMT solver for mathematical proof of equivalence
- Penny drift detection (rounding differences between HALF_UP and truncation)
- HybridEngine with fuzzing fallback for complex cases
- **100% accuracy** on benchmark suite (42 test cases)
- Batch processing with JSON, CSV, and PDF reports
- Business impact calculator (estimated annual EUR risk)
- Docker support for on-premise deployment
- Git pre-commit hooks for CI/CD integration

## Installation

```bash
# Clone and setup
git clone <repository-url>
cd verify-cbl

# Install with uv (recommended)
uv sync

# Or with pip
pip install -e .

# With agent support (LiteLLM)
pip install -e ".[agent]"

# Development dependencies
pip install -e ".[dev]"
```

## Quick Start

### CLI Usage

```bash
# Batch verify a COBOL file (JSON output)
verify-cbl batch payroll.cbl -o report.json

# Generate PDF report with business impact
verify-cbl batch payroll.cbl -o report.pdf -f pdf --transactions 5000000

# Verify a COBOL file against Java translation
verify-cbl verify payroll.cbl Payroll.java

# Parse COBOL COMPUTE statement
verify-cbl parse "COMPUTE WS-TOTAL ROUNDED = WS-PRICE * WS-QTY."
```

### Docker Usage

```bash
# Build image
docker build -t verify-cbl .

# Run batch verification
docker run -v $(pwd)/input:/app/input -v $(pwd)/output:/app/output \
    verify-cbl batch /app/input/payroll.cbl -o /app/output/report.json
```

### Python API

```python
from verify_cbl import (
    SymbolicEngine,
    Variable,
    NumericType,
    RangeConstraint,
    RoundingMode,
)
from verify_cbl.parsers import CobolComputeParser, SymbolTable
from verify_cbl.ir import RoundingOp

# Define symbols
symbols = SymbolTable()
symbols.define("WS-PRICE", "9(5)V99")
symbols.define("WS-QTY", "9(3)")
symbols.define("WS-TOTAL", "9(7)V99")

# Parse COBOL
parser = CobolComputeParser(symbols)
result = parser.parse("COMPUTE WS-TOTAL ROUNDED = WS-PRICE * WS-QTY.")
cobol_expr = result.expression

# Create Java expression with different rounding
java_expr = RoundingOp(
    operand=cobol_expr.operand,
    scale=cobol_expr.scale,
    mode=RoundingMode.DOWN,  # Java truncation
)

# Define variable constraints
variables = [
    Variable(
        name="WS-PRICE",
        type_=NumericType.DECIMAL,
        constraints=(RangeConstraint(min_value=0, max_value=1000, decimal_places=2),),
    ),
    Variable(
        name="WS-QTY",
        type_=NumericType.DECIMAL,
        constraints=(RangeConstraint(min_value=1, max_value=100, decimal_places=0),),
    ),
]

# Verify equivalence
engine = SymbolicEngine(timeout_ms=5000)
result = engine.verify_equivalence(cobol_expr, java_expr, variables)

if result.is_equivalent:
    print("Expressions are equivalent")
else:
    print(f"Drift detected: {result.counter_example}")
```

### HybridEngine (Recommended)

```python
from verify_cbl.engine import HybridEngine, HybridConfig
from decimal import Decimal

# Configure hybrid engine
config = HybridConfig(
    z3_timeout_ms=2000,        # Z3 timeout before fuzzing fallback
    fuzzing_iterations=50000,   # Monte Carlo iterations
    cache_enabled=True,         # Cache results
)

engine = HybridEngine(config)
result = engine.verify_equivalence(cobol_expr, java_expr, variables)
```

## Architecture

```
verify-cbl/
├── src/verify_cbl/
│   ├── __init__.py         # Public API exports
│   ├── cli.py              # Typer CLI application
│   ├── agent.py            # LLM-powered translation agent
│   ├── translator.py       # Code translation logic
│   ├── engine/
│   │   ├── symbolic.py     # Z3 SMT engine
│   │   ├── fuzzing.py      # Monte Carlo fuzzing
│   │   ├── hybrid.py       # Combined Z3 + fuzzing
│   │   └── strategies.py   # Type handling strategies
│   ├── ir/
│   │   ├── expressions.py  # AST node definitions
│   │   ├── constraints.py  # Variable constraints
│   │   └── types.py        # Numeric type definitions
│   ├── parsers/
│   │   ├── cobol.py        # COBOL COMPUTE parser
│   │   └── java.py         # Java expression parser
│   ├── scanners/
│   │   └── data_division.py # COBOL DATA DIVISION scanner
│   └── reporting/
│       ├── results.py      # Verification results
│       └── audit.py        # Audit trail generation
├── benchmarks/             # Performance benchmarks
├── tests/                  # Test suite
└── examples/               # Usage examples
```

## How It Works

### Penny Drift Detection

COBOL uses `ROUNDED` with HALF_UP rounding:
```cobol
COMPUTE WS-TOTAL ROUNDED = WS-PRICE * 1.22.
```

Java typically truncates (rounds toward zero):
```java
double total = price * 1.22;  // Truncation
```

For `WS-PRICE = 10.005`:
- COBOL: `10.005 * 1.22 = 12.2061` -> rounds to `12.21`
- Java: `10.005 * 1.22 = 12.2061` -> truncates to `12.20`
- **Penny drift: 0.01**

### Verification Flow

1. **Parse** COBOL COMPUTE statement to IR
2. **Create** Java equivalent with different rounding
3. **Encode** both expressions as Z3 constraints
4. **Query** Z3: "Is there any input where outputs differ?"
5. **Return** proof of equivalence or counter-example

## Benchmark Results

| Metric | Value |
|--------|-------|
| Test Cases | 42 |
| Accuracy | **100%** |
| Recall | 100% |
| Timeouts | 0 (with HybridEngine) |
| Avg Time | ~1.2s |

See [benchmarks/README.md](benchmarks/README.md) for details.

## Development

```bash
# Run tests
pytest

# Type checking
mypy src/verify_cbl

# Linting
ruff check src/verify_cbl

# Format code
ruff format src/verify_cbl
```

## License

MIT

## Author

Alessandro Potenza (ap.alessandro.potenza@gmail.com)
