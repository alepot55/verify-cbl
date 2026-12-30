# verify-cbl

verify-cbl checks that a COBOL calculation and its Java translation give the same amount. It either proves it for every value the fields can hold, or shows an input where they differ, even by one cent. It can also write the Java line, already proved.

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
verify-cbl check --fix \
  --cobol "COMPUTE TAX ROUNDED = AMOUNT * 0.22." \
  --cobol-vars "AMOUNT:9(5)V99,TAX:9(5)V99" \
  --java "double tax = Math.round(amount * 0.22 * 100.0) / 100.0;"
```

It needs Python 3.12 or later. `9(5)V99` is COBOL for five digits and two decimals. The Java looks right, and on most amounts it is. The answer:

```
 AMOUNT        5.75
 COBOL result  1.27
 Java result   1.26
 Difference    0.01

This line is proved the same:
BigDecimal tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);
```

5.75 times 0.22 is 1.265. A `double` holds a number a little below that, so it rounds down.

`verify-cbl write "COMPUTE ... ."` goes straight to the proved line, and `verify-cbl demo` shows four examples. `verify-cbl demo-web` opens a page to paste the two sides in, with the extra `api`.

A whole paragraph is compared with a method, through its `IF` and its steps. From a clone:

```bash
verify-cbl check-method --cobol demo/taxes.cbl --java demo/Taxes.java --method calculateTax
```

## What a test does not see

<p><picture>
  <source media="(min-width: 1100px) and (prefers-color-scheme: dark)" srcset=".github/readme/faults-wide-dark.svg">
  <source media="(prefers-color-scheme: dark)" srcset=".github/readme/faults-narrow-dark.svg">
  <source media="(min-width: 1100px)" srcset=".github/readme/faults-wide-light.svg">
  <img src=".github/readme/faults-narrow-light.svg" width="100%" alt="465 wrong lines of Java, one square each. 10,000 random inputs find 340 of them. The other 125, in green, are found by verify-cbl only.">
</picture></p>

Each square is a line of Java that gives a wrong amount for some input. They were made from 156 COBOL formulas, by changing one thing in a correct line: another rounding, a `double`, fewer digits in a division. 10,000 random inputs miss 125 of the 465 in the figure.

| Of 821 changed lines | |
| --- | --- |
| Give a different amount for some input | 481, each one run on GnuCOBOL and on a JVM to confirm it |
| Still give the same amount on every input | 302, proved |
| Not decided | 38 |

The figure leaves out 16 wrong lines with a power, where random inputs were not tried. The changes were made by a script: how often a person or a model makes them was not measured. To repeat it, with GnuCOBOL and a JDK installed, in about two minutes: `python -m benchmarks.seeded`.

## How it decides

It reads both sides with the arithmetic they really have: the digits that COBOL keeps in the middle of a formula and the ones it drops when a result is too long for its field, `BigDecimal` with its scales, `double` bit by bit. Then, in this order:

1. It tries about 10,000 inputs, chosen among short numbers, limits of the fields and random ones.
2. It looks for a proof by algebra, or by trying every input when they are few enough.
3. It asks Z3, a solver for equations and logic.

`check` says that the two are the same only after a proof. If it finds none it says NOT DECIDED, and exits with 1.

The tests write random formulas and compare the two readers with GnuCOBOL and with a JVM, and each proof with every input. On [42 pairs of formulas](benchmarks/cases.py) written for this purpose it finds the 30 that differ and proves the 12 that are equal, in under a second.

## Translate with a language model

From the same clone:

```bash
verify-cbl translate \
  -s tests/industrial_cases/case1_payroll_complex.cbl \
  -o Payroll.java --audit audit.json --llm ollama
```

The model writes one line of Java for each calculation, with `BigDecimal`, the exact decimal type of Java. If the check fails, the model is told why and tries again, three times in all. After that the line stays in the Java under `LLM output NOT verified`, the terminal lists it, and the command exits with 1. **How often a model gets it right was never measured.**

| `--llm` | What it needs |
| --- | --- |
| left out | No model: fixed rules write each line, and the check proves it |
| `ollama` | `ollama serve`, and `ollama pull deepseek-coder-v2` or another `--model` |
| `openai` | `pip install openai`, `OPENAI_API_KEY`, and a `--model` that accepts `temperature` and `max_tokens` |
| `anthropic` | `pip install anthropic`, `ANTHROPIC_API_KEY`, and a `--model`, such as `claude-haiku-4-5-20251001` |

`openai` and `anthropic` send the COBOL statements to that service. They have no default model.

## Limits

- **The rules of IBM come from the manual.** `--dialect ibm` follows the Enterprise COBOL 6.4 Programming Guide. It was never compared with a mainframe. The default follows GnuCOBOL 3, and was compared with it.
- **It reads arithmetic, not programs.** Files, tables that change, `PERFORM UNTIL` with an unknown number of turns and calls to other programs are not read. The command then stops with an error, and gives no answer.
- **A result too long for its field counts as a difference**, because COBOL drops its first digits. `--assume-fits` leaves those inputs out.
- **`**` and `FUNCTION` are read with the rules of GnuCOBOL only.**
- **`translate` checks each calculation, not the whole file.** It reads simple `IF` blocks, and in a `PERFORM VARYING` loop only calculations and `MOVE`. Any other statement becomes a `TODO` comment, and the command exits with 1.

## Reference

<details>
<summary>Every command</summary>
<br>

| Command | What it does |
| --- | --- |
| `check` | Compares a statement with a line of Java |
| `write "COMPUTE ... ."` | Writes the line of Java, and prints it only if it is proved |
| `check-method` | Compares a paragraph with a method. `--paragraph` and `--result` name the paragraph and the field |
| `verify-file --cobol a.cbl --java A.java` | Compares each Java line that follows a comment `// @VERIFY-COBOL: COMPUTE ... .` with that statement |
| `compare --cobol a.cbl --java A.java` | Matches the statements of two files by name, and compares them |
| `batch a.cbl -o r.json` | Reads COBOL alone. For each statement: whether rounding matters, whether the result can be too long, whether IBM and GnuCOBOL differ, and a proved line of Java |
| `translate -s a.cbl -o A.java` | Translates a file. `--audit f.json` saves each statement with its Java and whether the check passed |
| `auto-translate "COMPUTE ... ."` | Translates one statement and prints every attempt |
| `scan a.cbl` | Lists the numeric variables of a file, ready for `--cobol-vars` |
| `demo`, `info` | Examples in the terminal, and what this version reads |
| `demo-web`, `demo-streamlit` | A web page, and a Streamlit app from a clone. They need the extras `api` and `demo` |
| `serve`, `mcp-server` | See below |

`check` and `check-method` exit with 0 only after a proof. `translate` exits with 0 if no calculation is wrong or left unread, and says which ones are not proved.

| Option of `check` | What it does |
| --- | --- |
| `--cobol-vars` | `NAME:PIC`, separated by commas |
| `--java-vars` | `name:min:max`, for a variable with fewer values than its PIC allows |
| `--dialect` | `gnucobol`, `ibm` for `ARITH(COMPAT)`, or `ibm-extend` |
| `--assume-fits` | Leaves out the inputs where the result is too long for its field |
| `--fix` | When they differ, prints a proved line |
| `--java-rounding`, `--scale` | For a line that does not round, what the program does to it later. `none` by default |

A variable has its COBOL name or the Java form of it: `grossPay` for `WS-GROSS-PAY`.

</details>

<details>
<summary>The COBOL it reads</summary>
<br>

| Statement | In `translate` |
| --- | --- |
| `COMPUTE`, `ADD`, `SUBTRACT`, `MULTIPLY`, `DIVIDE` | Checked |
| `IF` and `PERFORM VARYING` around a `COMPUTE` | The `COMPUTE` is checked, the condition is not. See the limits above |
| `FUNCTION NUMVAL`, `ANNUITY`, `PRESENT-VALUE` | Written from a template, not checked. The command exits with 1 |
| `MOVE`, `DISPLAY` and the rest | Not checked |

| COBOL | Meaning |
| --- | --- |
| `9(5)V99` | 5 digits and 2 decimals |
| `S9(7)V9(4)` | With a sign, 7 digits and 4 decimals |
| `ROUNDED` | Nearest value, half away from zero: `RoundingMode.HALF_UP` |
| no `ROUNDED` | Truncated: `RoundingMode.DOWN` |
| `ROUNDED MODE IS NEAREST-EVEN` and the others | The `RoundingMode` with that meaning |

`translate` takes the range of each variable from its PIC. A name that is a Java keyword gets an underscore: `WS-FINAL` becomes `final_`.

</details>

<details>
<summary>From Python</summary>
<br>

```python
from verify_cbl.exact import check_statement
from verify_cbl.exact.write import write_java

cobol = "COMPUTE TAX ROUNDED = AMOUNT * 0.22."
fields = "AMOUNT:9(5)V99,TAX:9(5)V99"

found = check_statement(cobol, "double tax = Math.round(amount * 0.22 * 100.0) / 100.0;", fields)
print(found.same, found.verdict.answer, found.verdict.inputs)

print(write_java(cobol, fields).java)
```

A side that is not read raises one of the errors in `verify_cbl.exact.UNREAD`. `check_paragraph` compares a paragraph with a method, `check_cobol` a statement with another one.

`MigrationAgent(llm=...)` translates one statement and `FileTranslator(llm=...)` a file. The models are `OllamaLLM`, `OpenAILLM` and `AnthropicLLM` in `verify_cbl.agent`.

</details>

<details>
<summary>REST API and MCP server</summary>
<br>

```bash
pip install -e ".[api]"
verify-cbl serve
# in another terminal
curl -X POST http://127.0.0.1:8000/check \
  -H "Content-Type: application/json" \
  -d '{"cobol": "COMPUTE TAX ROUNDED = AMOUNT * 0.22.",
       "cobol_vars": "AMOUNT:9(5)V99,TAX:9(5)V99",
       "java": "double tax = amount * 0.22;"}'
```

`GET /health`, the page at `/try`, and `POST` on `/check`, `/translate`, `/compare` and `/batch`, described at `/docs`. It asks for no password, so it listens on this computer only. `--host 0.0.0.0` opens it to the network.

`verify-cbl mcp-server` offers `verify_cobol_java`, `verify_paragraph`, `translate_cobol_statement` and `analyze_cobol_file` to an MCP client. It needs `pip install -e ".[mcp]"`.

</details>

<details>
<summary>Work on the code</summary>
<br>

```bash
pip install -e ".[all,dev]"
pytest
```

The tests that run COBOL and Java need GnuCOBOL (`apt install gnucobol3`) and a JDK, and are skipped without them. The same tests run on every pull request, which also compiles the Java of the 18 sample programs and builds the Docker image.

`src/verify_cbl/exact` holds the check: `cobol.py` and `java.py` read the two sides, `algebra.py`, `sweep.py` and `prove.py` decide, `oracle.py` runs the real compilers, `write.py` writes the Java. `agent` is the loop with the model, `translator` the files. `engine` is the first version of the check, on ranges given by hand, and no command uses it. `docker build -t verify-cbl .` makes an image of the command, and `--target api` one of the REST API.

[draw.py](.github/readme/draw.py) draws both figures.

</details>

[MIT licence](LICENSE). Written by [Alessandro Potenza](https://alepot55.github.io/alepot55/projects/verify-cbl/).
