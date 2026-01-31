"""MCP (Model Context Protocol) server for verify-cbl.

Exposes verification tools for AI agents like Claude to use for
COBOL to Java migration assistance.

Usage:
    # Add to Claude Desktop config:
    {
      "mcpServers": {
        "verify-cbl": {
          "command": "python",
          "args": ["-m", "verify_cbl.mcp"]
        }
      }
    }

    # Or run standalone:
    python -m verify_cbl.mcp
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import tempfile
from decimal import Decimal
from pathlib import Path
from typing import Any

# Lazy import MCP SDK
try:
    from mcp.server import Server
    from mcp.server.stdio import stdio_server
    from mcp.types import (
        Tool,
        TextContent,
        CallToolResult,
    )
    MCP_AVAILABLE = True
except ImportError:
    MCP_AVAILABLE = False

from verify_cbl import __version__
from verify_cbl.engine import HybridConfig, HybridEngine
from verify_cbl.ir import NumericType, RangeConstraint, RoundingMode, Variable
from verify_cbl.parsers import (
    CobolComputeParser,
    JavaMathParser,
    JavaSymbolTable,
    JavaVariableInfo,
    SymbolTable,
)


def cobol_to_java_name(cobol_name: str) -> str:
    """Convert COBOL variable name to Java camelCase."""
    name = cobol_name.upper()
    for prefix in ["WS-", "WK-", "W-"]:
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    parts = name.lower().split("-")
    if not parts:
        return cobol_name.lower()
    result = parts[0]
    for part in parts[1:]:
        result += part.title()
    return result


def parse_cobol_vars(vars_str: str, symbol_table: SymbolTable) -> None:
    """Parse COBOL variable definitions."""
    if not vars_str:
        return
    parts = vars_str.replace(",", " ").split()
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"Invalid variable format: '{part}'")
        name, pic = part.split(":", 1)
        symbol_table.define(name.strip(), pic.strip())


async def verify_cobol_java(
    cobol_statement: str,
    java_expression: str,
    cobol_vars: str = "",
    java_rounding: str = "down",
) -> dict[str, Any]:
    """Verify equivalence between COBOL and Java code.

    Args:
        cobol_statement: COBOL COMPUTE statement (e.g., 'COMPUTE RESULT ROUNDED = AMOUNT * 0.22.')
        java_expression: Java expression (e.g., 'double result = amount * 0.22;')
        cobol_vars: Variable definitions (e.g., 'AMOUNT:9(5)V99')
        java_rounding: Rounding mode ('none', 'down', 'half_up')

    Returns:
        Verification result with equivalence status and counter-example if drift detected
    """
    try:
        # Parse COBOL
        cobol_symbols = SymbolTable()
        parse_cobol_vars(cobol_vars, cobol_symbols)

        cobol_parser = CobolComputeParser(cobol_symbols, auto_declare=True)
        cobol_result = cobol_parser.parse(cobol_statement)
        cobol_expr = cobol_result.expression

        # Build shared inputs
        shared_inputs = []
        for var in cobol_symbols.all_variables():
            shared_var = Variable(
                name=var.name,
                type_=NumericType.DECIMAL,
                constraints=(
                    RangeConstraint(
                        min_value=Decimal("0.01"),
                        max_value=Decimal("100.00"),
                    ),
                ),
            )
            shared_inputs.append(shared_var)

        # Build Java symbol table
        java_symbols = JavaSymbolTable(default_type=NumericType.DECIMAL)
        for var in shared_inputs:
            java_symbols.define(
                var.name,
                type_=NumericType.DECIMAL,
                min_value=Decimal("0.01"),
                max_value=Decimal("100.00"),
            )
            if var.name.lower() != var.name:
                lower_info = JavaVariableInfo(
                    name=var.name,
                    type_=NumericType.DECIMAL,
                    min_value=Decimal("0.01"),
                    max_value=Decimal("100.00"),
                )
                java_symbols._variables[var.name.lower()] = lower_info

        # Parse Java
        java_code = java_expression
        for type_kw in ["double ", "float ", "Double ", "Float "]:
            java_code = java_code.replace(type_kw, "")

        java_parser = JavaMathParser(
            symbol_table=java_symbols,
            default_type=NumericType.DECIMAL,
            auto_declare=False,
        )
        java_result = java_parser.parse(java_code)
        java_expr = java_result.expression

        # Apply rounding
        rounding_modes = {
            "none": None,
            "down": RoundingMode.DOWN,
            "half_up": RoundingMode.HALF_UP,
        }
        rounding_mode = rounding_modes.get(java_rounding.lower())
        if rounding_mode is not None:
            from verify_cbl.ir import RoundingOp
            java_expr = RoundingOp(operand=java_expr, scale=2, mode=rounding_mode)

        # Verify
        config = HybridConfig(z3_timeout_ms=2000, fuzzing_iterations=100_000)
        engine = HybridEngine(config)

        result = engine.verify_equivalence(
            expr_a=cobol_expr,
            expr_b=java_expr,
            shared_inputs=shared_inputs,
        )

        # Build response
        response = {
            "is_equivalent": result.is_equivalent,
            "method": result.method.value if result.method else "unknown",
            "verification_time_ms": result.verification_time_ms,
        }

        if result.counter_example:
            ce = result.counter_example
            response["counter_example"] = {
                "inputs": {k: str(v) for k, v in ce.inputs.items()},
                "cobol_output": str(ce.output_a),
                "java_output": str(ce.output_b),
                "difference_cents": ce.difference_cents,
            }
            response["fix_suggestion"] = (
                f"Use BigDecimal with RoundingMode.HALF_UP instead of truncation. "
                f"Example: amount.multiply(rate).setScale(2, RoundingMode.HALF_UP)"
            )

        return response

    except Exception as e:
        return {"error": str(e), "is_equivalent": False}


async def translate_cobol_statement(
    cobol_statement: str,
    cobol_vars: str = "",
) -> dict[str, Any]:
    """Translate a single COBOL statement to Java with verification.

    Args:
        cobol_statement: COBOL COMPUTE or MOVE statement
        cobol_vars: Variable definitions (e.g., 'AMOUNT:9(5)V99')

    Returns:
        Translation result with Java code and verification status
    """
    try:
        from verify_cbl.agent import MockLLM, MigrationAgent

        # Create agent
        agent = MigrationAgent(
            llm=MockLLM(),
            max_attempts=3,
            verbose=False,
        )

        # Translate
        result = agent.translate(cobol_statement, cobol_vars)

        return {
            "success": result.success,
            "java_code": result.java_code,
            "verified": result.success,
            "self_corrected": result.was_self_corrected,
            "attempts": result.total_attempts,
            "method": result.final_method.value if result.final_method else None,
        }

    except Exception as e:
        return {"error": str(e), "success": False}


async def analyze_cobol_file(cobol_source: str) -> dict[str, Any]:
    """Analyze a COBOL file and extract variables and statements.

    Args:
        cobol_source: COBOL source code content

    Returns:
        Analysis with variables and COMPUTE statements found
    """
    try:
        from verify_cbl.scanners import DataDivisionScanner

        # Write to temp file
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".cbl", delete=False
        ) as f:
            f.write(cobol_source)
            temp_path = f.name

        try:
            # Scan
            scanner = DataDivisionScanner()
            result = scanner.scan_file(temp_path)

            # Extract variables
            variables = []
            for var in result.variables:
                variables.append({
                    "name": var.name,
                    "level": var.level,
                    "pic": var.pic,
                    "line": var.line_number,
                })

            # Extract COMPUTE statements
            compute_pattern = re.compile(
                r"COMPUTE\s+[A-Z][A-Z0-9\-]*\s+(?:ROUNDED\s+)?=\s*[^.]+\.",
                re.IGNORECASE | re.MULTILINE,
            )
            statements = []
            for i, line in enumerate(cobol_source.split("\n"), 1):
                for match in compute_pattern.finditer(line):
                    statements.append({
                        "statement": match.group().strip(),
                        "line": i,
                    })

            return {
                "success": True,
                "variables_count": len(variables),
                "variables": variables,
                "compute_statements_count": len(statements),
                "compute_statements": statements,
            }

        finally:
            Path(temp_path).unlink(missing_ok=True)

    except Exception as e:
        return {"error": str(e), "success": False}


def create_mcp_server() -> "Server":
    """Create the MCP server with verify-cbl tools."""
    if not MCP_AVAILABLE:
        raise ImportError(
            "MCP SDK not installed. Install with: pip install mcp"
        )

    server = Server("verify-cbl")

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        """List available verification tools."""
        return [
            Tool(
                name="verify_cobol_java",
                description=(
                    "Verify that COBOL and Java code are semantically equivalent. "
                    "Detects penny drift caused by rounding differences. "
                    "Use this to check if a Java translation correctly matches COBOL behavior."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "cobol_statement": {
                            "type": "string",
                            "description": "COBOL COMPUTE statement (e.g., 'COMPUTE RESULT ROUNDED = AMOUNT * 0.22.')",
                        },
                        "java_expression": {
                            "type": "string",
                            "description": "Java expression (e.g., 'double result = amount * 0.22;')",
                        },
                        "cobol_vars": {
                            "type": "string",
                            "description": "Variable definitions as NAME:PIC (e.g., 'AMOUNT:9(5)V99')",
                            "default": "",
                        },
                        "java_rounding": {
                            "type": "string",
                            "enum": ["none", "down", "half_up"],
                            "description": "Java rounding mode assumption",
                            "default": "down",
                        },
                    },
                    "required": ["cobol_statement", "java_expression"],
                },
            ),
            Tool(
                name="translate_cobol_statement",
                description=(
                    "Translate a COBOL COMPUTE or MOVE statement to Java with formal verification. "
                    "Uses Z3 SMT solver to ensure the translation is mathematically correct. "
                    "Returns verified Java code."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "cobol_statement": {
                            "type": "string",
                            "description": "COBOL statement to translate (e.g., 'COMPUTE TAX ROUNDED = INCOME * 0.22.')",
                        },
                        "cobol_vars": {
                            "type": "string",
                            "description": "Variable definitions as NAME:PIC (e.g., 'INCOME:9(7)V99')",
                            "default": "",
                        },
                    },
                    "required": ["cobol_statement"],
                },
            ),
            Tool(
                name="analyze_cobol_file",
                description=(
                    "Analyze COBOL source code to extract variables and COMPUTE statements. "
                    "Useful for understanding a COBOL program before migration."
                ),
                inputSchema={
                    "type": "object",
                    "properties": {
                        "cobol_source": {
                            "type": "string",
                            "description": "COBOL source code content",
                        },
                    },
                    "required": ["cobol_source"],
                },
            ),
        ]

    @server.call_tool()
    async def call_tool(name: str, arguments: dict) -> CallToolResult:
        """Handle tool calls."""
        try:
            if name == "verify_cobol_java":
                result = await verify_cobol_java(
                    cobol_statement=arguments["cobol_statement"],
                    java_expression=arguments["java_expression"],
                    cobol_vars=arguments.get("cobol_vars", ""),
                    java_rounding=arguments.get("java_rounding", "down"),
                )
            elif name == "translate_cobol_statement":
                result = await translate_cobol_statement(
                    cobol_statement=arguments["cobol_statement"],
                    cobol_vars=arguments.get("cobol_vars", ""),
                )
            elif name == "analyze_cobol_file":
                result = await analyze_cobol_file(
                    cobol_source=arguments["cobol_source"],
                )
            else:
                result = {"error": f"Unknown tool: {name}"}

            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps(result, indent=2))]
            )

        except Exception as e:
            return CallToolResult(
                content=[TextContent(type="text", text=json.dumps({"error": str(e)}))]
            )

    return server


async def main():
    """Run the MCP server."""
    if not MCP_AVAILABLE:
        print("Error: MCP SDK not installed. Install with: pip install mcp", file=sys.stderr)
        sys.exit(1)

    server = create_mcp_server()
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
