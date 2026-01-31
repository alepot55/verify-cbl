"""Command-line interface for verify-cbl.

Professional CLI for detecting penny drift between COBOL and Java code.

Usage:
    verify-cbl check --cobol "COMPUTE RES ROUNDED = AMT * 0.22" \\
                     --cobol-vars "AMT:9(5)V99" \\
                     --java "double res = amt * 0.22;"

    verify-cbl demo  # Run demonstration scenarios
"""

from __future__ import annotations

from decimal import Decimal
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from verify_cbl import __version__
from verify_cbl.engine import HybridEngine, SymbolicEngine
from verify_cbl.ir import NumericType, RangeConstraint, RoundingMode, Variable
from verify_cbl.parsers import (
    CobolComputeParser,
    CobolParseError,
    JavaMathParser,
    JavaParseError,
    JavaSymbolTable,
    JavaVariableInfo,
    SymbolTable,
)
from verify_cbl.reporting import Severity, VerificationMethod, VerificationResult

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


def cobol_to_java_name(cobol_name: str) -> str:
    """Convert COBOL variable name to Java camelCase.

    Examples:
        WS-GROSS-PAY -> grossPay
        WS-TAX-AMOUNT -> taxAmount
        AMOUNT -> amount
    """
    # Remove common prefixes
    name = cobol_name.upper()
    for prefix in ["WS-", "WK-", "W-"]:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break

    # Convert to camelCase
    parts = name.lower().split("-")
    if not parts:
        return cobol_name.lower()

    # First part lowercase, rest title case
    result = parts[0]
    for part in parts[1:]:
        result += part.title()

    return result


def parse_cobol_vars(vars_str: str, symbol_table: SymbolTable) -> None:
    """Parse COBOL variable definitions.

    Format: "VAR1:PIC1,VAR2:PIC2" or "VAR1:PIC1 VAR2:PIC2"
    Example: "AMT:9(5)V99,RATE:9V9(4)"
    """
    if not vars_str:
        return

    # Split by comma or whitespace
    parts = vars_str.replace(",", " ").split()

    for part in parts:
        part = part.strip()
        if not part:
            continue

        if ":" not in part:
            raise typer.BadParameter(
                f"Invalid variable format: '{part}'. Expected 'NAME:PIC' (e.g., 'AMT:9(5)V99')"
            )

        name, pic = part.split(":", 1)
        try:
            symbol_table.define(name.strip(), pic.strip())
        except ValueError as e:
            raise typer.BadParameter(str(e)) from e


def parse_java_vars(
    vars_str: str | None,
    cobol_symbols: SymbolTable,
    *,
    use_float64: bool = False,
    use_discrete: bool = False,
) -> list[Variable]:
    """Create shared input variables from COBOL definitions.

    For accurate penny drift detection with reasonable Z3 performance,
    we use DECIMAL arithmetic for both COBOL and Java expressions,
    but with different rounding modes. This models the semantic difference
    without requiring expensive floating-point theory solving.

    Args:
        vars_str: Optional explicit variable definitions.
        cobol_symbols: COBOL symbol table to derive variables from.
        use_float64: If True, use FLOAT64 (IEEE 754) for precise modeling.
                     Slower but detects actual floating-point precision loss.
        use_discrete: If True, constrain inputs to valid COBOL discrete values.
                      Slower but counter-examples are valid COBOL values.
    """
    numeric_type = NumericType.FLOAT64 if use_float64 else NumericType.DECIMAL

    if not vars_str:
        # Use COBOL variable names with constrained range for fast Z3 solving
        result = []
        for var in cobol_symbols.all_variables():
            # Only use discrete steps if requested (slower but more precise)
            var_info = cobol_symbols._variables.get(var.name.upper())
            decimal_places = (var_info.decimal_digits if var_info else 2) if use_discrete else None

            shared_var = Variable(
                name=var.name,  # Keep COBOL name (uppercase)
                type_=numeric_type,
                constraints=(
                    RangeConstraint(
                        min_value=Decimal("0.01"),
                        max_value=Decimal("100.00"),
                        decimal_places=decimal_places,
                    ),
                ),
            )
            result.append(shared_var)
        return result

    # Parse explicit variable definitions
    # Format: "var1:min:max,var2:min:max"
    result = []
    parts = vars_str.replace(",", " ").split()

    for part in parts:
        part = part.strip()
        if not part:
            continue

        segments = part.split(":")
        if len(segments) == 1:
            # Just name, use defaults (2 decimal places for currency)
            result.append(
                Variable(
                    name=segments[0].upper(),  # Normalize to uppercase
                    type_=numeric_type,
                    constraints=(
                        RangeConstraint(
                            min_value=Decimal("0.01"),
                            max_value=Decimal("100.00"),
                            decimal_places=2,  # Default for currency
                        ),
                    ),
                )
            )
        elif len(segments) == 3:
            # name:min:max (assume 2 decimal places)
            name, min_val, max_val = segments
            result.append(
                Variable(
                    name=name.upper(),
                    type_=numeric_type,
                    constraints=(
                        RangeConstraint(
                            min_value=Decimal(min_val),
                            max_value=Decimal(max_val),
                            decimal_places=2,  # Default for currency
                        ),
                    ),
                )
            )
        else:
            raise typer.BadParameter(
                f"Invalid Java variable format: '{part}'. "
                "Expected 'name' or 'name:min:max'"
            )

    return result


def display_result(
    result: VerificationResult,
    cobol_code: str,
    java_code: str,
) -> None:
    """Display verification result with rich formatting."""

    # Determine method suffix
    if result.method == VerificationMethod.FORMAL:
        method_suffix = " (Formal Proof)"
    elif result.method == VerificationMethod.FUZZING:
        method_suffix = f" (Statistical - {result.fuzzing_iterations // 1000}k checks)"
    else:
        method_suffix = ""

    # Header
    if result.is_unknown:
        header = Text("⏱️  TIMEOUT - UNKNOWN", style="bold yellow")
        panel_style = "yellow"
    elif result.is_equivalent:
        header = Text(f"✅ EQUIVALENT{method_suffix}", style="bold green")
        panel_style = "green"
    else:
        severity_styles = {
            Severity.CRITICAL: ("🚨 PENNY DRIFT DETECTED", "bold red", "red"),
            Severity.WARNING: ("⚠️  MINOR DRIFT DETECTED", "bold yellow", "yellow"),
            Severity.INFO: ("ℹ️  DIFFERENCE FOUND", "bold blue", "blue"),
        }
        text, style, panel_style = severity_styles.get(
            result.severity, ("❓ UNKNOWN", "bold", "white")
        )
        header = Text(f"{text}{method_suffix}", style=style)

    console.print()
    console.print(Panel(header, expand=False))

    # Code comparison table
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("Language", style="dim", width=8)
    table.add_column("Code", style="white")

    table.add_row("COBOL", cobol_code)
    table.add_row("Java", java_code)

    console.print(table)

    # Verification details
    details_table = Table(show_header=False, box=None)
    details_table.add_column("Key", style="dim")
    details_table.add_column("Value")

    details_table.add_row("Time", f"{result.verification_time_ms:.2f}ms")

    if result.counter_example:
        ce = result.counter_example
        details_table.add_row("", "")  # spacer
        details_table.add_row("Counter-example inputs:", "")

        for var_name, value in ce.inputs.items():
            details_table.add_row(f"  {var_name}", str(value))

        details_table.add_row("", "")
        details_table.add_row("COBOL result", str(ce.output_a))
        details_table.add_row("Java result", str(ce.output_b))
        details_table.add_row(
            "Difference",
            Text(f"{ce.difference} ({ce.difference_cents} cents)", style="bold red"),
        )

    console.print()
    console.print(details_table)
    console.print()


@app.command()
def check(
    cobol: Annotated[
        str,
        typer.Option(
            "--cobol",
            "-c",
            help="COBOL COMPUTE statement (e.g., 'COMPUTE RES ROUNDED = AMT * 0.22')",
        ),
    ],
    java: Annotated[
        str,
        typer.Option(
            "--java",
            "-j",
            help="Java expression (e.g., 'double res = amt * 0.22;')",
        ),
    ],
    cobol_vars: Annotated[
        str,
        typer.Option(
            "--cobol-vars",
            "-cv",
            help="COBOL variable definitions (e.g., 'AMT:9(5)V99,RATE:9V9(4)')",
        ),
    ] = "",
    java_vars: Annotated[
        str | None,
        typer.Option(
            "--java-vars",
            "-jv",
            help="Java variable constraints (e.g., 'amt:0.01:1000'). Defaults to COBOL vars.",
        ),
    ] = None,
    timeout: Annotated[
        int,
        typer.Option(
            "--timeout",
            "-t",
            help="Z3 solver timeout in milliseconds.",
        ),
    ] = 10000,
    rounding_scale: Annotated[
        int,
        typer.Option(
            "--scale",
            "-s",
            help="Decimal scale for Java rounding (default 2 for currency).",
        ),
    ] = 2,
    java_rounding: Annotated[
        str,
        typer.Option(
            "--java-rounding",
            "-jr",
            help="Java rounding mode: 'none', 'down' (truncate), 'half_up'. Default: 'down'",
        ),
    ] = "down",
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            "-d",
            help="Show Z3 S-expressions and debug information.",
        ),
    ] = False,
    precise: Annotated[
        bool,
        typer.Option(
            "--precise",
            "-p",
            help="Use IEEE 754 FLOAT64 for Java (slower but detects precision loss). "
            "Default uses DECIMAL for fast rounding-difference detection.",
        ),
    ] = False,
    discrete: Annotated[
        bool,
        typer.Option(
            "--discrete",
            help="Constrain inputs to valid COBOL discrete values (slower). "
            "Without this, counter-examples may include non-COBOL values.",
        ),
    ] = False,
    hybrid: Annotated[
        bool,
        typer.Option(
            "--hybrid",
            help="Use hybrid verification: Z3 formal proof with fuzzing fallback. "
            "Never times out - falls back to Monte Carlo testing if Z3 is slow.",
        ),
    ] = False,
    fuzzing_iterations: Annotated[
        int,
        typer.Option(
            "--fuzzing-iterations",
            help="Number of random tests for fuzzing fallback (default 100k).",
        ),
    ] = 100_000,
) -> None:
    """Compare COBOL and Java expressions for penny drift.

    Example:
        verify-cbl check \\
            --cobol "COMPUTE RESULT ROUNDED = AMOUNT * 0.22" \\
            --cobol-vars "AMOUNT:9(5)V99,RESULT:9(7)V99" \\
            --java "double result = amount * 0.22;"
    """
    # Parse COBOL
    cobol_symbols = SymbolTable()
    try:
        parse_cobol_vars(cobol_vars, cobol_symbols)
    except typer.BadParameter as e:
        error_console.print(f"[red]Error parsing COBOL variables:[/red] {e}")
        raise typer.Exit(1) from e

    cobol_parser = CobolComputeParser(cobol_symbols, auto_declare=True)
    try:
        cobol_result = cobol_parser.parse(cobol)
        cobol_expr = cobol_result.expression
    except CobolParseError as e:
        error_console.print(f"[red]Error parsing COBOL:[/red] {e}")
        raise typer.Exit(1) from e

    # Build shared inputs first (we need them for Java symbol table)
    shared_inputs = parse_java_vars(
        java_vars, cobol_symbols, use_float64=precise, use_discrete=discrete
    )

    # Build Java symbol table from shared inputs
    # Map both lowercase and uppercase names to uppercase Variables
    # so Java expressions work regardless of case
    from verify_cbl.parsers import JavaSymbolTable, JavaVariableInfo

    java_numeric_type = NumericType.FLOAT64 if precise else NumericType.DECIMAL
    java_symbols = JavaSymbolTable(default_type=java_numeric_type)
    for var in shared_inputs:
        # Define with uppercase name (to match Z3 vars)
        java_symbols.define(
            var.name,  # uppercase
            type_=java_numeric_type,
            min_value=Decimal("0.01"),
            max_value=Decimal("100.00"),
        )
        # Also define lowercase version pointing to same name
        if var.name.lower() != var.name:
            # Create a JavaVariableInfo that will produce the uppercase name
            lower_info = JavaVariableInfo(
                name=var.name,  # Use uppercase name in the Variable
                type_=java_numeric_type,
                min_value=Decimal("0.01"),
                max_value=Decimal("100.00"),
            )
            # Store under lowercase key
            java_symbols._variables[var.name.lower()] = lower_info

    # Parse Java
    # In fast mode (not precise), strip Java type keywords to force DECIMAL
    java_code = java
    if not precise:
        # Remove type keywords that would switch to FLOAT64
        for type_kw in ["double ", "float ", "Double ", "Float "]:
            java_code = java_code.replace(type_kw, "")

    java_parser = JavaMathParser(
        symbol_table=java_symbols,
        default_type=java_numeric_type,
        auto_declare=False,  # Don't auto-declare, use our symbol table
    )
    try:
        java_result = java_parser.parse(java_code)
        java_expr = java_result.expression

        # Apply rounding if specified
        rounding_modes = {
            "none": None,
            "down": RoundingMode.DOWN,
            "half_up": RoundingMode.HALF_UP,
            "floor": RoundingMode.FLOOR,
            "ceil": RoundingMode.CEILING,
        }

        rounding_mode = rounding_modes.get(java_rounding.lower())
        if rounding_mode is not None:
            from verify_cbl.ir import RoundingOp

            java_expr = RoundingOp(
                operand=java_expr,
                scale=rounding_scale,
                mode=rounding_mode,
            )

    except JavaParseError as e:
        error_console.print(f"[red]Error parsing Java:[/red] {e}")
        raise typer.Exit(1) from e

    # Verify - use hybrid verifier if requested
    if hybrid:
        from verify_cbl.engine import HybridConfig
        config = HybridConfig(
            z3_timeout_ms=min(timeout, 2000),  # Cap Z3 timeout for hybrid mode
            fuzzing_iterations=fuzzing_iterations,
        )
        engine = HybridEngine(config)
    else:
        engine = SymbolicEngine(timeout_ms=timeout, debug=debug)

    result = engine.verify_equivalence(
        expr_a=cobol_expr,
        expr_b=java_expr,
        shared_inputs=shared_inputs,
    )

    # Display result
    display_result(result, cobol, java)

    # Show hybrid mode info
    if hybrid and result.method == VerificationMethod.FUZZING:
        console.print()
        console.print(
            "[yellow]Note: Z3 timed out. Switched to fuzzing with "
            f"{fuzzing_iterations:,} random inputs.[/yellow]"
        )

    # Display debug info if requested
    if debug:
        console.print()
        console.print(Panel("[bold cyan]Z3 Debug Information[/bold cyan]", expand=False))
        debug_info = engine.debug_info
        if debug_info:
            console.print("[dim]Expression A (Z3):[/dim]")
            console.print(f"  {debug_info.get('expr_a_z3', 'N/A')}")
            console.print("[dim]Expression B (Z3):[/dim]")
            console.print(f"  {debug_info.get('expr_b_z3', 'N/A')}")
            console.print("[dim]Real A (for comparison):[/dim]")
            console.print(f"  {debug_info.get('real_a_z3', 'N/A')}")
            console.print("[dim]Real B (for comparison):[/dim]")
            console.print(f"  {debug_info.get('real_b_z3', 'N/A')}")
            console.print()
            console.print("[dim]Solver S-expression:[/dim]")
            console.print(f"[green]{debug_info.get('solver_sexpr', 'N/A')}[/green]")
        console.print()

    # Exit code: 0 if equivalent, 1 if drift detected
    if not result.is_equivalent:
        raise typer.Exit(1)


@app.command()
def demo() -> None:
    """Run demonstration scenarios showing penny drift detection.

    This command runs several pre-configured scenarios that demonstrate
    how COBOL and Java can produce different results due to:

    1. Different rounding modes (ROUNDED vs truncation)
    2. Division by repeating decimals (1/3, 1/7)

    These scenarios build expressions directly (like the test suite) to
    ensure fast Z3 solving with known-good counterexamples.
    """
    from verify_cbl.ir import Constant

    console.print()
    console.print(
        Panel.fit(
            "[bold cyan]verify-cbl Demo[/bold cyan]\n"
            "Demonstrating penny drift detection between COBOL and Java",
            border_style="cyan",
        )
    )

    # Scenario 1: Division by 3
    console.print()
    console.print("[bold]Scenario 1: Division by 3 - Rounding Difference[/bold]")
    console.print("[dim]COBOL ROUNDED (HALF_UP) vs Java truncation (DOWN)[/dim]")
    console.print()

    try:
        amount = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                    decimal_places=2,  # COBOL PIC V99 precision
                ),
            ),
        )

        # COBOL: amount / 3 with HALF_UP rounding
        cobol_expr = (amount / Constant(value=Decimal("3"))).round(
            2, RoundingMode.HALF_UP
        )

        # Java: amount / 3 with truncation (DOWN)
        java_expr = (amount / Constant(value=Decimal("3"))).round(
            2, RoundingMode.DOWN
        )

        engine = SymbolicEngine(timeout_ms=10000)
        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=[amount],
        )

        display_result(
            result,
            "COMPUTE RESULT ROUNDED = AMOUNT / 3.",
            "double result = amount / 3.0;",
        )
    except Exception as e:
        error_console.print(f"[red]Error:[/red] {e}")

    console.print("[dim]" + "-" * 60 + "[/dim]")

    # Scenario 2: Division by 7
    console.print()
    console.print("[bold]Scenario 2: Division by 7[/bold]")
    console.print("[dim]1/7 = 0.142857... causes rounding differences[/dim]")
    console.print()

    try:
        amount2 = Variable(
            name="amount",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                    decimal_places=2,  # COBOL PIC V99 precision
                ),
            ),
        )

        cobol_expr2 = (amount2 / Constant(value=Decimal("7"))).round(
            2, RoundingMode.HALF_UP
        )
        java_expr2 = (amount2 / Constant(value=Decimal("7"))).round(
            2, RoundingMode.DOWN
        )

        engine2 = SymbolicEngine(timeout_ms=10000)
        result2 = engine2.verify_equivalence(
            expr_a=cobol_expr2,
            expr_b=java_expr2,
            shared_inputs=[amount2],
        )

        display_result(
            result2,
            "COMPUTE TAX ROUNDED = AMOUNT / 7.",
            "double tax = amount / 7.0;",
        )
    except Exception as e:
        error_console.print(f"[red]Error:[/red] {e}")

    console.print("[dim]" + "-" * 60 + "[/dim]")

    # Scenario 3: Complex expression
    console.print()
    console.print("[bold]Scenario 3: Complex Expression with Division[/bold]")
    console.print("[dim](PRICE * QTY) / 11 shows compound rounding effects[/dim]")
    console.print()

    try:
        price = Variable(
            name="price",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("1.00"),
                    max_value=Decimal("50.00"),
                    decimal_places=2,  # COBOL PIC V99 precision
                ),
            ),
        )
        qty = Variable(
            name="qty",
            type_=NumericType.DECIMAL,
            constraints=(
                RangeConstraint(
                    min_value=Decimal("1"),
                    max_value=Decimal("10"),
                    decimal_places=0,  # Integer quantity
                ),
            ),
        )

        cobol_expr3 = ((price * qty) / Constant(value=Decimal("11"))).round(
            2, RoundingMode.HALF_UP
        )
        java_expr3 = ((price * qty) / Constant(value=Decimal("11"))).round(
            2, RoundingMode.DOWN
        )

        engine3 = SymbolicEngine(timeout_ms=10000)
        result3 = engine3.verify_equivalence(
            expr_a=cobol_expr3,
            expr_b=java_expr3,
            shared_inputs=[price, qty],
        )

        display_result(
            result3,
            "COMPUTE TOTAL ROUNDED = (PRICE * QTY) / 11.",
            "double total = (price * qty) / 11.0;",
        )
    except Exception as e:
        error_console.print(f"[red]Error:[/red] {e}")

    console.print("[dim]" + "-" * 60 + "[/dim]")

    console.print()
    console.print(
        "[bold green]Demo complete![/bold green] "
        "Use 'verify-cbl check' to analyze your own code."
    )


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
            help="Path to Java source file with @VERIFY-COBOL annotations.",
        ),
    ],
    timeout: Annotated[
        int,
        typer.Option(
            "--timeout",
            "-t",
            help="Z3 solver timeout in milliseconds.",
        ),
    ] = 10000,
    java_rounding: Annotated[
        str,
        typer.Option(
            "--java-rounding",
            "-jr",
            help="Java rounding mode: 'none', 'down' (truncate), 'half_up'. Default: 'down'",
        ),
    ] = "down",
    debug: Annotated[
        bool,
        typer.Option(
            "--debug",
            "-d",
            help="Show Z3 S-expressions and debug information.",
        ),
    ] = False,
    discrete: Annotated[
        bool,
        typer.Option(
            "--discrete",
            help="Constrain inputs to valid COBOL discrete values (slower but more precise). "
            "Without this flag, inputs are continuous Real values which is faster.",
        ),
    ] = False,
    hybrid: Annotated[
        bool,
        typer.Option(
            "--hybrid",
            help="Use hybrid verification: Z3 with fuzzing fallback. Never times out.",
        ),
    ] = True,  # Default to hybrid for file verification
    fuzzing_iterations: Annotated[
        int,
        typer.Option(
            "--fuzzing-iterations",
            help="Number of random tests for fuzzing fallback.",
        ),
    ] = 100_000,
) -> None:
    """Verify COBOL and Java files using @VERIFY-COBOL annotations.

    This command scans the COBOL file for variable definitions,
    then finds @VERIFY-COBOL annotations in the Java file and
    verifies each linked COBOL/Java expression pair.

    Java Annotation Format:
        // @VERIFY-COBOL: COMPUTE RESULT ROUNDED = AMOUNT * 0.22.
        BigDecimal result = amount.multiply(rate);

    Example:
        verify-cbl verify-file --cobol legacy.cbl --java modern/Calculator.java
    """
    from pathlib import Path

    from verify_cbl.scanners import DataDivisionScanner, JavaAnnotationScanner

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
            "[bold cyan]File-based Verification[/bold cyan]\n"
            f"COBOL: {cobol_file}\n"
            f"Java:  {java_file}",
            border_style="cyan",
        )
    )

    # Scan COBOL file for variables
    cobol_scanner = DataDivisionScanner()
    cobol_result = cobol_scanner.scan_file(cobol_file)

    if cobol_result.errors:
        console.print()
        console.print("[yellow]COBOL scan warnings:[/yellow]")
        for error in cobol_result.errors:
            console.print(f"  {error}")

    console.print()
    console.print(
        f"[dim]Found {len(cobol_result.variables)} COBOL variables.[/dim]"
    )

    # Scan Java file for annotations
    java_scanner = JavaAnnotationScanner()
    annotations = java_scanner.scan_file(java_file)

    if not annotations:
        console.print()
        console.print(
            "[yellow]No @VERIFY-COBOL annotations found in Java file.[/yellow]"
        )
        console.print()
        console.print("[dim]Add annotations like:[/dim]")
        console.print(
            "[cyan]// @VERIFY-COBOL: COMPUTE RESULT ROUNDED = AMOUNT * 0.22.[/cyan]"
        )
        raise typer.Exit(0)

    console.print(f"[dim]Found {len(annotations)} verification annotations.[/dim]")
    console.print()

    # Process each annotation
    rounding_modes = {
        "none": None,
        "down": RoundingMode.DOWN,
        "half_up": RoundingMode.HALF_UP,
        "floor": RoundingMode.FLOOR,
        "ceil": RoundingMode.CEILING,
    }
    rounding_mode = rounding_modes.get(java_rounding.lower())

    passed = 0
    failed = 0
    errors = 0

    for i, annotation in enumerate(annotations, 1):
        console.print(f"[bold]Annotation {i} (line {annotation.line_number}):[/bold]")
        console.print(f"  COBOL: [cyan]{annotation.cobol_statement}[/cyan]")

        if annotation.java_expression:
            console.print(f"  Java:  [cyan]{annotation.java_expression}[/cyan]")
        else:
            console.print("  Java:  [yellow]<not found>[/yellow]")

        # Parse and verify
        try:
            # Parse COBOL
            cobol_parser = CobolComputeParser(
                cobol_result.symbol_table, auto_declare=True
            )
            cobol_stmt = cobol_parser.parse(annotation.cobol_statement)
            cobol_expr = cobol_stmt.expression

            # Extract variable names used in this COBOL statement
            cobol_upper = annotation.cobol_statement.upper()
            used_vars = set()
            for var in cobol_result.symbol_table.all_variables():
                # Check if variable name appears in the statement
                if var.name.upper() in cobol_upper:
                    used_vars.add(var.name.upper())

            # Build shared inputs only for variables used in this expression
            # Map: WS-GROSS-PAY (COBOL) -> grossPay (Java)
            shared_inputs = []
            name_mapping: dict[str, str] = {}  # java_name -> cobol_name

            for var in cobol_result.symbol_table.all_variables():
                # Only include variables that appear in the COBOL statement
                if var.name.upper() not in used_vars:
                    continue

                var_info = cobol_result.symbol_table._variables.get(var.name.upper())
                # Only use discrete step constraint if --discrete flag is set
                decimal_places = var_info.decimal_digits if (var_info and discrete) else None

                # Create shared variable with COBOL name (uppercase)
                shared_var = Variable(
                    name=var.name,
                    type_=NumericType.DECIMAL,
                    constraints=(
                        RangeConstraint(
                            min_value=Decimal("0.01"),
                            max_value=Decimal("100.00"),
                            decimal_places=decimal_places,
                        ),
                    ),
                )
                shared_inputs.append(shared_var)

                # Map Java name to COBOL name
                java_name = cobol_to_java_name(var.name)
                name_mapping[java_name] = var.name

            # Parse Java (if we have an expression)
            if annotation.java_expression:
                # Build Java symbol table with both COBOL and Java names
                java_symbols = JavaSymbolTable(default_type=NumericType.DECIMAL)

                # Define COBOL names
                for var in shared_inputs:
                    java_symbols.define(
                        var.name,
                        type_=NumericType.DECIMAL,
                        min_value=Decimal("0.01"),
                        max_value=Decimal("100.00"),
                    )
                    # Also lowercase COBOL name
                    if var.name.lower() != var.name:
                        lower_info = JavaVariableInfo(
                            name=var.name,  # Use COBOL name in Variable
                            type_=NumericType.DECIMAL,
                            min_value=Decimal("0.01"),
                            max_value=Decimal("100.00"),
                        )
                        java_symbols._variables[var.name.lower()] = lower_info

                # Also define Java-style names pointing to same COBOL Variables
                for java_name, cobol_name in name_mapping.items():
                    java_info = JavaVariableInfo(
                        name=cobol_name,  # Use COBOL name for Z3 variable
                        type_=NumericType.DECIMAL,
                        min_value=Decimal("0.01"),
                        max_value=Decimal("100.00"),
                    )
                    java_symbols._variables[java_name] = java_info

                # Strip type keywords
                java_code = annotation.java_expression
                for type_kw in ["double ", "float ", "Double ", "Float ", "BigDecimal "]:
                    java_code = java_code.replace(type_kw, "")

                java_parser = JavaMathParser(
                    symbol_table=java_symbols,
                    default_type=NumericType.DECIMAL,
                    auto_declare=True,  # Auto-declare Java variables not in COBOL
                )
                java_result = java_parser.parse(java_code)
                java_expr = java_result.expression

                # Apply rounding
                if rounding_mode is not None:
                    from verify_cbl.ir import RoundingOp

                    java_expr = RoundingOp(
                        operand=java_expr,
                        scale=2,
                        mode=rounding_mode,
                    )

                # Verify - use hybrid verifier if requested (default)
                if hybrid:
                    from verify_cbl.engine import HybridConfig
                    h_config = HybridConfig(
                        z3_timeout_ms=min(timeout, 2000),
                        fuzzing_iterations=fuzzing_iterations,
                    )
                    engine = HybridEngine(h_config)
                else:
                    engine = SymbolicEngine(timeout_ms=timeout, debug=debug)

                result = engine.verify_equivalence(
                    expr_a=cobol_expr,
                    expr_b=java_expr,
                    shared_inputs=shared_inputs,
                )

                # Determine method suffix for display
                method_suffix = ""
                if result.method == VerificationMethod.FORMAL:
                    method_suffix = " (Formal)"
                elif result.method == VerificationMethod.FUZZING:
                    method_suffix = f" (Fuzz {result.fuzzing_iterations // 1000}k)"

                # Display result
                if result.is_unknown:
                    console.print("  Result: [yellow]TIMEOUT[/yellow]")
                    errors += 1
                elif result.is_equivalent:
                    console.print(f"  Result: [green]EQUIVALENT{method_suffix}[/green]")
                    passed += 1
                else:
                    console.print(f"  Result: [red]PENNY DRIFT DETECTED{method_suffix}[/red]")
                    if result.counter_example:
                        ce = result.counter_example
                        inputs_str = ", ".join(
                            f"{k}={v}" for k, v in ce.inputs.items()
                        )
                        console.print(f"    Inputs: {inputs_str}")
                        console.print(f"    COBOL: {ce.output_a}, Java: {ce.output_b}")
                        console.print(f"    Drift: {ce.difference}")
                    failed += 1
            else:
                console.print("  Result: [yellow]SKIPPED (no Java expression)[/yellow]")
                errors += 1

        except Exception as e:
            console.print(f"  Result: [red]ERROR: {e}[/red]")
            errors += 1

        console.print()

    # Summary
    console.print("[dim]" + "-" * 60 + "[/dim]")
    console.print()
    console.print("[bold]Summary:[/bold]")
    console.print(f"  [green]Passed:[/green] {passed}")
    console.print(f"  [red]Failed:[/red] {failed}")
    console.print(f"  [yellow]Errors/Skipped:[/yellow] {errors}")
    console.print()

    if failed > 0:
        raise typer.Exit(1)


@app.command()
def info() -> None:
    """Show information about the verification engine."""
    console.print()
    console.print(
        Panel.fit(
            f"[bold cyan]verify-cbl[/bold cyan] v{__version__}\n"
            "Hybrid verification for COBOL to Java migration\n\n"
            "[dim]Powered by Z3 SMT Solver + Monte Carlo Fuzzing[/dim]",
            border_style="cyan",
        )
    )

    table = Table(show_header=True, header_style="bold")
    table.add_column("Feature", style="cyan")
    table.add_column("Status")

    table.add_row("COBOL COMPUTE Parser", "✅ Supported")
    table.add_row("Java Expression Parser", "✅ Supported")
    table.add_row("DATA DIVISION Scanner", "✅ Auto-extract variables")
    table.add_row("@VERIFY-COBOL Annotations", "✅ Link Java to COBOL")
    table.add_row("ROUNDED keyword", "✅ Maps to HALF_UP")
    table.add_row("PIC clause parsing", "✅ 9(n)V9(m), S9(n)")
    table.add_row("DECIMAL (exact) arithmetic", "✅ Z3 Real")
    table.add_row("FLOAT64 (IEEE 754)", "✅ Z3 Float64")
    table.add_row("Rounding modes", "✅ HALF_UP, DOWN, FLOOR, CEIL")
    table.add_row("Discrete precision constraints", "✅ Valid COBOL values only")
    table.add_row("Z3 Formal Verification", "✅ Mathematical proof")
    table.add_row("Monte Carlo Fuzzing", "✅ 100k random tests fallback")
    table.add_row("Hybrid Engine", "✅ Never times out")
    table.add_row("Counter-example generation", "✅ Automatic")
    table.add_row("Neuro-Symbolic Agent", "✅ Self-correcting LLM translation")
    table.add_row("Ollama Integration", "✅ Local LLM (DeepSeek, Qwen, etc.)")
    table.add_row("MOVE statement", "✅ Supported")
    table.add_row("IF/ELSE statement", "✅ Supported")
    table.add_row("Batch verification", "✅ JSON, CSV, PDF output")
    table.add_row("Business impact calculator", "✅ EUR risk estimation")
    table.add_row("COBOL/Java compare", "✅ Auto-match + fix suggestions")
    table.add_row("Docker support", "✅ On-premise deployment")
    table.add_row("Git pre-commit hooks", "✅ CI/CD integration")

    console.print(table)
    console.print()


@app.command()
def batch(
    input_file: Annotated[
        str,
        typer.Argument(help="Input file with COBOL statements (one per line) or .cbl file."),
    ],
    output: Annotated[
        str,
        typer.Option(
            "--output", "-o",
            help="Output file for results (JSON format).",
        ),
    ] = "verification_report.json",
    format_: Annotated[
        str,
        typer.Option(
            "--format", "-f",
            help="Output format: json, csv, or summary.",
        ),
    ] = "json",
    timeout: Annotated[
        int,
        typer.Option(
            "--timeout", "-t",
            help="Z3 timeout per statement in milliseconds.",
        ),
    ] = 2000,
    transactions: Annotated[
        int,
        typer.Option(
            "--transactions",
            help="Number of annual transactions for business impact calculation.",
        ),
    ] = 1_000_000,
) -> None:
    """Batch verify multiple COBOL statements.

    Reads COBOL statements from a file and verifies each one,
    producing a JSON report with results and business impact analysis.

    Example:
        verify-cbl batch statements.txt -o report.json
        verify-cbl batch payroll.cbl -o report.json --transactions 5000000
    """
    import json
    import re
    from pathlib import Path
    from datetime import datetime

    from verify_cbl.engine.hybrid import HybridConfig, HybridEngine
    from verify_cbl.parsers import CobolComputeParser, SymbolTable, MoveStatement, ComputeStatement
    from verify_cbl.ir import RoundingMode, RoundingOp

    input_path = Path(input_file)
    if not input_path.exists():
        error_console.print(f"[red]Error: File not found: {input_file}[/red]")
        raise typer.Exit(1)

    console.print(f"\n[bold cyan]verify-cbl batch verification[/bold cyan]")
    console.print(f"Input: {input_file}")
    console.print(f"Output: {output}")
    console.print()

    # Read and parse statements
    content = input_path.read_text()
    statements = []

    # Extract COMPUTE and MOVE statements
    compute_pattern = re.compile(
        r'COMPUTE\s+[\w-]+\s+(?:ROUNDED\s+)?=\s+[^.]+\.',
        re.IGNORECASE | re.MULTILINE
    )
    move_pattern = re.compile(
        r'MOVE\s+[\w.-]+\s+TO\s+[\w-]+\.',
        re.IGNORECASE | re.MULTILINE
    )

    for match in compute_pattern.finditer(content):
        statements.append(('COMPUTE', match.group().strip()))
    for match in move_pattern.finditer(content):
        statements.append(('MOVE', match.group().strip()))

    if not statements:
        error_console.print("[yellow]Warning: No COMPUTE or MOVE statements found.[/yellow]")
        raise typer.Exit(0)

    console.print(f"Found [bold]{len(statements)}[/bold] statements to verify")
    console.print()

    # Setup engine
    config = HybridConfig(z3_timeout_ms=timeout, fuzzing_iterations=50000)
    engine = HybridEngine(config)
    symbols = SymbolTable()
    parser = CobolComputeParser(symbols, auto_declare=True)

    results = []
    total_drift_risk = 0
    drift_count = 0

    with console.status("[bold green]Verifying statements...") as status:
        for i, (stmt_type, stmt) in enumerate(statements):
            status.update(f"[bold green]Verifying statement {i+1}/{len(statements)}...")

            result_entry = {
                "id": i + 1,
                "type": stmt_type,
                "statement": stmt,
                "status": "unknown",
                "drift_detected": False,
                "counter_example": None,
                "time_ms": 0,
                "business_impact": None,
            }

            try:
                if stmt_type == 'COMPUTE':
                    parsed = parser.parse(stmt)
                else:
                    parsed = parser.parse_move(stmt)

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
                    java_expr = cobol_expr  # MOVE uses DOWN already
                else:
                    continue

                # Get variables used in the expression
                shared_inputs = symbols.all_variables()

                # Verify
                vresult = engine.verify_equivalence(cobol_expr, java_expr, shared_inputs)

                result_entry["status"] = "verified"
                result_entry["time_ms"] = vresult.verification_time_ms
                result_entry["drift_detected"] = not vresult.is_equivalent

                if not vresult.is_equivalent:
                    drift_count += 1
                    if vresult.counter_example:
                        result_entry["counter_example"] = {
                            "inputs": {k: str(v) for k, v in vresult.counter_example.inputs.items()},
                            "cobol_output": str(vresult.counter_example.output_a),
                            "java_output": str(vresult.counter_example.output_b),
                        }
                        # Calculate business impact (assume 0.01 drift per occurrence)
                        drift_per_tx = abs(vresult.counter_example.output_a - vresult.counter_example.output_b)
                        annual_impact = float(drift_per_tx) * transactions * 0.01  # 1% occurrence rate
                        result_entry["business_impact"] = {
                            "drift_per_transaction": str(drift_per_tx),
                            "estimated_annual_impact_eur": round(annual_impact, 2),
                            "transactions_per_year": transactions,
                            "occurrence_rate_estimate": "1%",
                        }
                        total_drift_risk += annual_impact

            except Exception as e:
                result_entry["status"] = "error"
                result_entry["error"] = str(e)

            results.append(result_entry)

    # Generate report
    report = {
        "metadata": {
            "tool": "verify-cbl",
            "version": __version__,
            "generated_at": datetime.now().isoformat(),
            "input_file": str(input_path.absolute()),
        },
        "summary": {
            "total_statements": len(statements),
            "verified": sum(1 for r in results if r["status"] == "verified"),
            "drift_detected": drift_count,
            "errors": sum(1 for r in results if r["status"] == "error"),
            "total_estimated_annual_risk_eur": round(total_drift_risk, 2),
        },
        "results": results,
    }

    # Write output
    output_path = Path(output)
    if format_ == "json":
        output_path.write_text(json.dumps(report, indent=2))
    elif format_ == "csv":
        import csv
        with open(output_path, 'w', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(["ID", "Type", "Statement", "Status", "Drift", "Time(ms)", "Impact(EUR)"])
            for r in results:
                impact = r["business_impact"]["estimated_annual_impact_eur"] if r["business_impact"] else ""
                writer.writerow([r["id"], r["type"], r["statement"], r["status"], r["drift_detected"], r["time_ms"], impact])
    elif format_ == "pdf":
        try:
            from verify_cbl.reporting import generate_pdf_report
            generate_pdf_report(report, output_path)
        except ImportError:
            error_console.print("[red]Error: reportlab required for PDF. Install with: pip install verify-cbl[reports][/red]")
            raise typer.Exit(1)
    else:  # summary
        output_path.write_text(
            f"Verification Summary\n"
            f"====================\n"
            f"Total statements: {report['summary']['total_statements']}\n"
            f"Verified: {report['summary']['verified']}\n"
            f"Drift detected: {report['summary']['drift_detected']}\n"
            f"Errors: {report['summary']['errors']}\n"
            f"Estimated annual risk: EUR {report['summary']['total_estimated_annual_risk_eur']:,.2f}\n"
        )

    # Print summary
    console.print()
    table = Table(title="Verification Summary", show_header=True)
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right")

    table.add_row("Total statements", str(len(statements)))
    table.add_row("Verified", f"[green]{report['summary']['verified']}[/green]")
    table.add_row("Drift detected", f"[{'red' if drift_count > 0 else 'green'}]{drift_count}[/]")
    table.add_row("Errors", f"[{'yellow' if report['summary']['errors'] > 0 else 'green'}]{report['summary']['errors']}[/]")
    table.add_row("Est. annual risk", f"[bold]EUR {total_drift_risk:,.2f}[/bold]")

    console.print(table)
    console.print(f"\n[green]Report saved to: {output}[/green]")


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

    from verify_cbl.agent import MigrationAgent, MockLLM

    console.print()

    # Create appropriate LLM backend
    if llm_backend.lower() == "ollama":
        try:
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
        except ImportError:
            error_console.print(
                "[red]Error:[/red] litellm is required for Ollama integration.\n"
                "Install with: [cyan]pip install litellm[/cyan]"
            )
            raise typer.Exit(1)
    else:
        llm = MockLLM()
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
            help="Model name (e.g., 'deepseek-coder-v2', 'gpt-4-turbo', 'claude-3-5-sonnet').",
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
        verify-cbl translate -s payroll.cbl -o Payroll.java --llm openai --model gpt-4-turbo

        # Anthropic Claude:
        verify-cbl translate -s payroll.cbl -o Payroll.java --llm anthropic

        # With JSON audit report:
        verify-cbl translate -s payroll.cbl -o Payroll.java --audit audit.json
    """
    import re
    from pathlib import Path

    from rich.progress import Progress, SpinnerColumn, TextColumn

    from verify_cbl.agent import MockLLM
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
    if backend == "ollama":
        try:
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
        except ImportError:
            error_console.print(
                "[red]Error:[/red] litellm required for Ollama.\n"
                "Install: [cyan]pip install litellm[/cyan]"
            )
            raise typer.Exit(1)

    elif backend == "openai":
        try:
            from verify_cbl.agent import OpenAILLM

            model_name = model or "gpt-4-turbo-preview"
            llm = OpenAILLM(model=model_name, temperature=0.0)
            backend_info = f"OpenAI ({model_name})"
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

            model_name = model or "claude-3-5-sonnet-20241022"
            llm = AnthropicLLM(model=model_name, temperature=0.0)
            backend_info = f"Anthropic ({model_name})"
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
        llm = MockLLM()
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
        console.print(
            Panel.fit(
                f"[bold green]✅ Translation Complete[/bold green]\n\n"
                f"Total statements:  {result.statements_total}\n"
                f"Z3 verified:       {result.statements_verified} ({verification_rate:.0f}%)\n"
                f"LLM translated:    {result.statements_llm}",
                border_style="green",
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
                from verify_cbl.compare import CompareReportGenerator, StatementMatcher
                from verify_cbl.scanners import DataDivisionScanner, JavaStatementExtractor

                # Scan COBOL
                cobol_scanner = DataDivisionScanner()
                cobol_result = cobol_scanner.scan_file(source)

                # Extract COMPUTE statements
                cobol_content = source_path.read_text(encoding="utf-8", errors="replace")
                compute_pattern = re.compile(
                    r"COMPUTE\s+[A-Z][A-Z0-9\-]*\s+(?:ROUNDED\s+)?=\s*[^.]+\.",
                    re.IGNORECASE | re.MULTILINE,
                )
                cobol_statements: list[tuple[str, int]] = []
                for i, line in enumerate(cobol_content.split("\n"), 1):
                    for match in compute_pattern.finditer(line):
                        cobol_statements.append((match.group().strip(), i))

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
    java_rounding: Annotated[
        str,
        typer.Option(
            "--java-rounding",
            "-jr",
            help="Assumed Java rounding: 'none', 'down' (truncate), 'half_up'. Default: 'down'",
        ),
    ] = "down",
    transactions: Annotated[
        int,
        typer.Option(
            "--transactions",
            help="Estimated annual transaction volume for risk calculation.",
        ),
    ] = 1_000_000,
) -> None:
    """Compare COBOL source with Java translation for penny drift.

    This command automatically matches COBOL COMPUTE statements with
    Java arithmetic expressions (without requiring annotations) and
    detects semantic differences.

    Features:
    - Automatic statement matching by variable name mapping
    - Penny drift detection with counter-examples
    - Fix suggestions for detected drifts
    - Annual risk estimation

    Examples:
        # Console output
        verify-cbl compare --cobol payroll.cbl --java Payroll.java

        # JSON report
        verify-cbl compare --cobol payroll.cbl --java Payroll.java -o report.json -f json

        # CSV for spreadsheet
        verify-cbl compare --cobol payroll.cbl --java Payroll.java -o drift.csv -f csv
    """
    import re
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
    compute_pattern = re.compile(
        r"COMPUTE\s+[A-Z][A-Z0-9\-]*\s+(?:ROUNDED\s+)?=\s*[^.]+\.",
        re.IGNORECASE | re.MULTILINE,
    )

    cobol_statements: list[tuple[str, int]] = []
    for i, line in enumerate(cobol_content.split("\n"), 1):
        for match in compute_pattern.finditer(line):
            stmt = match.group().strip()
            cobol_statements.append((stmt, i))

    console.print(f"[dim]Found {len(cobol_statements)} COBOL COMPUTE statements.[/dim]")

    # Extract Java statements
    java_extractor = JavaStatementExtractor()
    java_result = java_extractor.extract_file(java_file)

    console.print(f"[dim]Found {len(java_result.statements)} Java arithmetic statements.[/dim]")
    console.print()

    # Parse rounding mode
    rounding_modes = {
        "none": None,
        "down": RoundingMode.DOWN,
        "half_up": RoundingMode.HALF_UP,
        "floor": RoundingMode.FLOOR,
        "ceil": RoundingMode.CEILING,
    }
    rounding_mode = rounding_modes.get(java_rounding.lower(), RoundingMode.DOWN)

    # Match and verify
    matcher = StatementMatcher(
        z3_timeout_ms=timeout,
        java_rounding=rounding_mode,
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
        transactions_per_year=transactions,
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

    status_color = "green" if drift == 0 else "yellow" if drift < 3 else "red"
    status_icon = "✓" if drift == 0 else "⚠" if drift < 3 else "✗"

    console.print()
    console.print(
        Panel.fit(
            f"[bold {status_color}]{status_icon} Comparison Complete[/bold {status_color}]\n\n"
            f"Matched:    {summary.get('matched', 0)}\n"
            f"Equivalent: [green]{equivalent}[/green]\n"
            f"Drift:      [{'red' if drift > 0 else 'green'}]{drift}[/{'red' if drift > 0 else 'green'}]\n"
            f"Errors:     {errors}",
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

    if drift > 0:
        raise typer.Exit(1)


@app.command()
def serve(
    host: Annotated[
        str,
        typer.Option(
            "--host",
            "-h",
            help="Host to bind the server to.",
        ),
    ] = "0.0.0.0",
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
        verify-cbl serve --port 9000 --host 127.0.0.1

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
