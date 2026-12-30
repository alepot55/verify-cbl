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
import sys
import tempfile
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

from verify_cbl.api import as_json
from verify_cbl.exact import GNUCOBOL, UNREAD, check_paragraph, check_statement, fields_from
from verify_cbl.exact.write import write_java
from verify_cbl.parsers import find_computes


async def verify_cobol_java(
    cobol_statement: str,
    java_expression: str,
    cobol_vars: str = "",
    java_rounding: str = "none",
    dialect: str = GNUCOBOL,
    assume_fits: bool = False,
) -> dict[str, Any]:
    """Whether a line of Java gives the amount of a COBOL statement, on every input.

    Args:
        cobol_statement: Such as `COMPUTE RESULT ROUNDED = AMOUNT * 0.22.`
        java_expression: Such as `double result = amount * 0.22;`
        cobol_vars: NAME:PIC of the fields, such as `AMOUNT:9(5)V99`
        java_rounding: What the program does later to a line that does not round
        dialect: `gnucobol`, `ibm` or `ibm-extend`
        assume_fits: Whether to take for granted that the result fits its field

    Returns:
        The answer, with an input where the two differ and a line of Java that is proved.
    """
    try:
        found = check_statement(
            cobol_statement, java_expression, cobol_vars, dialect=dialect, java_rounding=java_rounding
        )
        response = as_json(found, assume_fits)
        if response["counter_example"]:
            written = write_java(
                cobol_statement, fields_from(cobol_vars), dialect=dialect, drop_digits=not assume_fits
            )
            response["proved_java"] = written.java if written else None
        return response
    except UNREAD as e:
        return {"error": str(e), "is_equivalent": False}


async def verify_paragraph(
    cobol_source: str,
    java_source: str,
    method: str,
    paragraph: str | None = None,
    result_field: str | None = None,
    dialect: str = GNUCOBOL,
    assume_fits: bool = False,
) -> dict[str, Any]:
    """Whether a Java method gives the amount that a COBOL paragraph leaves in a field."""
    try:
        found = check_paragraph(
            cobol_source, java_source, method, paragraph=paragraph, field_name=result_field,
            dialect=dialect,
        )  # fmt: skip
        return {"field": found.target, **as_json(found, assume_fits)}
    except UNREAD as e:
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
        written = write_java(cobol_statement, cobol_vars)
    except UNREAD as e:
        return {"error": str(e), "success": False}
    if written is None:
        return {"error": "no line was proved for this statement", "success": False}
    return {
        "success": True,
        "verified": True,
        "java_code": written.java,
        "method": written.check.verdict.how.value,
        "can_be_too_long_for_the_field": written.check.overflow is not None,
    }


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
            statements = [
                {"statement": text, "line": line} for text, line in find_computes(cobol_source)
            ]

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


_RULES = {
    "dialect": "The compiler: gnucobol, ibm or ibm-extend. gnucobol if left out",
    "assume_fits": True,
}


def _schema(required: tuple[str, ...], **properties: str | bool) -> dict[str, Any]:
    """The JSON schema of a tool. A text is the description of a string."""
    fits = {
        "type": "boolean",
        "description": "Take for granted that the result fits its COBOL field. false if left out",
    }
    return {
        "type": "object",
        "properties": {
            name: {"type": "string", "description": text} if isinstance(text, str) else fits
            for name, text in properties.items()
        },
        "required": list(required),
    }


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
                    "Prove that a line of Java gives the same amount as a COBOL statement on every "
                    "input, or find an input where they differ, and a line of Java that is right. "
                    "A real double, rounding in the middle and PIC overflow are taken into account."
                ),
                inputSchema=_schema(
                    ("cobol_statement", "java_expression"),
                    cobol_statement="Such as 'COMPUTE RESULT ROUNDED = AMOUNT * 0.22.'",
                    java_expression="One line, such as 'double result = amount * 0.22;'",
                    cobol_vars="NAME:PIC of each field, such as 'AMOUNT:9(5)V99,RESULT:9(5)V99'",
                    java_rounding="What the program does later to a line that does not round: none, "
                    "down, half_up, ... none if left out",
                    **_RULES,
                ),
            ),
            Tool(
                name="verify_paragraph",
                description=(
                    "The same for a whole COBOL paragraph and a Java method, with IF, EVALUATE and "
                    "steps in the middle. Takes the two source files as text."
                ),
                inputSchema=_schema(
                    ("cobol_source", "java_source", "method"),
                    cobol_source="The COBOL source, with its DATA DIVISION",
                    java_source="The Java class",
                    method="The name of the Java method",
                    paragraph="The COBOL paragraph. The first one if left out",
                    result_field="The COBOL field to compare, when the names do not say it",
                    **_RULES,
                ),
            ),
            Tool(
                name="translate_cobol_statement",
                description=(
                    "Write the BigDecimal line for a COBOL COMPUTE, ADD, SUBTRACT, MULTIPLY, DIVIDE or "
                    "MOVE. Returned only when it is proved the same wherever the result fits its field."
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
                result = await verify_cobol_java(**arguments)
            elif name == "verify_paragraph":
                result = await verify_paragraph(**arguments)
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
