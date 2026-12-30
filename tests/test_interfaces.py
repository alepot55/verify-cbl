"""The commands, the API, the MCP tools and the agent give the answers of the exact check."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from verify_cbl.agent import MigrationAgent
from verify_cbl.agent.providers.rules import RuleWriter
from verify_cbl.cli import app

TAX = "COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22."
FIELDS = "WS-TAX:9(5)V99,WS-AMOUNT:9(5)V99"
RIGHT = 'BigDecimal tax = amount.multiply(new BigDecimal("0.22")).setScale(2, RoundingMode.HALF_UP);'
EVEN = RIGHT.replace("HALF_UP", "HALF_EVEN")

SOURCE = """\
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01 WS-TAX PIC 9(5)V99.
       01 WS-AMOUNT PIC 9(5)V99.
       PROCEDURE DIVISION.
           COMPUTE WS-TAX ROUNDED = WS-AMOUNT * 0.22.
"""


class TestCommands:
    def run(self, *words: str) -> Any:
        return CliRunner().invoke(app, list(words))

    def check(self, java: str, *more: str) -> Any:
        return self.run("check", "--cobol", TAX, "--java", java, "--cobol-vars", FIELDS, *more)

    def test_only_a_proof_ends_with_zero(self) -> None:
        assert self.check(RIGHT).exit_code == 0
        assert self.check(EVEN).exit_code != 0
        assert self.check("tax = rates.lookup(amount);").exit_code != 0

    def test_a_result_too_long_for_its_field(self) -> None:
        cobol, fields = "COMPUTE WS-B = WS-A * 2.", "WS-A:9(3),WS-B:9(3)"
        words = ("check", "--cobol", cobol, "--cobol-vars", fields)
        java = "b = a.multiply(new BigDecimal(2)).setScale(0, RoundingMode.DOWN);"
        assert self.run(*words, "--java", java).exit_code != 0
        assert self.run(*words, "--java", java, "--assume-fits").exit_code == 0

    def test_the_fix_it_prints_passes_the_check(self) -> None:
        printed = " ".join(self.check(EVEN, "--fix").output.split())
        assert "RoundingMode.HALF_UP" in printed

    def test_write(self) -> None:
        done = self.run("write", TAX, "--cobol-vars", FIELDS)
        assert done.exit_code == 0
        assert "".join(RIGHT.split()) in "".join(done.output.split())

    def test_batch_saves_what_a_translation_has_to_know(self, tmp_path: Path) -> None:
        cobol, report = tmp_path / "a.cbl", tmp_path / "a.json"
        cobol.write_text(SOURCE)
        self.run("batch", str(cobol), "-o", str(report))
        saved = json.loads(report.read_text())
        assert saved["summary"]["drift_detected"] == 1
        assert saved["results"][0]["java"] == RIGHT

    def test_demo_and_info(self) -> None:
        assert self.run("demo").exit_code == 0
        assert self.run("info").exit_code == 0


class TestApi:
    @pytest.fixture(scope="class")
    def web(self) -> Any:
        pytest.importorskip("fastapi")
        from fastapi.testclient import TestClient

        from verify_cbl.api import create_app

        return TestClient(create_app())

    def ask(self, web: Any, java: str, **more: Any) -> dict[str, Any]:
        answer = web.post("/check", json={"cobol": TAX, "java": java, "cobol_vars": FIELDS, **more})
        assert answer.status_code == 200
        return answer.json()

    def test_check(self, web: Any) -> None:
        assert self.ask(web, RIGHT)["is_equivalent"]
        wrong = self.ask(web, EVEN)
        assert not wrong["is_equivalent"] and not wrong["is_unknown"]
        example = wrong["counter_example"]
        assert example["cobol_output"] != example["java_output"]

    def test_what_is_not_read_is_no_answer(self, web: Any) -> None:
        body = {"cobol": TAX, "java": "tax = rates.lookup(amount);", "cobol_vars": FIELDS}
        assert web.post("/check", json=body).status_code >= 400

    def test_batch(self, web: Any) -> None:
        body = {"statements": [TAX, "COMPUTE X = FUNCTION RANDOM(1)."], "cobol_vars": FIELDS}
        found = web.post("/batch", json=body).json()
        assert found["summary"]["total_statements"] == 2
        assert found["summary"]["errors"] == 1
        assert found["results"][0]["java"] == RIGHT

    def test_compare(self, web: Any) -> None:
        body = {"cobol_source": SOURCE, "java_source": "class A { void f() {\n" + EVEN + "\n} }"}
        (pair,) = web.post("/compare", json=body).json()["matches"]
        assert pair["is_equivalent"] is False
        assert pair["fix_suggestion"] == RIGHT

    def test_the_page(self, web: Any) -> None:
        page = web.get("/try")
        assert page.status_code == 200 and "/check" in page.text


class TestMcp:
    @pytest.fixture(autouse=True)
    def _installed(self) -> None:
        pytest.importorskip("mcp")

    def test_a_wrong_line_comes_back_with_a_proved_one(self) -> None:
        from verify_cbl.mcp import verify_cobol_java

        found = asyncio.run(verify_cobol_java(TAX, EVEN, FIELDS))
        assert not found["is_equivalent"] and found["proved_java"]
        again = asyncio.run(verify_cobol_java(TAX, found["proved_java"], FIELDS))
        assert again["is_equivalent"]

    def test_translate(self) -> None:
        from verify_cbl.mcp import translate_cobol_statement

        found = asyncio.run(translate_cobol_statement(TAX, FIELDS))
        assert found["verified"] and found["java_code"] == RIGHT

    def test_every_tool_is_listed(self) -> None:
        from mcp.types import ListToolsRequest

        from verify_cbl.mcp import create_mcp_server

        server = create_mcp_server()
        listed = asyncio.run(server.request_handlers[ListToolsRequest](ListToolsRequest()))
        names = {tool.name for tool in listed.root.tools}
        assert {"verify_cobol_java", "verify_paragraph", "translate_cobol_statement"} <= names


class TestAgent:
    def test_rules_write_a_line_that_passes(self) -> None:
        result = MigrationAgent(llm=RuleWriter(), max_attempts=1, verbose=False).translate(TAX, FIELDS)
        assert result.success and result.java_code == RIGHT

    def test_it_says_when_the_result_can_be_too_long(self) -> None:
        agent = MigrationAgent(llm=RuleWriter(), max_attempts=1, verbose=False)
        result = agent.translate("COMPUTE WS-B = WS-A * 2.", "WS-A:9(3),WS-B:9(3)")
        assert result.success and result.overflow_warning
        assert not agent.translate(TAX, FIELDS).overflow_warning
