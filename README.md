# verify-cbl

verify-cbl compares a COBOL calculation with its Java translation and looks for an amount on which the two results differ, even by one cent.

<p><picture>
  <source media="(min-width: 1100px) and (prefers-color-scheme: dark)" srcset=".github/readme/amounts-wide-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/amounts-narrow-dark.svg">
  <source media="(min-width: 1100px)" srcset=".github/readme/amounts-wide-light.svg">
  <img src=".github/readme/amounts-narrow-light.svg" width="100%" alt="63.12 times 0.22 is 13.8864. COBOL rounds it to 13.89, a Java translation that truncates gives 13.88. Below, 10,000 small squares, one for each amount from 0.01 to 100.00: on 5,000 of them, in green, the two results are a cent apart.">
</picture></p>

A tax of 22 percent on every amount from 0.01 to 100.00, one square each. COBOL's `ROUNDED` takes the nearest cent, and a translation that truncates drops what is left. The box marks 63.12.

## Try it

```bash
pip install git+https://github.com/alepot55/verify-cbl
verify-cbl check \
  --cobol "COMPUTE TAX ROUNDED = AMOUNT * 0.22." \
  --cobol-vars "AMOUNT:9(5)V99,TAX:9(5)V99" \
  --java "double tax = amount * 0.22;" \
  --java-vars amount:60:70
```

It needs Python 3.12 or later. The last lines:

```
 Counter-example inputs:
   AMOUNT                 68.53

 COBOL result             15.08
 Java result              15.07
 Difference               0.01 (1 cents)
```

`9(5)V99` is COBOL for five digits and two decimals. The tool assumes that the Java result is then cut to two decimals: `--java-rounding` changes that.

Z3, a solver for equations and logic, searches the amounts from 60.00 to 70.00. It returns one on which the two differ, or proves that there is none. Another version of Z3 can return another amount.

From 0.01 to 100.00 Z3 runs out of its 10 seconds on this statement, because rounding makes the equation hard. With `--hybrid --discrete` in place of `--java-vars`, the tool stops Z3 after 2 seconds and tries up to 100,000 random amounts.

There is a [video](https://youtu.be/2Tv3cGaI6PM) of the tool at work.

## The 42 test pairs

<p><picture>
  <source media="(min-width: 1100px) and (prefers-color-scheme: dark)" srcset=".github/readme/pairs-wide-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/pairs-narrow-dark.svg">
  <source media="(min-width: 1100px)" srcset=".github/readme/pairs-wide-light.svg">
  <img src=".github/readme/pairs-narrow-light.svg" width="100%" alt="42 test pairs, one square each, in two runs. Z3 alone, with 5 seconds for each pair, shows that 14 differ, proves 6 equal and runs out of time on 22. With 2 seconds of Z3 and then random inputs, Z3 settles 19 and the random inputs 23.">
</picture></p>

Two [recorded runs](benchmarks/results) on 42 pairs of formulas written for this purpose, with inputs from 0.01 to 100. In 37 pairs the second formula is the first one, truncated. The other 5 have no `ROUNDED` and are compared with themselves. The second run gave the expected answer on all 42: 30 differ, 12 are equal.

Z3 proved 6 of the 12 equal pairs, and 5 of those are the ones compared with themselves. The other 6 rest on random inputs, which is weaker than a proof. No Java written by a person or by a language model is among the pairs.

The split changes with the machine and the version of Z3. In December 2026 Z3 5.5.0 alone settled 21. To repeat both runs, about two and a half minutes:

```bash
git clone https://github.com/alepot55/verify-cbl
cd verify-cbl
pip install -e .
python -m benchmarks.runner --compare --quiet
```

## Translate with a language model

From the same clone:

```bash
verify-cbl translate \
  -s tests/industrial_cases/case1_payroll_complex.cbl \
  -o Payroll.java --audit audit.json --llm ollama
```

The model writes one line of Java for each calculation, with `BigDecimal`, the exact decimal type of Java. If the check fails, the model is told why and tries again, three times in all. After that the line stays in the Java under `LLM output NOT verified`, and the command exits with 0 all the same. **How often a model gets it right was never measured.**

| `--llm` | What it needs |
| --- | --- |
| left out | A fixed rule takes the place of the model. Enough to see the steps |
| `ollama` | `ollama serve`, and `ollama pull deepseek-coder-v2` or another `--model` |
| `openai` | `pip install openai`, `OPENAI_API_KEY`, and a `--model` that accepts `temperature` and `max_tokens` |
| `anthropic` | `pip install anthropic`, `ANTHROPIC_API_KEY`, and a `--model`, such as `claude-haiku-4-5-20251001` |

`openai` and `anthropic` send the COBOL statements to that service. Their default models have been retired, so name one.

## Limits

These hold for version 0.1.0.

- **"Formal Proof" can be a random search.** Every answer carries that label, in the audit file too. Only `check` without `--hybrid` always means Z3, and it prints TIMEOUT when Z3 has no answer.
- **Java arithmetic is taken as exact, then truncated to 2 decimals.** `--java-rounding half_up` assumes rounding. The errors of a real `double` are not seen: `Math.round(amount * 0.22 * 100.0) / 100.0` is proved equal from 70 to 80, but for 73.25 Java gives 16.11 and COBOL 16.12.
- **`BigDecimal` calls are read by `translate` only.** `check`, `verify-file` and `compare` ignore them without a warning, and report a correct line as different.
- **`translate` looks at the last rounding only.** `total.divide(new BigDecimal("3")).setScale(2, RoundingMode.HALF_UP)` is marked VERIFIED, and throws an exception when it runs with a total of 1.00.
- **`translate` lets some differences below 5 cents pass** and marks the line VERIFIED. It does so for names it takes for intermediate results, such as `WS-TEMP-1`, and for formulas with three or more `WS-` variables and at least two `*` or `/`, such as `WS-AMOUNT * WS-RATE * WS-DAYS / 365`.
- **`translate` reads only simple `IF` blocks.** With a `COMPUTE` inside, the Java compiles only if the condition is one `>` or `<` between two variables and each branch is a single `COMPUTE`.
- **`translate` drops a `MOVE` inside a `PERFORM VARYING` loop with a calculation.** This assignment becomes a comment, so the Java compiles and does something else.
- **`batch` and `compare` cut a statement at its first period.** They read `AMOUNT * 0.22.` as `AMOUNT * 0.`, and `batch` then finds no difference. Use `check`, or `verify-file` with a comment in the Java.

## Reference

<details>
<summary>Every command</summary>
<br>

| Command | What it does |
| --- | --- |
| `check` | Compares one `COMPUTE` with one line of Java. Exits with 0 only if they are equal |
| `verify-file --cobol a.cbl --java A.java` | Compares each Java line that follows a comment `// @VERIFY-COBOL: COMPUTE ... .` with that statement. Random inputs after 2 seconds. Add `--discrete` |
| `translate -s a.cbl -o A.java` | Translates a file. `--audit f.json` saves each statement with its Java and whether the check passed. In an `IF` or a loop only this file and the terminal say that a line failed |
| `auto-translate "COMPUTE ... ."` | Translates one statement and prints every attempt. `--llm` is `mock` or `ollama` |
| `scan a.cbl` | Lists the numeric variables of a file, ready for `--cobol-vars` |
| `compare --cobol a.cbl --java A.java` | Matches the statements by name. It skips a `COMPUTE` that takes more than one line |
| `batch a.cbl -o r.json` | Compares each statement with its own truncated copy. It reads no Java |
| `demo`, `info` | Three examples in the terminal, and a list of features |
| `demo-web`, `demo-streamlit` | A web page and a Streamlit app, from a clone only. The second needs the extra `demo` |
| `serve`, `mcp-server` | See below |

`compare` and `batch` also print a yearly cost in euros. It is the difference in the examples found times an assumed million transactions, or `--transactions`, not a measurement.

| Option of `check` | What it does |
| --- | --- |
| `--cobol-vars` | `NAME:PIC`, separated by commas |
| `--java-vars` | `name:min:max`, with two decimals. Without it every variable goes from 0.01 to 100.00, whatever its PIC |
| `--discrete` | Keeps to the decimals of the PIC. Without it, and without `--java-vars`, an answer can be 40.159 |
| `--timeout` | Milliseconds for Z3, 10000 by default |
| `--hybrid`, `--fuzzing-iterations` | 2 seconds of Z3 at most, then random inputs, 100,000 by default |
| `--java-rounding`, `--scale` | `down` by default, `half_up`, `floor`, `ceil` or `none`, at 2 decimals |
| `--debug` | Prints the formulas given to Z3. Not with `--hybrid` |
| `--precise` | Should model a `double`. It stops with an error |

In Java `check` reads `+ - * /`, brackets and `Math.round`, `floor` and `ceil`. A variable has its COBOL name, in capitals or small letters. `verify-file` and `compare` also read `grossPay` for `WS-GROSS-PAY`.

</details>

<details>
<summary>The COBOL it reads</summary>
<br>

| Statement | In `translate` |
| --- | --- |
| `COMPUTE`, `ADD`, `SUBTRACT`, `MULTIPLY`, `DIVIDE` | Checked |
| `IF` and `PERFORM VARYING` around a `COMPUTE` | The `COMPUTE` is checked, the condition is not. See the limits above |
| `FUNCTION NUMVAL`, `ANNUITY`, `PRESENT-VALUE` | Written from a template, marked VERIFIED without a check |
| `MOVE`, `DISPLAY` and the rest | Not checked |

| COBOL | Meaning |
| --- | --- |
| `9(5)V99` | 5 digits and 2 decimals |
| `S9(7)V9(4)` | With a sign, 7 digits and 4 decimals |
| `ROUNDED` | Nearest value, half away from zero: `RoundingMode.HALF_UP` |
| no `ROUNDED` | Truncated: `RoundingMode.DOWN` |

`translate` takes the range of each variable from its PIC. It does not rename a variable whose name is a Java keyword: `WS-FINAL` gives a class that does not compile.

</details>

<details>
<summary>From Python</summary>
<br>

```python
from decimal import Decimal

from verify_cbl import CobolComputeParser, NumericType, RangeConstraint
from verify_cbl import RoundingMode, RoundingOp, SymbolTable, Variable
from verify_cbl.engine import HybridEngine

symbols = SymbolTable()
symbols.define("AMOUNT", "9(5)V99")
symbols.define("TAX", "9(5)V99")
parser = CobolComputeParser(symbols)
cobol = parser.parse("COMPUTE TAX ROUNDED = AMOUNT * 0.22.").expression
java = RoundingOp(operand=cobol.operand, scale=2, mode=RoundingMode.DOWN)

cents = RangeConstraint(
    min_value=Decimal("0.01"), max_value=Decimal("100.00"), decimal_places=2
)
amount = Variable(name="AMOUNT", type_=NumericType.DECIMAL, constraints=[cents])

engine = HybridEngine()
result = engine.verify_equivalence(cobol, java, [amount])
print(result.is_equivalent, result.counter_example)
print("sampled" if engine.stats["fuzzing_fallback"] else "settled by Z3")
```

`SymbolicEngine(timeout_ms=5000)` uses Z3 alone. Read `result.is_unknown` first: when Z3 runs out of time `is_equivalent` is false and there is no example.

`MigrationAgent(llm=...)` translates one statement and `FileTranslator(llm=...)` a file. The models are `OllamaLLM`, `OpenAILLM` and `AnthropicLLM` in `verify_cbl.agent`.

</details>

<details>
<summary>REST API and MCP server</summary>
<br>

```bash
pip install -e ".[api]"
verify-cbl serve --host 127.0.0.1
# in another terminal
curl -X POST http://127.0.0.1:8000/check \
  -H "Content-Type: application/json" \
  -d '{"cobol": "COMPUTE TAX ROUNDED = AMOUNT * 0.22.",
       "cobol_vars": "AMOUNT:9(5)V99,TAX:9(5)V99",
       "java": "amount * 0.22"}'
```

`GET /health`, and `POST` on `/check`, `/translate`, `/compare` and `/batch`, described at `/docs`. Without `--host` it listens on every network interface, and it asks for no password.

`verify-cbl mcp-server` offers `verify_cobol_java`, `translate_cobol_statement` and `analyze_cobol_file` to an MCP client. It works with `pip install "mcp==1.26.0"` and stops at the start with 2.4.

</details>

<details>
<summary>Work on the code</summary>
<br>

```bash
pip install -e ".[all,dev]"
pytest
```

This runs 421 tests in about two minutes. One fails, `test_scan_cobol_payroll`: it looks for the Italian names that the sample had before. Four are skipped, three of them because they need an OpenAI or Anthropic key.

`src/verify_cbl/engine` holds Z3 and the random search, `parsers` the two languages, `agent` the loop with the model, `translator` the files. `demo` has the web pages, `tests/cobol_samples` and `tests/industrial_cases` 18 COBOL programs. The Dockerfile does not build at present: it copies a folder, `examples`, that is not in the repository.

[draw.py](.github/readme/draw.py) draws both figures.

</details>

[MIT licence](LICENSE). Written by [Alessandro Potenza](https://alepot55.github.io/alepot55/projects/verify-cbl/).
