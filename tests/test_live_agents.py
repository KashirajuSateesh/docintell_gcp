"""Live agent tests: the real agent (Gemini + real tools) answers every case in evals/test_cases.json,
checked with the same rules as scripts/evaluate.py."""
import asyncio
import json
from pathlib import Path

import pytest
from google.adk.runners import InMemoryRunner

from agents.invoice_auditor.agent import root_agent
from scripts.evaluate import ask, check

CASES = json.loads((Path(__file__).parents[1] / "evals" / "test_cases.json").read_text(encoding="utf-8"))


def test_agent_has_the_three_tools():
    names = {getattr(tool, "__name__", getattr(tool, "name", "")) for tool in root_agent.tools}
    assert names == {"list_invoices", "audit_invoice", "search_contracts"}


@pytest.mark.parametrize("case", CASES, ids=[c["id"] for c in CASES])
def test_agent_answer(case):
    runner = InMemoryRunner(agent=root_agent, app_name="eval")
    answer, tools = asyncio.run(ask(runner, case["question"]))
    problems = check(case, answer, tools)
    assert not problems, f"{problems}\nAnswer: {answer}"