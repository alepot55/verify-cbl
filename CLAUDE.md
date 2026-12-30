# CLAUDE.md - verify-cbl

## Claude Code Skills

Usa queste skill quando lavori su questo progetto (invocale con `/skill-name`):

**Core Development:**
- `/python-pro` - Best practices Python, idiomi moderni
- `/python-patterns` - Pattern avanzati (decorators, metaclasses, protocols)
- `/clean-code` - Principi SOLID, naming, struttura
- `/code-refactoring-refactor-clean` - Refactoring sicuro con test

**AI Agent Development:**
- `/ai-agents-architect` - Architettura agenti AI, state machines
- `/agent-orchestration-multi-agent-optimize` - Ottimizzazione agenti
- `/prompt-engineer` - Ottimizzazione prompt per LLM
- `/llm-application-dev-ai-assistant` - Pattern LLM applications

**Architecture & Design:**
- `/software-architecture` - Design patterns, modularità
- `/architect-review` - Review architetturale approfondita
- `/error-handling-patterns` - Gestione errori robusta

**Testing & Quality:**
- `/testing-patterns` - Strategie di testing
- `/python-testing-patterns` - Pytest, fixtures, mocking
- `/tdd-workflows-tdd-cycle` - Test-Driven Development

**Workflow:**
- `/commit` - Commit con messaggi strutturati
- `/code-reviewer` - Code review approfondita

## Project Overview

**verify-cbl** checks that a COBOL calculation and its Java translation give the same amount on every value the fields can hold, and writes the Java line already proved. It reads both sides with the arithmetic they really have (PIC, dropped digits, `BigDecimal` scales, real `double`), then decides: chosen inputs, algebra, every input when they are few, Z3.

**What it does not do:** measure how often a language model translates correctly. The rules of IBM come from the manual and were never run on z/OS. The limits are in `README.md`: a change of behaviour changes that list too.

## The check: `src/verify_cbl/exact`

Everything that says "the same" goes through here: `check`, `check-method`, `verify-file`, `compare`, `batch`, the API, the MCP server, the agent and the translator.

| File | What it holds |
| --- | --- |
| `cobol.py`, `java.py` | Read the two sides and compute them into one tree (`terms.py`). What is not known raises `CobolUnread` or `JavaUnread`, never an answer |
| `algebra.py` | Ranges, supposed conditions, and the simplification that closes most proofs |
| `sweep.py`, `fast.py` | Every input at once with numpy, or one at a time |
| `prove.py` | `decide`: inputs first, then the proof, one case at a time |
| `check.py`, `program.py`, `write.py` | One statement, one paragraph, and the Java line for a statement |
| `oracle.py` | Runs the real `cobc` and `java` |

- **A proof that is false is the worst bug.** After a change in this folder: `python -m tests.random_lines cobol 1 2`, `java 1 2` and `proofs 1 2 3 4`. They compare with GnuCOBOL, with the JVM and with every input. Take new seeds.
- `Limits.more_tries` runs only when there is no proof. "Not decided" is an honest answer: do not turn it into "the same".
- `engine/` and `ir/` are the first version, on ranges given by hand, with exact arithmetic. No command uses them for an answer.
- No amount of money, rate of error or saving is ever estimated: the euro figures and the simulated demo were removed for that.

## Quick Commands

```bash
# Run tests
uv run pytest tests/ -v

# Run specific test file
uv run pytest tests/test_parser.py -v

# Run benchmarks: the 42 pairs, and the seeded faults (needs GnuCOBOL and a JDK)
uv run python -m benchmarks.runner
uv run python -m benchmarks.seeded

# Run demo (Streamlit)
uv run streamlit run demo/streamlit_app.py

# CLI verification
uv run verify-cbl check --cobol "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22." --java "double tax = amount * 0.22;"

# Start API server
uv run verify-cbl serve

# Translate COBOL file
uv run verify-cbl translate input.cbl output.java
```

## Streamlit Demo

Interactive web UI for COBOL→Java translation with visual verification reports.

Upload or paste a COBOL file, see the Java and what is proved. `verify-cbl demo-web` is the lighter page, at `/try` of the API.

## Directory Structure

```
verify-cbl/
├── src/verify_cbl/              # Main package
│   ├── __init__.py              # Public API exports
│   ├── cli.py                   # Typer CLI (15 commands)
│   ├── api.py                   # FastAPI REST server
│   ├── mcp.py                   # Model Context Protocol server
│   ├── config.py                # Configuration & DI
│   ├── translator/              # Full-file translation (modularized)
│   │   ├── __init__.py          # Package exports
│   │   ├── types.py             # VerificationLevel, TranslatedBlock, TranslationResult
│   │   ├── context.py           # NameMapper, TranslationContext
│   │   ├── code_generator.py    # JavaCodeGenerator
│   │   └── file_translator.py   # FileTranslator (main orchestrator)
│   ├── agent/                   # Neuro-symbolic migration agent
│   │   ├── __init__.py          # Package exports
│   │   ├── migration.py         # MigrationAgent
│   │   ├── errors.py            # ErrorCategory enum
│   │   ├── results.py           # TranslationResult, TranslationAttempt
│   │   ├── state.py             # AgentState enum
│   │   ├── diagnostics/         # Error diagnosis (Strategy pattern)
│   │   │   ├── base.py          # DiagnosticContext, DiagnosticStrategy
│   │   │   ├── strategies.py    # 7 error-specific diagnosers
│   │   │   └── diagnoser.py     # ErrorDiagnoser orchestrator
│   │   ├── pipeline/            # Translation pipeline
│   │   │   ├── context.py       # TranslationContext, PhaseResult
│   │   │   └── phases.py        # 6 pipeline phases
│   │   └── providers/           # LLM providers
│   │       ├── base.py          # BaseLLM abstract class
│   │       ├── mock.py          # MockLLM (testing)
│   │       ├── ollama.py        # OllamaLLM (local)
│   │       ├── openai.py        # OpenAILLM
│   │       └── anthropic.py     # AnthropicLLM
│   ├── exact/                   # The check (see above)
│   ├── engine/                  # First version, kept as a library
│   │   ├── symbolic.py          # Z3 SMT solver
│   │   ├── fuzzing.py           # Monte Carlo fuzzing
│   │   ├── hybrid.py            # Combined strategy
│   │   └── strategies.py        # Type-specific Z3 strategies
│   ├── ir/                      # Intermediate Representation
│   │   ├── expressions.py       # Expression tree nodes
│   │   ├── constraints.py       # Variable constraints
│   │   └── types.py             # Numeric types & rounding
│   ├── parsers/                 # Language parsers
│   │   ├── cobol.py             # COBOL COMPUTE parser
│   │   ├── java.py              # Java expression parser
│   │   ├── bigdecimal_simplifier.py  # BigDecimal cleanup
│   │   ├── statement_types.py   # StatementType, CobolStatement, CobolParagraph
│   │   └── procedure_parser.py  # StatementClassifier, ProcedureDivisionParser
│   ├── prompts/                 # LLM prompt templates
│   │   ├── loader.py            # PromptLoader class
│   │   └── templates/           # YAML templates
│   │       ├── system.yaml      # System prompt
│   │       ├── generation.yaml  # Initial translation prompts
│   │       └── correction.yaml  # Error correction prompts
│   ├── scanners/                # Static analysis
│   │   ├── data_division.py     # Extract COBOL variables
│   │   └── java_extractor.py    # Extract Java statements
│   ├── utils/                   # Shared utilities
│   │   ├── pic_utils.py         # PIC clause parsing
│   │   └── naming.py            # COBOL→Java name conversion
│   ├── reporting/               # Output & results
│   └── compare/                 # COBOL vs Java comparison
├── tests/                       # Test suite
│   ├── conftest.py              # Shared fixtures (engines, symbols)
│   ├── test_exact.py            # The check, against the compilers
│   ├── random_lines.py          # The random formulas it uses
│   ├── test_interfaces.py       # Commands, API, MCP, agent
│   ├── test_parser.py           # COBOL parser tests
│   ├── test_java_parser.py      # Java parser tests
│   ├── test_bigdecimal_simplifier.py  # Simplifier tests (40 tests)
│   ├── test_diagnostics.py      # Error diagnosis tests (41 tests)
│   ├── test_pipeline.py         # Pipeline tests (28 tests)
│   ├── test_prompts.py          # Prompt loader tests (34 tests)
│   ├── test_config.py           # Configuration tests (30 tests)
│   ├── test_cobol_samples.py    # Sample file tests
│   ├── test_scenarios.py        # Engine verification tests
│   ├── test_e2e_agent.py        # Agent E2E tests
│   ├── test_compare.py          # Compare module tests (matcher, reports)
│   ├── test_translator.py       # Translator module tests (60 tests)
│   ├── cobol_samples/           # 10 sample COBOL programs
│   └── industrial_cases/        # 8 complex real-world cases
├── demo/                        # Streamlit web demo
└── benchmarks/                  # Performance benchmarks
    ├── cases.py                 # 42 test cases
    ├── runner.py                # The 42 pairs
    └── seeded.py                # Seeded rounding faults, confirmed by the compilers
```

## Key Modules

### Engine Layer

| Module | Purpose |
|--------|---------|
| `SymbolicEngine` | Z3 SMT solver for formal proof |
| `FuzzingEngine` | Monte Carlo random testing |
| `HybridEngine` | Combines both with caching |

### IR (Intermediate Representation)

- **Expression nodes:** `Constant`, `Variable`, `BinaryOp`, `UnaryOp`, `RoundingOp`, `FunctionCall`
- **Operators:** ADD, SUB, MUL, DIV, MOD, POWER
- **Rounding modes:** HALF_UP (COBOL default), DOWN (Java default), FLOOR, CEILING

### Parsers

- **CobolComputeParser:** Parses `COMPUTE target [ROUNDED] = expression.`
- **JavaMathParser:** Parses Java arithmetic expressions with `**` exponentiation support
- **SymbolTable:** Stores variable definitions with PIC clause metadata
- **StatementClassifier:** Classifies COBOL statements by type (COMPUTE, ADD, IF, DISPLAY, etc.)
- **ProcedureDivisionParser:** Parses PROCEDURE DIVISION into paragraphs and statements
- **StatementType:** Enum for all COBOL statement types (COMPUTE, ADD, SUBTRACT, IF, PERFORM, etc.)
- **CobolStatement/CobolParagraph:** Data classes for parsed COBOL structures
- **FunctionCall:** IR node for COBOL intrinsic functions

### COBOL Intrinsic Functions

The parser supports COBOL intrinsic functions in COMPUTE statements:

```cobol
COMPUTE LOAN-AMOUNT = FUNCTION NUMVAL(LOAN-AMOUNT-IN).
COMPUTE PAYMENT = LOAN-AMOUNT * FUNCTION ANNUITY((INTEREST / 12) NO-OF-PERIODS).
COMPUTE ABS-VALUE = FUNCTION ABS(WS-DELTA).
```

**Supported Functions:**
- `NUMVAL(string)` - Convert alphanumeric to numeric (pass-through for verification)
- `NUMVAL-C(string)` - Convert currency string to numeric
- `ABS(value)` - Absolute value
- `INTEGER(value)` - Truncate to integer (floor)
- `ANNUITY(rate, periods)` - Annuity factor for loan calculations
- `PRESENT-VALUE(rate, values...)` - Present value of future cash flows

**Verification:**
- Simple functions (NUMVAL, ABS, INTEGER) are fully verified with Z3
- Complex functions (ANNUITY, PRESENT-VALUE) use uninterpreted functions in Z3, with fuzzing fallback

**Usage Example:**
```python
from verify_cbl.parsers import CobolComputeParser, SymbolTable

symbols = SymbolTable()
symbols.define('LOAN-AMOUNT-IN', '9(9)')
symbols.define('LOAN-AMOUNT', '9(7)V99')

parser = CobolComputeParser(symbols)
result = parser.parse('COMPUTE LOAN-AMOUNT = FUNCTION NUMVAL(LOAN-AMOUNT-IN).')

# result.expression contains FunctionCall node
print(result.expression)  # round(FUNCTION NUMVAL(Var(LOAN-AMOUNT-IN)), 2, down)
```

### COBOL Array Subscripts

The parser handles COBOL array subscripts in COMPUTE statements. Subscripts are skipped during parsing because the mathematical formula is the same regardless of which array element is accessed.

**Supported Syntax:**
```cobol
*> Target with subscript (with or without space before parenthesis)
COMPUTE VALUE-AMOUNT (COUNTER) = INPUT-1 * 2.
COMPUTE VALUE-AMOUNT(COUNTER) = INPUT-1 * 2.

*> Expression with subscripted variable
COMPUTE RESULT = BUFFER-ARRAY(INDEX) * 0.10.

*> ALL keyword for array operations
COMPUTE PAYMENT = FUNCTION PRESENT-VALUE(INTEREST VALUE-AMOUNT(ALL)).

*> Numeric subscripts
COMPUTE TOTAL = ARR-A(1) + ARR-B(2) + ARR-A(3).

*> Subscript with arithmetic expression
COMPUTE RESULT = DATA-ARRAY(I + 1) * 2.
```

**How It Works:**
- The parser's `_skip_subscript()` method skips content between `(` and `)` after identifiers
- This is called after parsing the target variable and after each identifier in expressions
- The base variable name (without subscript) is used for verification
- Z3/Fuzzer verifies the formula; array indexing is handled at runtime

**Example from IBM COBVALU:**
```cobol
*> Original COBOL with subscripts
COMPUTE VALUE-AMOUNT (COUNTER) = FUNCTION NUMVAL(INPUT-1).
COMPUTE PAYMENT = FUNCTION PRESENT-VALUE(INTEREST VALUE-AMOUNT(ALL)).
```

### Agent Package (`verify_cbl.agent`)

- **MigrationAgent:** Self-correcting LLM translator with multi-level validation
  - Default `max_attempts=5` for enterprise-grade reliability
  - A difference of one cent is a failure, whatever the names of the variables

  **Architecture (6 phases):**
  1. **PRE-VALIDATION**: Check inputs (COBOL statement, variables)
  2. **COBOL PARSING**: Parse to IR expression tree
  3. **GENERATION**: LLM generates Java code
  4. **SYNTAX VALIDATION**: Check Java structure before Z3
  5. **FORMAL VERIFICATION**: Z3/Fuzzer equivalence check
  6. **ERROR DIAGNOSIS**: Categorize errors for targeted correction

  **Error Categories:**
  - `SYNTAX_ERROR` - Java code doesn't parse
  - `VARIABLE_NOT_FOUND` - Unknown variable name
  - `WRONG_ROUNDING` - Wrong RoundingMode (HALF_UP vs DOWN)
  - `WRONG_SCALE` - Wrong decimal scale
  - `WRONG_OPERATOR` - Wrong arithmetic operation
  - `DOUBLE_USED` - Used double/float instead of BigDecimal
  - `MISSING_SETSCALE` - No setScale() call
  - `MISSING_OPERAND` - LLM omitted a variable from expression
  - `WRONG_VARIABLE` - LLM used variable not in COBOL or created intermediates
  - `CHAINED_CALCULATION` - Chained rounding with intermediate variables (only shapes the advice to the model)

  **LLM Prompting Strategy:**
  - Explicit variable name mappings (COBOL → Java)
  - Single-statement output requirement (no intermediate variables)
  - Category-specific fix instructions on retries
  - Examples for nested division patterns and exponentiation
  - Warnings against `.pow()` with BigDecimal and `.doubleValue()`
  - Division in the middle with 40 decimals and `RoundingMode.DOWN`

  **Auto-Corrections (Post-LLM Processing):**
  - `.pow(years)` → `.pow(years.intValue())` for integer exponents
  - `BigDecimal.ONE/ZERO/TEN` simplified for Z3 parsing
  - Final `setScale()` rounding mode extracted (ignores intermediate divisions)

  **PIC-Based Constraint Building:**
  - Integer variables (PIC 9(n)) constrained to integer values only
  - Decimal variables get proper min/max from PIC bounds
  - Prevents Z3 from testing with invalid COBOL values

- **LLM Providers** (`verify_cbl.agent.providers`):
  - `BaseLLM` - Abstract base with shared SYSTEM_PROMPT
  - `MockLLM` - Testing without API costs
  - `OllamaLLM` - Local models (DeepSeek, Qwen, CodeLlama)
  - `OpenAILLM` - the model has to be named
  - `AnthropicLLM` - the model has to be named

### Utilities (`verify_cbl.utils`)

- `extract_scale_from_pic()` - PIC 9(5)V99 → 2 decimals
- `cobol_to_java_name()` - WS-AMOUNT-DUE → amountDue
- `parse_cobol_vars_string()` - Parse "VAR:PIC, VAR2:PIC2"

### Error Diagnostics (`verify_cbl.agent.diagnostics`)

Strategy pattern for categorizing translation errors:

```python
from verify_cbl.agent.diagnostics import ErrorDiagnoser, DiagnosticContext

diagnoser = ErrorDiagnoser()
result = diagnoser.diagnose(
    java_code="BigDecimal tax = amount.multiply(rate);",
    cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
    verification_result=verification_result,
)
print(result.category)      # ErrorCategory.MISSING_SETSCALE
print(result.suggestions)   # ["Add .setScale(2, RoundingMode.HALF_UP)"]
```

Strategies (tried in order):
1. `ParseErrorDiagnoser` - Syntax/variable errors
2. `MissingOperandDiagnoser` - Variables in COBOL but not Java
3. `WrongVariableDiagnoser` - Variables in Java but not COBOL
4. `LargeDriftDiagnoser` - Large drift (wrong operator)
5. `ChainedCalculationDiagnoser` - Chained rounding issues
6. `SmallDriftDiagnoser` - Small drift (rounding issues)
7. `PennyDriftDiagnoser` - Fallback for any other drift

### Translation Pipeline (`verify_cbl.agent.pipeline`)

Phase-based translation with context:

```python
from verify_cbl.agent.pipeline import TranslationContext, PreValidationPhase, CobolParsingPhase

ctx = TranslationContext(
    cobol_statement="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
    cobol_vars="WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99",
)

# Execute phases
pre_validation = PreValidationPhase()
result = pre_validation.execute(ctx)
assert result.success
assert ctx.has_rounded is True  # Set by phase

cobol_parsing = CobolParsingPhase()
result = cobol_parsing.execute(ctx)
assert ctx.cobol_expr is not None  # Parsed expression
```

### Prompt Templates (`verify_cbl.prompts`)

YAML-based prompt management:

```python
from verify_cbl.prompts import PromptLoader

loader = PromptLoader()

# Get system prompt
system_prompt = loader.get_system_prompt()

# Render initial translation prompt
prompt = loader.render_initial_translation(
    cobol="COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
    var_mapping="WS-AMOUNT → amount, WS-TAX → tax",
    scale=2,
    has_rounded=True,
)

# Get error-specific fix instructions
from verify_cbl.agent.errors import ErrorCategory
fix = loader.get_fix_instruction(ErrorCategory.WRONG_ROUNDING, scale=2, has_rounded=True)
```

### Configuration (`verify_cbl.config`)

Centralized configuration with YAML/env support:

```python
from verify_cbl.config import MigrationConfig, EngineConfig, AgentConfig

# Default configuration
config = MigrationConfig()
print(config.engine.z3_timeout_ms)  # 2000
print(config.agent.max_attempts)     # 5

# Load from YAML
config = MigrationConfig.from_yaml("config.yaml")

# Load from environment
config = MigrationConfig.from_env()  # Uses VERIFY_CBL_* prefix

# Custom configuration
config = MigrationConfig(
    engine=EngineConfig(z3_timeout_ms=5000, fuzzing_iterations=200_000),
    agent=AgentConfig(max_attempts=10),
)
```

### Reading the two languages

`parsers/java_reader.py` (`read_java`) is the one way a line of Java gets in: every command, the API and the MCP server use it. It takes the last rounding of the line and raises `JavaParseError` on what the engine cannot follow, such as a rounding in the middle. `parsers/statement_finder.py` (`find_computes`) finds the `COMPUTE` statements of a file. An unread line must end in an error, never in an answer.

### BigDecimal Simplifier (`verify_cbl.parsers.bigdecimal_simplifier`)

Simplifies Java BigDecimal code for Z3 verification:

```python
from verify_cbl.parsers import BigDecimalSimplifier

simplifier = BigDecimalSimplifier()

result = simplifier.simplify(
    "amount.multiply(rate).setScale(2, RoundingMode.HALF_UP)"
)
print(result.simplified_code)  # "amount * rate"
print(result.rounding_mode)    # "HALF_UP"
print(result.scale)            # 2
```

### Translator Module (`verify_cbl.translator`)

Full-file COBOL to Java translator with hybrid verification. Modularized structure:

- **types.py**: `VerificationLevel`, `TranslatedBlock`, `TranslationResult`
- **context.py**: `NameMapper`, `TranslationContext` (uses `utils/naming.py`)
- **code_generator.py**: `JavaCodeGenerator` - generates Java class structure
- **file_translator.py**: `FileTranslator` - main orchestrator

```python
from verify_cbl.translator import FileTranslator
from verify_cbl.agent import OllamaLLM

translator = FileTranslator(llm=OllamaLLM())
result = translator.translate_file("legacy.cbl", "Modern.java")
print(f"Math verified: {result.statements_verified}/{result.statements_total}")
```

**Template-Based Verification:**
Java for COBOL intrinsic functions, without a model and without a check:

```python
# COBOL intrinsic functions take a fixed template:
# FUNCTION NUMVAL(X) → new BigDecimal(x.trim())
# FUNCTION ABS(X) → x.abs()
# FUNCTION INTEGER(X) → x.setScale(0, RoundingMode.DOWN)
# FUNCTION ANNUITY(R, N) → r.divide(BigDecimal.ONE.subtract(...))
# FUNCTION PRESENT-VALUE(R, V...) → complex NPV formula

# Template handlers are registered and matched by pattern:
result.verification_method = 'template'  # Not checked: counted as a line to review
```

**Nested IF-ELSE-IF Support:**
The translator handles complex nested conditional structures:

```cobol
*> Supported: Nested IF-ELSE-IF chains with COMPUTE in each branch
IF WS-VALUE < WS-MIN-THRESHOLD
    COMPUTE WS-RESULT = WS-MIN-THRESHOLD
ELSE
    IF WS-VALUE > WS-MAX-THRESHOLD
        COMPUTE WS-RESULT = WS-MAX-THRESHOLD
    ELSE
        COMPUTE WS-RESULT = WS-VALUE
    END-IF
END-IF.
```

Each branch's COMPUTE is individually Z3-verified for mathematical correctness.

**NameMapper** - deterministic COBOL→Java name conversion:
```python
from verify_cbl.translator import NameMapper

mapper = NameMapper()
mapper.add_variable("WS-GROSS-PAY")
print(mapper.to_java("WS-GROSS-PAY"))      # 'grossPay'
print(mapper.to_java_field("WS-GROSS-PAY")) # 'this.grossPay'
```

## Code Conventions

### COBOL Parsing

```python
# PIC clause scale extraction
# PIC 9(5)V99 → 2 decimal places
# PIC 9V999999 → 6 decimal places

# ROUNDED keyword → RoundingMode.HALF_UP
# No ROUNDED → RoundingMode.DOWN
```

### BigDecimal Translation

```java
// COBOL: COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.
// Java (correct):
BigDecimal tax = amount.multiply(new BigDecimal("0.22"))
    .setScale(2, RoundingMode.HALF_UP);

// Operator chaining (LEFT-TO-RIGHT like COBOL):
// A - B - C → A.subtract(B).subtract(C)  // CORRECT
// NOT: A.subtract(B.subtract(C))         // WRONG!

// EXPONENTIATION (compound interest, growth factors):
// COBOL: COMPUTE FACTOR ROUNDED = (1 + RATE) ** YEARS.
// Java (correct):
BigDecimal factor = BigDecimal.ONE.add(rate)
    .pow(years.intValue())  // years must be converted to int!
    .setScale(8, RoundingMode.HALF_UP);

// IMPORTANT: BigDecimal.pow() only accepts int, NOT BigDecimal!
// Wrong: rate.pow(years)           // Compile error
// Right: rate.pow(years.intValue()) // Works
```

### Variable Naming

```
COBOL: WS-AMOUNT-DUE → Java: amountDue
COBOL: WS-TAX-RATE → Java: taxRate
```

### Robust Variable Name Mapping

The system handles LLM-generated naming conventions at TWO levels:

**1. MigrationAgent (_generate_all_java_variations):**
Registers ALL possible Java naming variations in JavaSymbolTable:
```python
# WS-TASSO-EUR-USD generates 14+ variations:
# - tassoEurUsd (standard camelCase)
# - tassoEURUSD (uppercase acronyms - common LLM pattern)
# - wsTassoEurUsd (with prefix)
# - TASSO_EUR_USD (snake_case)
# - tasso_eur_usd (lowercase snake)
# etc.
```

**2. SymbolicEngine (_normalize_var_name, _camelcase_to_cobol):**
Flexible Z3 variable lookup for edge cases:
```python
# _camelcase_to_cobol() converts LLM names back to COBOL format:
# tassoEURUSD → WS-TASSO-EUR-USD
# wsAmountDue → WS-AMOUNT-DUE

# _normalize_var_name() generates all variations to try
# _lookup_z3_var() tries all variations for robust matching
```

### BigDecimal Method Chain Parsing (MigrationAgent)

The `_simplify_bigdecimal_calls()` method handles complex chained calls:

```python
# Handles chained calls correctly (left-to-right like COBOL):
# a.add(b).add(c).multiply(d) → ((a + b) + c) * d
# amount.subtract(fee).multiply(rate) → (amount - fee) * rate

# Handles exponentiation:
# base.pow(exp.intValue()) → base ** exp

# Handles BigDecimal constants:
# BigDecimal.ONE → 1
# BigDecimal.ZERO → 0
# BigDecimal.TEN → 10

# Removes setScale() for arithmetic comparison:
# a.setScale(2, RoundingMode.HALF_UP) → a

# Extracts arguments from .intValue():
# years.intValue() → years (for Z3 variable lookup)
```

## Testing

```bash
# All tests
uv run pytest tests/ -v

# Specific categories
uv run pytest tests/test_parser.py -v         # COBOL parsing
uv run pytest tests/test_java_parser.py -v    # Java parsing
uv run pytest tests/test_scenarios.py -v      # Verification scenarios
uv run pytest tests/test_cobol_samples.py -v  # Real COBOL samples
uv run pytest tests/test_e2e_agent.py -v      # E2E agent tests
uv run pytest tests/test_compare.py -v        # Compare module (matcher, reports)
uv run pytest tests/test_translator.py -v     # Translator module (53 tests)

# Run benchmarks
uv run python -m benchmarks.runner
uv run python -m benchmarks.seeded --json benchmarks/results/seeded.json
```

**Shared Fixtures (conftest.py):**
- `symbolic_engine` / `hybrid_engine` - Pre-configured engines
- `basic_symbols` / `financial_symbols` - Common symbol tables
- `amount_var` / `small_amount_var` - Test variables with constraints

**Industrial Test Cases:**
- `case1_payroll_complex.cbl` - Complex payroll with taxes
- `case2_insurance_premium.cbl` - Insurance calculations
- `case3_loan_amortization.cbl` - Loan calculations
- `case4_chained_rounding.cbl` - Multiple rounding operations
- `case5_forex_settlement.cbl` - Currency exchange with spreads
- `case6_interest_calculation.cbl` - Daily interest (ACT/365 convention)
- `case7_tax_withholding.cbl` - Nested IF-ELSE with min/max thresholds
- `case8_multi_currency.cbl` - FX conversion with bid/ask spread & commission

## Common Tasks

### Verify a COBOL/Java pair

```python
from verify_cbl import SymbolicEngine, Variable, NumericType, RangeConstraint
from decimal import Decimal

engine = SymbolicEngine()
amount = Variable(
    name="amount",
    type_=NumericType.DECIMAL,
    constraints=[RangeConstraint(min_value=Decimal("0.01"), max_value=Decimal("1000"))]
)

# Parse and verify expressions
result = engine.verify_equivalence(cobol_expr, java_expr, [amount])
print(result.is_equivalent)
```

### Translate with MigrationAgent

```python
from verify_cbl import MigrationAgent, MockLLM

agent = MigrationAgent(llm=MockLLM(), max_attempts=3)
result = agent.translate(
    "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.",
    "WS-TAX:9(5)V99, WS-AMOUNT:9(7)V99"
)
print(result.java_code)
```

### Parse COBOL file

```python
from verify_cbl import DataDivisionScanner, CobolComputeParser

scanner = DataDivisionScanner()
with open("program.cbl") as f:
    variables = scanner.scan(f.read())

parser = CobolComputeParser(symbol_table=scanner.symbol_table)
result = parser.parse("COMPUTE WS-TOTAL ROUNDED = WS-A + WS-B.")
```

## Key Implementation Details

### Scale Extraction from PIC Clauses

The scale (decimal places) must be extracted from the target variable's PIC clause:

```python
from verify_cbl.utils import extract_scale_from_pic

# PIC 9(5)V99 → scale = 2
# PIC 9V999999 → scale = 6
scale = extract_scale_from_pic("9(5)V99")  # Returns 2
```

### PIC-Based Z3 Constraint Building

The MigrationAgent builds proper constraints from PIC clauses for Z3 verification:

```python
# Integer variables (PIC 9(n) without V):
# PIC 9(2) → min=1, max=99, decimal_places=0
# Z3 will ONLY test with integer values 1-99

# Decimal variables (PIC 9(n)V99):
# PIC 9(5)V99 → min=0.01, max=99999.99, decimal_places=2
# Z3 will test with valid COBOL decimal values

# This prevents false negatives like:
# Z3 testing WS-NUM-BENE (PIC 9(2)) with 0.3344... (invalid for integers)
```

### Java Parsing Simplification

BigDecimal method chains are simplified to arithmetic for Z3:

```python
# _simplify_bigdecimal_calls() converts:
# amount.multiply(rate) → amount * rate
# amount.add(tax) → amount + tax
# base.pow(exp.intValue()) → base ** exp
```

### Rounding Mode Detection

The rounding mode is extracted from the **FINAL** `setScale()` call:

```java
// This code has BOTH HALF_UP and DOWN:
amount.divide(count, 40, RoundingMode.DOWN)  // the digits GnuCOBOL keeps
      .setScale(2, RoundingMode.DOWN);          // FINAL rounding

// The agent detects DOWN as the final mode (correct for no ROUNDED)
// A division in the middle that rounds, or keeps 20 decimals, can move the last cent: use 40, DOWN
```

**CRITICAL**: The final `setScale()` determines COBOL equivalence:
- `ROUNDED` keyword → final `setScale(..., RoundingMode.HALF_UP)`
- No `ROUNDED` → final `setScale(..., RoundingMode.DOWN)` (truncation)

### Verification Result Fields

```python
@dataclass
class VerificationResult:
    is_equivalent: bool
    is_unknown: bool
    counter_example: CounterExample | None
    severity: Severity  # CRITICAL/WARNING/INFO
    method: VerificationMethod  # FORMAL/FUZZING/HYBRID
    verification_time_ms: float
```

## Error Handling

- **Parse errors:** Raise `CobolParseError` or `JavaParseError` with line/column
- **No proof:** the answer is unknown, never equal
- **Counter-example found:** Returns `VerificationResult` with drift details
- **Agent failure:** Returns `TranslationResult` with `error_message` field

## Dependencies

```toml
z3-solver>=4.12.0      # Core SMT solver
pydantic>=2.0.0        # Data validation
typer>=0.12.0          # CLI
rich>=13.0.0           # Terminal output

# Optional
openai, anthropic      # The two hosted models
fastapi>=0.109.0       # REST API
streamlit>=1.32.0      # Web demo
```

## Development Tips

1. **Always use BigDecimal** for financial calculations, never `double`/`float`
2. **ROUNDED keyword** in COBOL → `RoundingMode.HALF_UP` in Java
3. **No ROUNDED keyword** in COBOL → `RoundingMode.DOWN` in Java (truncation)
4. **Left-to-right evaluation:** `A - B - C` = `A.subtract(B).subtract(C)`
5. **Scale from PIC clause:** Extract decimal places from target variable
6. **Exponentiation:** Use `.pow(var.intValue())` for COBOL `**` operator
7. **Final setScale matters:** A division in the middle is `divide(x, 40, RoundingMode.DOWN)`: with `20, HALF_UP` some inputs are a cent off
8. **Integer PIC constraints:** PIC 9(n) without V = integer values only
9. **Verify before commit:** Run `uv run pytest tests/ -v`
10. **Test industrial cases:** Complex real-world scenarios in `tests/industrial_cases/`
11. **Use HybridEngine for tests** involving division or complex rounding (Z3 may timeout)
12. **LLM prompts are explicit** about RoundingMode - see `_build_prompt()` in migration.py

```python
# For tests that may timeout with Z3:
from verify_cbl.engine import HybridConfig, HybridEngine

config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=50_000)
engine = HybridEngine(config)  # Falls back to fuzzer if Z3 times out
```
