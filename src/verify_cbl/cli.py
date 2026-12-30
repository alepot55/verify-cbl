"""Command-line interface for verify-cbl.

Professional CLI for detecting penny drift between COBOL and Java code.

Usage:
    verify-cbl check --cobol "COMPUTE RES ROUNDED = AMT * 0.22" \\
                     --cobol-vars "AMT:9(5)V99" \\
                     --java "double res = amt * 0.22;"

    verify-cbl demo  # Run demonstration scenarios
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from verify_cbl import __version__
from verify_cbl.exact import (
    DIALECTS,
    GNUCOBOL,
    UNREAD,
    Answer,
    Check,
    Limits,
    check_paragraph,
    check_statement,
    fields_from,
    fields_of,
    ranges_from,
)
from verify_cbl.exact.write import write_java
from verify_cbl.ir import RoundingMode
from verify_cbl.parsers import find_computes

# CLI app
app = typer.Typer(
    name="verify-cbl",
    help="🔍 Formal verification for COBOL to Java migration - detects penny drift",
    add_completion=False,
    no_args_is_help=True,
)

# Rich console for beautiful output
console = Console()
error_console = Console(stderr=True)


def version_callback(value: bool) -> None:
    """Print version and exit."""
    if value:
        console.print(f"verify-cbl version {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            "-V",
            help="Show version and exit.",
            callback=version_callback,
            is_eager=True,
        ),
    ] = False,
) -> None:
    """Formal verification engine for COBOL to Java migration."""
    pass


Dialect = Annotated[
    str,
    typer.Option(
        "--dialect",
        help="The rules for a result in the middle: gnucobol, ibm (ARITH(COMPAT)) or ibm-extend.",
    ),
]
Timeout = Annotated[
    int, typer.Option("--timeout", "-t", help="Milliseconds for each call to Z3.")
]
JavaRounding = Annotated[
    str,
    typer.Option(
        "--java-rounding",
        "-jr",
        help="What the program does later to a line that does not round: none, down, up, floor, "
        "ceil, half_up, half_down or half_even.",
    ),
]
AssumeFits = Annotated[
    bool,
    typer.Option(
        "--assume-fits",
        help="Take for granted that a result fits its COBOL field. Otherwise an amount that is too "
        "long counts as a difference: COBOL drops its first digits.",
    ),
]
NoEffect = Annotated[bool, typer.Option(hidden=True)]
Tries = Annotated[
    int,
    typer.Option("--fuzzing-iterations", help="How many inputs to try before looking for a proof."),
]


def show_check(found: Check, cobol: str, java: str, assume_fits: bool = False) -> bool:
    """Prints what was found. Returns whether the two amounts are the same."""
    v = found.verdict if assume_fits else found.shown
    same = v.answer is Answer.EQUAL
    if same:
        title, style = f"✅ THE SAME ON EVERY INPUT, proved by {v.how.value}", "green"
    elif v.answer is Answer.UNKNOWN:
        title, style = "❔ NOT DECIDED", "yellow"
    else:
        title, style = "🚨 PENNY DRIFT: the two amounts differ", "red"
    console.print()
    console.print(Panel(Text(title, style=f"bold {style}"), expand=False, border_style=style))

    table = Table(show_header=False, box=None)
    table.add_column("Key", style="dim")
    table.add_column("Value")
    table.add_row("COBOL", cobol)
    table.add_row("Java", java)
    table.add_row("Rules", found.dialect)
    table.add_row("Time", f"{v.seconds * 1000:.0f} ms")
    if v.answer is Answer.UNKNOWN and v.tried:
        table.add_row("Tried", f"{v.tried:,} inputs without a difference. This is not a proof")
    example = found.result(assume_fits).counter_example
    if example is not None:
        for name, value in example.inputs.items():
            table.add_row(name, f"{value:f}")
        table.add_row("COBOL result", f"{example.output_a:f}")
        if example.output_b is None:
            table.add_row("Java result", Text("no number: an exception or an infinity", style="red"))
        else:
            table.add_row("Java result", f"{example.output_b:f}")
            table.add_row("Difference", Text(f"{example.difference:f}", style="bold red"))
    console.print(table)
    for note in _notes(found, assume_fits):
        console.print(f"[dim]{note}[/dim]")
    console.print()
    return same


def _notes(found: Check, assume_fits: bool) -> list[str]:
    notes = list(found.notes)
    if found.overflow is not None:
        if assume_fits:
            notes.append(f"Assumed: every result fits {found.target}. Some inputs do not.")
        else:
            notes.append(
                f"The result does not fit {found.target}, and COBOL drops what is left over. Wherever "
                "it fits, the two are proved the same: --assume-fits leaves the other inputs out."
            )
    if found.assumed:
        notes.append(f"No PIC was given for {', '.join(found.assumed)}: read as 9(7)V99.")
    return notes


def _limits(timeout: int, tries: int = 10_000) -> Limits:
    return Limits(tries=tries, solver_seconds=timeout / 1000)


def _fail(what: str, why: object) -> typer.Exit:
    error_console.print(f"[red]{what}[/red]")
    error_console.print(str(why), markup=False)
    return typer.Exit(1)


@app.command()
def check(
    cobol: Annotated[
        str,
        typer.Option(
            "--cobol", "-c", help="COBOL statement, such as 'COMPUTE RES ROUNDED = AMT * 0.22.'"
        ),
    ],
    java: Annotated[
        str, typer.Option("--java", "-j", help="Line of Java, such as 'double res = amt * 0.22;'")
    ],
    cobol_vars: Annotated[
        str,
        typer.Option("--cobol-vars", "-cv", help="NAME:PIC of each field: 'AMT:9(5)V99,RATE:9V9(4)'"),
    ] = "",
    java_vars: Annotated[
        str,
        typer.Option(
            "--java-vars",
            "-jv",
            help="name:min:max, for a variable with fewer values than its PIC allows.",
        ),
    ] = "",
    dialect: Dialect = GNUCOBOL,
    assume_fits: AssumeFits = False,
    java_rounding: JavaRounding = "none",
    scale: Annotated[
        int | None,
        typer.Option("--scale", "-s", help="Decimals of --java-rounding. Those of the COBOL field."),
    ] = None,
    fix: Annotated[
        bool, typer.Option("--fix", help="When they differ, print a line of Java that is proved.")
    ] = False,
    timeout: Timeout = 2000,
    fuzzing_iterations: Tries = 10_000,
    hybrid: NoEffect = False,
    discrete: NoEffect = False,
) -> None:
    """Compare a COBOL statement with a line of Java, on every value the fields can hold.

    Exits with 0 only if the two are proved the same.

    Example:
        verify-cbl check \\
            --cobol "COMPUTE RESULT ROUNDED = AMOUNT * 0.22" \\
            --cobol-vars "AMOUNT:9(5)V99,RESULT:9(7)V99" \\
            --java "double result = amount * 0.22;"
    """
    try:
        found = check_statement(
            cobol,
            java,
            cobol_vars,
            ranges=ranges_from(java_vars),
            dialect=dialect,
            java_rounding=java_rounding,
            java_scale=scale,
            limits=_limits(timeout, fuzzing_iterations),
        )
    except UNREAD as e:
        raise _fail("Not compared, because a side is not read:", e) from e
    if show_check(found, cobol, java, assume_fits):
        return
    if fix:
        _print_fix(cobol, cobol_vars, dialect, drop_digits=not assume_fits)
    raise typer.Exit(1)


def _print_fix(cobol: str, cobol_vars: str, dialect: str, drop_digits: bool) -> None:
    try:
        written = write_java(cobol, fields_from(cobol_vars), dialect=dialect, drop_digits=drop_digits)
    except UNREAD as e:
        console.print(f"No line of Java to propose: {e}", markup=False)
        return
    if written is None:
        console.print("No line of Java was proved for this statement.")
        return
    console.print("[green]This line is proved the same:[/green]")
    console.print(written.java, markup=False, highlight=False, soft_wrap=True)


@app.command(name="write")
def write(
    cobol: Annotated[str, typer.Argument(help="COBOL statement with one result.")],
    cobol_vars: Annotated[
        str, typer.Option("--cobol-vars", "-cv", help="NAME:PIC of each field.")
    ] = "",
    dialect: Dialect = GNUCOBOL,
    assume_fits: AssumeFits = False,
) -> None:
    """Write the line of Java for a COBOL statement, and print it only if it is proved."""
    try:
        written = write_java(cobol, cobol_vars, dialect=dialect, drop_digits=not assume_fits)
    except UNREAD as e:
        raise _fail("Not written:", e) from e
    if written is None:
        raise _fail("Not written:", "no line was proved for this statement")
    console.print(written.java, markup=False, highlight=False, soft_wrap=True)
    for note in _notes(written.check, True):
        error_console.print(f"[dim]{note}[/dim]")


@app.command(name="check-method")
def check_method(
    cobol_file: Annotated[Path, typer.Option("--cobol", "-c", exists=True, help="COBOL source.")],
    java_file: Annotated[Path, typer.Option("--java", "-j", exists=True, help="Java class.")],
    method: Annotated[str, typer.Option("--method", "-m", help="Name of the Java method.")],
    paragraph: Annotated[
        str | None, typer.Option("--paragraph", "-p", help="COBOL paragraph. The first one if left out.")
    ] = None,
    result: Annotated[
        str | None,
        typer.Option("--result", "-r", help="COBOL field to compare, when the names do not say it."),
    ] = None,
    java_vars: Annotated[
        str, typer.Option("--java-vars", "-jv", help="name:min:max, as in check.")
    ] = "",
    dialect: Dialect = GNUCOBOL,
    assume_fits: AssumeFits = False,
    timeout: Timeout = 2000,
) -> None:
    """Compare a whole COBOL paragraph with a Java method, with their IF and their steps.

    Example:
        verify-cbl check-method --cobol tax.cbl --paragraph CALC-TAX \\
            --java Tax.java --method calculateTax
    """
    try:
        found = check_paragraph(
            cobol_file.read_text(encoding="utf-8", errors="replace"),
            java_file.read_text(encoding="utf-8", errors="replace"),
            method,
            paragraph=paragraph,
            field_name=result,
            ranges=ranges_from(java_vars),
            dialect=dialect,
            limits=_limits(timeout),
        )
    except UNREAD as e:
        raise _fail("Not compared, because a side is not read:", e) from e
    side = f"{cobol_file.name}, {paragraph or 'first paragraph'}, {found.target}"
    if not show_check(found, side, f"{java_file.name}, {method}", assume_fits):
        raise typer.Exit(1)


@app.command()
def demo() -> None:
    """Four lines of Java that look right, and where they are not."""
    fields = "AMOUNT:9(5)V99,TAX:9(5)V99,COUNT:9(3)"
    tax = "COMPUTE TAX ROUNDED = AMOUNT * 0.22."
    share = "COMPUTE TAX ROUNDED = AMOUNT / COUNT * 0.22."
    examples = [
        (
            "Java that cuts what COBOL rounds",
            tax,
            'BigDecimal tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.DOWN);',
        ),
        (
            "A double, rounded in the usual way",
            tax,
            "double tax = Math.round(amount * 0.22 * 100.0) / 100.0;",
        ),
        (
            "Twenty decimals in the middle, rounded: one input in millions is wrong",
            share,
            "BigDecimal tax = amount.divide(count, 20, RoundingMode.HALF_UP)"
            '.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);',
        ),
        (
            "The same, cut in the middle",
            share,
            "BigDecimal tax = amount.divide(count, 40, RoundingMode.DOWN)"
            '.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);',
        ),
    ]
    for title, cobol, java in examples:
        console.print(f"[bold]{title}[/bold]")
        show_check(check_statement(cobol, java, fields), cobol, java, assume_fits=True)
    console.print("Use [cyan]verify-cbl check[/cyan] on your own lines.")


@app.command()
def scan(
    cobol_file: Annotated[
        str,
        typer.Argument(help="Path to COBOL source file to scan."),
    ],
) -> None:
    """Scan a COBOL file and extract variable definitions.

    This command scans a COBOL source file's DATA DIVISION section
    and extracts all numeric variable definitions with their PIC clauses.

    Example:
        verify-cbl scan legacy/payroll.cbl
    """
    from pathlib import Path

    from verify_cbl.scanners import DataDivisionScanner

    path = Path(cobol_file)
    if not path.exists():
        error_console.print(f"[red]Error:[/red] File not found: {cobol_file}")
        raise typer.Exit(1)

    console.print()
    console.print(
        Panel.fit(
            f"[bold cyan]Scanning COBOL File[/bold cyan]\n{cobol_file}",
            border_style="cyan",
        )
    )

    scanner = DataDivisionScanner()
    result = scanner.scan_file(cobol_file)

    if result.errors:
        console.print()
        console.print("[yellow]Warnings:[/yellow]")
        for error in result.errors:
            console.print(f"  {error}")

    if not result.variables:
        console.print()
        console.print("[yellow]No numeric variables found in DATA DIVISION.[/yellow]")
        raise typer.Exit(0)

    # Display found variables
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("Variable", style="white")
    table.add_column("Level")
    table.add_column("PIC Clause")
    table.add_column("Precision")
    table.add_column("Line")

    for var in result.variables:
        # Get precision info from symbol table if available
        precision = ""
        try:
            var_info = result.symbol_table._variables.get(var.name)
            if var_info:
                precision = f"{var_info.integer_digits}.{var_info.decimal_digits}"
        except Exception:
            pass

        table.add_row(
            var.name,
            str(var.level),
            var.pic or "",
            precision,
            str(var.line_number),
        )

    console.print()
    console.print(table)
    console.print()
    console.print(f"[green]Found {len(result.variables)} numeric variables.[/green]")

    # Show --cobol-vars format
    console.print()
    console.print("[dim]Use with check command:[/dim]")
    vars_str = ",".join(f"{v.name}:{v.pic}" for v in result.variables if v.pic)
    console.print(f"[cyan]--cobol-vars \"{vars_str}\"[/cyan]")
    console.print()


@app.command(name="verify-file")
def verify_file(
    cobol_file: Annotated[Path, typer.Option("--cobol", "-c", help="COBOL source.")],
    java_file: Annotated[
        Path, typer.Option("--java", "-j", help="Java source with @VERIFY-COBOL comments.")
    ],
    dialect: Dialect = GNUCOBOL,
    assume_fits: AssumeFits = False,
    java_rounding: JavaRounding = "none",
    timeout: Timeout = 2000,
    fuzzing_iterations: Tries = 10_000,
    hybrid: NoEffect = False,
    discrete: NoEffect = False,
) -> None:
    """Compare each Java line that follows a @VERIFY-COBOL comment with that statement.

    Java:
        // @VERIFY-COBOL: COMPUTE RESULT ROUNDED = AMOUNT * 0.22.
        BigDecimal result = amount.multiply(rate).setScale(2, RoundingMode.HALF_UP);

    The PIC of the fields comes from the COBOL file. Exits with 0 only if every pair is proved.
    """
    from verify_cbl.scanners import DataDivisionScanner, JavaAnnotationScanner

    for path in (cobol_file, java_file):
        if not path.exists():
            raise _fail("File not found:", path)
    scanned = DataDivisionScanner().scan_file(str(cobol_file))
    for error in scanned.errors:
        console.print(f"[yellow]{error}[/yellow]")
    pairs = JavaAnnotationScanner().scan_file(str(java_file))
    if not pairs:
        console.print("[yellow]No @VERIFY-COBOL comments in the Java file.[/yellow] Write them like:")
        console.print("// @VERIFY-COBOL: COMPUTE RESULT ROUNDED = AMOUNT * 0.22.")
        raise typer.Exit(0)

    fields = fields_of(scanned.symbol_table)
    passed = failed = undecided = 0
    for pair in pairs:
        console.print(f"[bold]Line {pair.line_number}[/bold]")
        if not pair.java_expression:
            console.print("[yellow]SKIPPED: no Java follows this comment[/yellow]")
            undecided += 1
            continue
        try:
            found = check_statement(
                pair.cobol_statement,
                pair.java_expression,
                fields,
                dialect=dialect,
                java_rounding=java_rounding,
                guess=False,
                limits=_limits(timeout, fuzzing_iterations),
            )
        except UNREAD as e:
            console.print("[red]ERROR, not read:[/red]", end=" ")
            console.print(str(e), markup=False)
            undecided += 1
            continue
        if show_check(found, pair.cobol_statement, pair.java_expression, assume_fits):
            passed += 1
        elif (found.verdict if assume_fits else found.shown).answer is Answer.DIFFERENT:
            failed += 1
        else:
            undecided += 1

    console.print("[bold]Summary:[/bold]")
    console.print(f"  [green]Passed:[/green] {passed}")
    console.print(f"  [red]Failed:[/red] {failed}")
    console.print(f"  [yellow]Not decided or not read:[/yellow] {undecided}")
    if failed or undecided:
        raise typer.Exit(1)


@app.command()
def info() -> None:
    """Show what this version reads and proves."""
    console.print(f"[bold cyan]verify-cbl[/bold cyan] {__version__}")
    table = Table(show_header=False, box=None)
    for row in (
        ("COBOL", "COMPUTE, ADD, SUBTRACT, MULTIPLY, DIVIDE, MOVE, IF, EVALUATE, PERFORM"),
        ("Rounding", "the seven modes of ROUNDED MODE that Java has too, and ON SIZE ERROR"),
        ("Java", "BigDecimal, double, int and long, if and else, local variables"),
        ("Rules", ", ".join(DIALECTS)),
        ("Proof", "algebra, then every input when they are few enough, then Z3"),
        ("Models", "ollama, openai, anthropic, or a fixed rule"),
    ):
        table.add_row(*row)
    console.print(table)


@app.command()
def batch(
    input_file: Annotated[Path, typer.Argument(help="A COBOL source, or a file of statements.")],
    output: Annotated[Path, typer.Option("--output", "-o", help="Report to write.")] = Path(
        "verification_report.json"
    ),
    format_: Annotated[
        str, typer.Option("--format", "-f", help="json, csv, pdf or summary.")
    ] = "json",
    timeout: Timeout = 2000,
) -> None:
    """Look for the statements where a translation can go wrong, before any Java is written.

    For each COMPUTE and MOVE: whether rounding matters, whether the result can be too long for its
    field, whether GnuCOBOL and IBM give different amounts, and a line of Java that is proved.
    """
    from verify_cbl.audit import audit_source, write_report

    if not input_file.exists():
        raise _fail("File not found:", input_file)
    with console.status("Looking at each statement..."):
        report = audit_source(
            input_file.read_text(encoding="utf-8", errors="replace"), _limits(timeout)
        )
    if not report["results"]:
        console.print("[yellow]No COMPUTE or MOVE found.[/yellow]")
        raise typer.Exit(0)
    try:
        write_report(report, output, format_)
    except ImportError as e:
        raise _fail("A PDF needs reportlab:", "pip install verify-cbl[reports]") from e
    except ValueError as e:
        raise _fail("Not written:", e) from e

    table = Table(show_header=False, box=None)
    for name, value in report["summary"].items():
        table.add_row(name.replace("_", " ").capitalize(), str(value))
    console.print(table)
    console.print(f"[green]Report saved to {output}[/green]")


@app.command(name="auto-translate")
def auto_translate(
    cobol: Annotated[
        str,
        typer.Argument(help="COBOL COMPUTE statement to translate."),
    ],
    cobol_vars: Annotated[
        str,
        typer.Option(
            "--cobol-vars",
            "-cv",
            help="COBOL variable definitions (e.g., 'AMOUNT:9(5)V99').",
        ),
    ] = "",
    max_attempts: Annotated[
        int,
        typer.Option(
            "--max-attempts",
            "-m",
            help="Maximum self-correction attempts.",
        ),
    ] = 3,
    llm_backend: Annotated[
        str,
        typer.Option(
            "--llm",
            "-l",
            help="LLM backend: 'mock' (demo) or 'ollama' (real local LLM).",
        ),
    ] = "mock",
    model: Annotated[
        str,
        typer.Option(
            "--model",
            help="Ollama model name (e.g., 'deepseek-coder-v2', 'qwen2.5-coder').",
        ),
    ] = "deepseek-coder-v2",
    api_base: Annotated[
        str,
        typer.Option(
            "--api-base",
            help="Ollama API base URL.",
        ),
    ] = "http://localhost:11434",
) -> None:
    """Translate COBOL to Java using a self-correcting AI agent.

    The agent uses formal verification as ground truth feedback.
    If the generated Java code fails verification, the agent
    automatically corrects itself using the counter-example.

    Examples:
        # Demo mode (mocked LLM):
        verify-cbl auto-translate "COMPUTE RESULT ROUNDED = AMOUNT * 0.22."

        # Real LLM with Ollama + DeepSeek:
        verify-cbl auto-translate "COMPUTE TAX = INCOME * 0.22." --llm ollama

        # With specific model:
        verify-cbl auto-translate "COMPUTE TAX = INCOME * 0.22." --llm ollama --model qwen2.5-coder
    """
    import time

    from verify_cbl.agent import MigrationAgent, RuleWriter

    console.print()

    # Create appropriate LLM backend
    if llm_backend.lower() == "ollama":
        from verify_cbl.agent import OllamaLLM

        # Handle both "deepseek-coder-v2" and "ollama/deepseek-coder-v2" formats
        model_name = model if model.startswith("ollama/") else f"ollama/{model}"
        display_model = model.replace("ollama/", "")

        llm = OllamaLLM(
            model=model_name,
            api_base=api_base,
            temperature=0.0,
        )
        backend_info = f"Ollama ({display_model})"
    else:
        llm = RuleWriter()
        backend_info = "Mock (Demo)"

    console.print(
        Panel.fit(
            "[bold cyan]Neuro-Symbolic Migration Agent[/bold cyan]\n"
            "Self-correcting COBOL to Java translation\n\n"
            f"[dim]LLM Backend: {backend_info}[/dim]",
            border_style="cyan",
        )
    )
    console.print()
    console.print(f"[dim]COBOL:[/dim] {cobol}")
    if cobol_vars:
        console.print(f"[dim]Variables:[/dim] {cobol_vars}")
    console.print()
    console.print("[dim]" + "=" * 60 + "[/dim]")
    console.print()

    # Create agent
    agent = MigrationAgent(
        llm=llm,
        max_attempts=max_attempts,
        verbose=True,
    )

    # Track events for theatrical output
    def on_event(event: str, data: dict) -> None:
        if event == "generating":
            attempt = data["attempt"]
            console.print(f"[bold blue]🤖 AGENT:[/bold blue] Attempt {attempt} generating Java...")
            time.sleep(0.3)  # Dramatic pause

        elif event == "generated":
            code = data["code"]
            console.print(f"   [dim]->[/dim] Code: [cyan]{code}[/cyan]")
            console.print()

        elif event == "verifying":
            console.print("[bold yellow]🕵️  ENGINE:[/bold yellow] Verifying...")
            time.sleep(0.2)

        elif event == "success":
            method = data.get("method", "unknown")
            if method == "formal":
                console.print("   [dim]->[/dim] [green]✅ PASS! Formal Proof Validated.[/green]")
            else:
                console.print(
                    f"   [dim]->[/dim] [green]✅ PASS! Statistical Validation "
                    f"(100k checks).[/green]"
                )
            console.print()

        elif event == "failed_verification":
            error = data.get("error", "Unknown error")
            ce = data.get("counter_example", {})

            # Extract a sample input for display
            if ce:
                sample_input = list(ce.items())[0] if ce else ("?", "?")
                console.print(
                    f"   [dim]->[/dim] [red]🚨 FAIL! Penny Drift detected "
                    f"at input {sample_input[0]}={sample_input[1]}.[/red]"
                )
            else:
                console.print(f"   [dim]->[/dim] [red]🚨 FAIL! {error}[/red]")

            console.print()
            console.print(
                '[bold blue]🤖 AGENT:[/bold blue] [italic]"Ah, I see the logic error. '
                'Switching to BigDecimal with proper rounding."[/italic]'
            )
            console.print()
            time.sleep(0.3)

        elif event == "max_attempts":
            console.print(
                f"[red]Agent exhausted {data['attempts']} attempts without success.[/red]"
            )

    agent.add_callback(on_event)

    # Run translation
    result = agent.translate(cobol, cobol_vars)

    console.print("[dim]" + "=" * 60 + "[/dim]")
    console.print()

    if result.success:
        # Success banner
        if result.was_self_corrected:
            console.print(
                Panel.fit(
                    f"[bold green]✨ SUCCESS (Self-Corrected)[/bold green]\n\n"
                    f"Original attempt failed, but agent corrected itself.\n"
                    f"Attempts: {result.total_attempts}",
                    border_style="green",
                )
            )
        else:
            console.print(
                Panel.fit(
                    f"[bold green]✨ SUCCESS (First Try)[/bold green]\n\n"
                    f"Code verified correct on first attempt.",
                    border_style="green",
                )
            )

        console.print()
        console.print("[bold]Translated Java Code:[/bold]")
        console.print()
        console.print(
            Panel(
                f"[green]{result.java_code}[/green]",
                title="Java",
                border_style="green",
            )
        )

        # Show verification method
        if result.final_method:
            method_text = (
                "Formal Mathematical Proof"
                if result.final_method.value == "formal"
                else "Statistical Validation (100k tests)"
            )
            console.print()
            console.print(f"[dim]Verification:[/dim] {method_text}")

    else:
        console.print(
            Panel.fit(
                f"[bold red]❌ FAILED[/bold red]\n\n"
                f"Agent could not produce correct Java code after {result.total_attempts} attempts.",
                border_style="red",
            )
        )

        if result.java_code:
            console.print()
            console.print("[dim]Last attempt:[/dim]")
            console.print(f"[red]{result.java_code}[/red]")

    console.print()


@app.command()
def translate(
    source: Annotated[
        str,
        typer.Option(
            "--source",
            "-s",
            help="Path to COBOL source file to translate.",
        ),
    ],
    output: Annotated[
        str,
        typer.Option(
            "--output",
            "-o",
            help="Path for output Java file.",
        ),
    ],
    llm_backend: Annotated[
        str,
        typer.Option(
            "--llm",
            "-l",
            help="LLM backend: 'mock', 'ollama', 'openai', or 'anthropic'.",
        ),
    ] = "mock",
    model: Annotated[
        str,
        typer.Option(
            "--model",
            help="Model name. Needed for openai and anthropic.",
        ),
    ] = "",
    api_base: Annotated[
        str,
        typer.Option(
            "--api-base",
            help="API base URL (for Ollama).",
        ),
    ] = "http://localhost:11434",
    max_attempts: Annotated[
        int,
        typer.Option(
            "--max-attempts",
            "-m",
            help="Max self-correction attempts for math verification.",
        ),
    ] = 3,
    validate: Annotated[
        bool,
        typer.Option(
            "--validate/--no-validate",
            help="Run comparison validation after translation.",
        ),
    ] = True,
    audit: Annotated[
        str,
        typer.Option(
            "--audit",
            "-a",
            help="Output path for JSON audit report.",
        ),
    ] = "",
) -> None:
    """Translate COBOL to Java with formal verification.

    This command translates an entire COBOL file to Java using a hybrid approach:
    - Mathematical statements (COMPUTE, ADD, etc.) verified with Z3 SMT solver
    - Control flow and I/O translated using LLM
    - Self-correction loop: if Z3 finds drift, LLM retries with feedback

    Supported LLM backends:
    - mock:      Demo mode (no API key needed)
    - ollama:    Local models via Ollama (deepseek-coder, qwen2.5-coder)
    - openai:    GPT-4, GPT-4-turbo (requires OPENAI_API_KEY)
    - anthropic: Claude 3.5 Sonnet, Claude 3 Opus (requires ANTHROPIC_API_KEY)

    Examples:
        # Demo mode (mocked LLM):
        verify-cbl translate -s payroll.cbl -o Payroll.java

        # Ollama with DeepSeek Coder:
        verify-cbl translate -s payroll.cbl -o Payroll.java --llm ollama

        # OpenAI GPT-4:
        verify-cbl translate -s payroll.cbl -o Payroll.java --llm openai --model NAME

        # Anthropic Claude:
        verify-cbl translate -s payroll.cbl -o Payroll.java --llm anthropic

        # With JSON audit report:
        verify-cbl translate -s payroll.cbl -o Payroll.java --audit audit.json
    """
    from pathlib import Path


    from verify_cbl.agent import RuleWriter
    from verify_cbl.translator import FileTranslator

    console.print()

    # Check source file exists
    source_path = Path(source)
    if not source_path.exists():
        error_console.print(f"[red]Error:[/red] Source file not found: {source}")
        raise typer.Exit(1)

    # Create appropriate LLM backend
    llm = None
    backend_info = ""

    backend = llm_backend.lower()
    if backend in ("openai", "anthropic") and not model:
        error_console.print(f"[red]Error:[/red] name a model with --model for {backend}.")
        raise typer.Exit(1)

    if backend == "ollama":
        from verify_cbl.agent import OllamaLLM

        model_name = model or "deepseek-coder-v2"
        if not model_name.startswith("ollama/"):
            model_name = f"ollama/{model_name}"
        display_model = model_name.replace("ollama/", "")

        llm = OllamaLLM(
            model=model_name,
            api_base=api_base,
            temperature=0.0,
        )
        backend_info = f"Ollama ({display_model})"

    elif backend == "openai":
        try:
            from verify_cbl.agent import OpenAILLM

            llm = OpenAILLM(model=model, temperature=0.0)
            backend_info = f"OpenAI ({model})"
        except ImportError:
            error_console.print(
                "[red]Error:[/red] openai required.\n"
                "Install: [cyan]pip install openai[/cyan]"
            )
            raise typer.Exit(1)
        except Exception as e:
            if "API key" in str(e):
                error_console.print(
                    "[red]Error:[/red] OPENAI_API_KEY not set.\n"
                    "Set: [cyan]export OPENAI_API_KEY=sk-...[/cyan]"
                )
                raise typer.Exit(1)
            raise

    elif backend == "anthropic":
        try:
            from verify_cbl.agent import AnthropicLLM

            llm = AnthropicLLM(model=model, temperature=0.0)
            backend_info = f"Anthropic ({model})"
        except ImportError:
            error_console.print(
                "[red]Error:[/red] anthropic required.\n"
                "Install: [cyan]pip install anthropic[/cyan]"
            )
            raise typer.Exit(1)
        except Exception as e:
            if "API key" in str(e):
                error_console.print(
                    "[red]Error:[/red] ANTHROPIC_API_KEY not set.\n"
                    "Set: [cyan]export ANTHROPIC_API_KEY=sk-...[/cyan]"
                )
                raise typer.Exit(1)
            raise

    else:
        llm = RuleWriter()
        backend_info = "Mock (Demo)"

    console.print(
        Panel.fit(
            "[bold cyan]COBOL → Java Translator[/bold cyan]\n"
            "Z3 formal verification + LLM translation\n\n"
            f"[dim]Backend: {backend_info}[/dim]",
            border_style="cyan",
        )
    )
    console.print()
    console.print(f"[dim]Source:[/dim] {source}")
    console.print(f"[dim]Output:[/dim] {output}")
    console.print()

    # Create translator and run
    translator = FileTranslator(
        llm=llm,
        max_math_attempts=max_attempts,
        verbose=True,
    )

    audit_path = Path(audit) if audit else None
    result = translator.translate_file(source, output, audit_path=audit_path)

    console.print()

    if result.success:
        # Calculate verification rate
        verification_rate = (
            (result.statements_verified / result.statements_total * 100)
            if result.statements_total > 0
            else 0
        )

        # Show summary
        unverified = bool(result.verification_failures)
        title = (
            "[bold yellow]⚠ Translated, with lines NOT verified[/bold yellow]"
            if unverified
            else "[bold green]✅ Translation Complete[/bold green]"
        )
        console.print(
            Panel.fit(
                f"{title}\n\n"
                f"Total statements:  {result.statements_total}\n"
                f"Verified:          {result.statements_verified} ({verification_rate:.0f}%)\n"
                f"LLM translated:    {result.statements_llm}",
                border_style="yellow" if unverified else "green",
            )
        )

        if result.verification_failures:
            console.print()
            console.print("[yellow]Verification warnings:[/yellow]")
            for fail in result.verification_failures[:5]:
                console.print(f"  [dim]- {fail}[/dim]")
            if len(result.verification_failures) > 5:
                console.print(
                    f"  [dim]... and {len(result.verification_failures) - 5} more[/dim]"
                )

        console.print()
        console.print(f"[green]Java output:[/green] {output}")

        if audit:
            console.print(f"[green]Audit report:[/green] {audit}")

        # Run validation if requested
        if validate:
            console.print()
            console.print("[dim]Running post-translation validation...[/dim]")

            try:
                from verify_cbl.compare import StatementMatcher
                from verify_cbl.scanners import DataDivisionScanner, JavaStatementExtractor

                # Scan COBOL
                cobol_scanner = DataDivisionScanner()
                cobol_result = cobol_scanner.scan_file(source)

                # Extract COMPUTE statements
                cobol_content = source_path.read_text(encoding="utf-8", errors="replace")
                cobol_statements = find_computes(cobol_content)

                # Extract Java statements
                java_extractor = JavaStatementExtractor()
                java_result = java_extractor.extract_file(output)

                # Match and verify
                matcher = StatementMatcher(java_rounding=RoundingMode.HALF_UP)
                match_result = matcher.match_and_verify(
                    cobol_result, java_result, cobol_statements
                )

                # Show validation result
                summary = match_result.summary
                equivalent = summary.get("equivalent", 0)
                drift = summary.get("drift_detected", 0)

                if drift == 0:
                    console.print(
                        f"[green]✓ Validation passed:[/green] "
                        f"{equivalent}/{summary.get('matched', 0)} statements equivalent"
                    )
                else:
                    console.print(
                        f"[yellow]⚠ Validation warnings:[/yellow] "
                        f"{drift} potential drift(s) found"
                    )
                    console.print(
                        "[dim]Run 'verify-cbl compare' for details[/dim]"
                    )

            except Exception as e:
                console.print(f"[yellow]Validation skipped:[/yellow] {e}")

    else:
        console.print(
            Panel.fit(
                "[bold red]❌ Translation Failed[/bold red]\n\n"
                "Errors encountered during translation.",
                border_style="red",
            )
        )

        if result.errors:
            console.print()
            console.print("[red]Errors:[/red]")
            for err in result.errors:
                console.print(f"  {err}")

    console.print()

    # A script that calls this must not take an unverified file for a good one
    if not result.success or result.verification_failures:
        raise typer.Exit(1)


@app.command()
def compare(
    cobol_file: Annotated[
        str,
        typer.Option(
            "--cobol",
            "-c",
            help="Path to COBOL source file.",
        ),
    ],
    java_file: Annotated[
        str,
        typer.Option(
            "--java",
            "-j",
            help="Path to Java source file (translation of COBOL).",
        ),
    ],
    output: Annotated[
        str,
        typer.Option(
            "--output",
            "-o",
            help="Output report file (JSON, CSV, or console).",
        ),
    ] = "",
    format_: Annotated[
        str,
        typer.Option(
            "--format",
            "-f",
            help="Output format: 'json', 'csv', or 'console' (default).",
        ),
    ] = "console",
    timeout: Annotated[
        int,
        typer.Option(
            "--timeout",
            "-t",
            help="Z3 solver timeout in milliseconds.",
        ),
    ] = 2000,
    java_rounding: JavaRounding = "none",
    dialect: Dialect = GNUCOBOL,
    assume_fits: AssumeFits = False,
) -> None:
    """Compare COBOL source with Java translation for penny drift.

    This command automatically matches COBOL COMPUTE statements with
    Java arithmetic expressions (without requiring annotations) and
    detects semantic differences.

    Features:
    - Automatic statement matching by variable name mapping
    - Penny drift detection with counter-examples
    - For each difference, a line of Java that is proved

    Examples:
        # Console output
        verify-cbl compare --cobol payroll.cbl --java Payroll.java

        # JSON report
        verify-cbl compare --cobol payroll.cbl --java Payroll.java -o report.json -f json

        # CSV for spreadsheet
        verify-cbl compare --cobol payroll.cbl --java Payroll.java -o drift.csv -f csv
    """
    from pathlib import Path

    from verify_cbl.compare import CompareReportGenerator, StatementMatcher
    from verify_cbl.scanners import DataDivisionScanner, JavaStatementExtractor

    # Check files exist
    cobol_path = Path(cobol_file)
    java_path = Path(java_file)

    if not cobol_path.exists():
        error_console.print(f"[red]Error:[/red] COBOL file not found: {cobol_file}")
        raise typer.Exit(1)

    if not java_path.exists():
        error_console.print(f"[red]Error:[/red] Java file not found: {java_file}")
        raise typer.Exit(1)

    console.print()
    console.print(
        Panel.fit(
            "[bold cyan]COBOL vs Java Comparison[/bold cyan]\n"
            f"COBOL: {cobol_file}\n"
            f"Java:  {java_file}",
            border_style="cyan",
        )
    )

    # Scan COBOL file
    cobol_scanner = DataDivisionScanner()
    cobol_result = cobol_scanner.scan_file(cobol_file)

    if cobol_result.errors:
        console.print()
        console.print("[yellow]COBOL scan warnings:[/yellow]")
        for error in cobol_result.errors:
            console.print(f"  {error}")

    console.print()
    console.print(f"[dim]Found {len(cobol_result.variables)} COBOL variables.[/dim]")

    # Extract COMPUTE statements from COBOL
    cobol_content = cobol_path.read_text(encoding="utf-8", errors="replace")
    cobol_statements = find_computes(cobol_content)

    console.print(f"[dim]Found {len(cobol_statements)} COBOL COMPUTE statements.[/dim]")

    # Extract Java statements
    java_extractor = JavaStatementExtractor()
    java_result = java_extractor.extract_file(java_file)

    console.print(f"[dim]Found {len(java_result.statements)} Java arithmetic statements.[/dim]")
    console.print()

    matcher = StatementMatcher(
        z3_timeout_ms=timeout,
        java_rounding=java_rounding,
        dialect=dialect,
        assume_fits=assume_fits,
    )

    console.print("[dim]Matching and verifying statements...[/dim]")
    match_result = matcher.match_and_verify(
        cobol_result=cobol_result,
        java_result=java_result,
        cobol_statements=cobol_statements,
    )

    # Generate report
    generator = CompareReportGenerator()
    report = generator.generate(
        match_result=match_result,
        cobol_file=cobol_file,
        java_file=java_file,
    )

    # Output based on format
    if format_.lower() == "json":
        output_path = output or "comparison_report.json"
        generator.save_json(report, output_path)
        console.print()
        console.print(f"[green]JSON report saved to:[/green] {output_path}")

    elif format_.lower() == "csv":
        output_path = output or "drift_report.csv"
        generator.save_csv(report, output_path)
        console.print()
        console.print(f"[green]CSV report saved to:[/green] {output_path}")

    else:
        # Console output
        console.print()
        console.print(generator.format_console_report(report))

    # Summary panel
    summary = match_result.summary
    equivalent = summary.get("equivalent", 0)
    drift = summary.get("drift_detected", 0)
    errors = summary.get("errors", 0)
    undecided = summary.get("undecided", 0)

    status_color = "green" if drift == 0 else "yellow" if drift < 3 else "red"
    status_icon = "✓" if drift == 0 else "⚠" if drift < 3 else "✗"

    console.print()
    console.print(
        Panel.fit(
            f"[bold {status_color}]{status_icon} Comparison Complete[/bold {status_color}]\n\n"
            f"Matched:    {summary.get('matched', 0)}\n"
            f"Equivalent: [green]{equivalent}[/green]\n"
            f"Drift:      [{'red' if drift > 0 else 'green'}]{drift}[/{'red' if drift > 0 else 'green'}]\n"
            f"Undecided:  {undecided}\n"
            f"Not read:   {errors}",
            border_style=status_color,
        )
    )

    if drift > 0:
        console.print()
        console.print(
            f"[yellow]Run with[/yellow] [cyan]-o report.json -f json[/cyan] "
            f"[yellow]for fix suggestions.[/yellow]"
        )

    console.print()

    # A pair nobody could check must not pass for a good one
    if drift or errors or undecided:
        raise typer.Exit(1)


@app.command()
def serve(
    host: Annotated[
        str,
        typer.Option(
            "--host",
            "-h",
            help="Host to bind the server to. It asks for no password: 0.0.0.0 opens it to the network.",
        ),
    ] = "127.0.0.1",
    port: Annotated[
        int,
        typer.Option(
            "--port",
            "-p",
            help="Port to bind the server to.",
        ),
    ] = 8000,
    reload: Annotated[
        bool,
        typer.Option(
            "--reload",
            "-r",
            help="Enable auto-reload for development.",
        ),
    ] = False,
) -> None:
    """Start the verify-cbl REST API server.

    This command starts a FastAPI server exposing the verification
    endpoints for integration with external systems.

    Endpoints:
        GET  /health    - Health check
        POST /check     - Verify single COBOL/Java statement
        POST /translate - Translate COBOL file to Java
        POST /compare   - Compare COBOL and Java files
        POST /batch     - Batch verify multiple statements

    Examples:
        # Start server on default port
        verify-cbl serve

        # Custom port and host
        verify-cbl serve --port 9000 --host 0.0.0.0

        # Development mode with auto-reload
        verify-cbl serve --reload
    """
    try:
        import uvicorn
    except ImportError:
        error_console.print(
            "[red]Error:[/red] uvicorn required for API server.\n"
            "Install: [cyan]pip install verify-cbl[api][/cyan]"
        )
        raise typer.Exit(1)

    try:
        from verify_cbl.api import FASTAPI_AVAILABLE
        if not FASTAPI_AVAILABLE:
            raise ImportError("FastAPI not available")
    except ImportError:
        error_console.print(
            "[red]Error:[/red] fastapi required for API server.\n"
            "Install: [cyan]pip install verify-cbl[api][/cyan]"
        )
        raise typer.Exit(1)

    console.print()
    console.print(
        Panel.fit(
            "[bold cyan]verify-cbl API Server[/bold cyan]\n"
            f"Starting on http://{host}:{port}\n\n"
            "[dim]Docs: http://{host}:{port}/docs[/dim]",
            border_style="cyan",
        )
    )
    console.print()

    uvicorn.run(
        "verify_cbl.api:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


@app.command(name="demo-web")
def demo_web(
    port: Annotated[
        int,
        typer.Option(
            "--port",
            "-p",
            help="Port for demo web server.",
        ),
    ] = 8080,
    open_browser: Annotated[
        bool,
        typer.Option(
            "--open/--no-open",
            help="Open browser automatically.",
        ),
    ] = True,
) -> None:
    """Start the interactive web demo.

    Serves a landing page with an interactive demo playground
    that showcases verify-cbl capabilities.

    Example:
        verify-cbl demo-web --port 8080
    """
    import http.server
    import socketserver
    import threading
    import webbrowser
    from pathlib import Path

    # Find demo directory
    demo_dir = Path(__file__).parent.parent.parent / "demo"
    if not demo_dir.exists():
        # Try relative to cwd
        demo_dir = Path("demo")

    if not demo_dir.exists() or not (demo_dir / "index.html").exists():
        error_console.print(
            "[red]Error:[/red] Demo files not found.\n"
            "Expected: demo/index.html"
        )
        raise typer.Exit(1)

    console.print()
    console.print(
        Panel.fit(
            "[bold cyan]verify-cbl Web Demo[/bold cyan]\n"
            f"Starting on http://localhost:{port}\n\n"
            "[dim]Press Ctrl+C to stop[/dim]",
            border_style="cyan",
        )
    )
    console.print()

    # Create handler
    handler = http.server.SimpleHTTPRequestHandler

    # Change to demo directory
    import os
    os.chdir(demo_dir)

    try:
        with socketserver.TCPServer(("", port), handler) as httpd:
            if open_browser:
                # Open browser in background thread
                def open_url():
                    import time
                    time.sleep(0.5)
                    webbrowser.open(f"http://localhost:{port}")

                threading.Thread(target=open_url, daemon=True).start()

            console.print(f"[green]Serving demo at http://localhost:{port}[/green]")
            httpd.serve_forever()
    except KeyboardInterrupt:
        console.print("\n[yellow]Demo server stopped.[/yellow]")


@app.command(name="demo-streamlit")
def demo_streamlit(
    port: Annotated[
        int,
        typer.Option(
            "--port",
            "-p",
            help="Port for Streamlit server.",
        ),
    ] = 8501,
) -> None:
    """Start the interactive Streamlit demo.

    A full-featured demo with:
    - Real-time COBOL/Java verification
    - Industry case studies (payroll, insurance, banking)
    - ROI calculator for migration projects
    - Economic impact analysis

    Example:
        verify-cbl demo-streamlit --port 8501
    """
    import subprocess
    import sys
    from pathlib import Path

    # Check if streamlit is installed
    try:
        import streamlit
    except ImportError:
        error_console.print(
            "[red]Error:[/red] streamlit required for demo.\n"
            "Install: [cyan]pip install verify-cbl[demo][/cyan]"
        )
        raise typer.Exit(1)

    # Find demo app
    demo_app = Path(__file__).parent.parent.parent / "demo" / "streamlit_app.py"
    if not demo_app.exists():
        demo_app = Path("demo") / "streamlit_app.py"

    if not demo_app.exists():
        error_console.print(
            "[red]Error:[/red] Demo app not found.\n"
            "Expected: demo/streamlit_app.py"
        )
        raise typer.Exit(1)

    console.print()
    console.print(
        Panel.fit(
            "[bold cyan]verify-cbl Streamlit Demo[/bold cyan]\n"
            f"Starting on http://localhost:{port}\n\n"
            "[dim]Press Ctrl+C to stop[/dim]",
            border_style="cyan",
        )
    )
    console.print()

    # Run streamlit
    subprocess.run([
        sys.executable, "-m", "streamlit", "run",
        str(demo_app),
        "--server.port", str(port),
        "--server.headless", "true",
    ])


@app.command(name="mcp-server")
def mcp_server() -> None:
    """Start the MCP (Model Context Protocol) server.

    This command starts an MCP server that exposes verify-cbl tools
    for AI agents like Claude to use.

    MCP Tools:
        verify_cobol_java       - Verify COBOL/Java equivalence
        translate_cobol_statement - Translate COBOL to verified Java
        analyze_cobol_file      - Extract variables and statements

    Setup for Claude Desktop:
        Add to claude_desktop_config.json:

        {
          "mcpServers": {
            "verify-cbl": {
              "command": "verify-cbl",
              "args": ["mcp-server"]
            }
          }
        }

    Example usage in Claude:
        "Verify this COBOL matches the Java: COMPUTE TAX = AMT * 0.22"
        "Translate COMPUTE RESULT ROUNDED = X * Y to Java"
    """
    try:
        from verify_cbl.mcp import MCP_AVAILABLE
        if not MCP_AVAILABLE:
            raise ImportError("MCP not available")
    except ImportError:
        error_console.print(
            "[red]Error:[/red] MCP SDK required for MCP server.\n"
            "Install: [cyan]pip install verify-cbl[mcp][/cyan]"
        )
        raise typer.Exit(1)

    import asyncio
    from verify_cbl.mcp import main as mcp_main

    # Run the MCP server
    asyncio.run(mcp_main())


if __name__ == "__main__":
    app()
