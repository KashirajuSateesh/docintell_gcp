"""Automated evaluation: runs every case in evals/test_cases.json through the agent and checks the answer.
Usage: python scripts/evaluate.py            (all cases)
       python scripts/evaluate.py late-fees  (one case by id)"""
import asyncio
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from google.adk.runners import InMemoryRunner  # noqa: E402
from google.genai import types  # noqa: E402

from agents.invoice_auditor.agent import root_agent  # noqa: E402


async def ask(runner, question: str):
    """Ask one question in a fresh session; return the answer and the tools called."""
    session = await runner.session_service.create_session(app_name="eval", user_id="eval")
    message = types.Content(role="user", parts=[types.Part(text=question)])
    answer, tools = "", []
    async for event in runner.run_async(user_id="eval", session_id=session.id, new_message=message):
        tools += [call.name for call in (event.get_function_calls() or [])]
        if event.is_final_response() and event.content and event.content.parts:
            answer = "".join(part.text or "" for part in event.content.parts)
    return answer, tools


def check(case: dict, answer: str, tools: list[str]) -> list[str]:
    """Return what went wrong (empty list = pass)."""
    problems, text = [], answer.lower()
    if "expected_tools" in case:
        if not case["expected_tools"] and tools:
            problems.append(f"should not call tools, called {tools}")
        problems += [f"did not call {t}" for t in case["expected_tools"] if t not in tools]
    if len(tools) > case.get("max_tool_calls", 2):
        problems.append(f"too many tool calls: {len(tools)}")
    problems += [f"missing '{s}'" for s in case.get("must_contain", []) if s.lower() not in text]
    if case.get("must_contain_any") and not any(s.lower() in text for s in case["must_contain_any"]):
        problems.append(f"missing one of {case['must_contain_any']}")
    problems += [f"should not say '{s}'" for s in case.get("must_not_contain", []) if s.lower() in text]
    return problems


async def main():
    cases = json.loads((ROOT / "evals" / "test_cases.json").read_text(encoding="utf-8"))
    if len(sys.argv) > 1:
        cases = [c for c in cases if c["id"] in sys.argv[1:]]
    runner = InMemoryRunner(agent=root_agent, app_name="eval")
    results = []
    for case in cases:
        start = time.time()
        answer, tools = await ask(runner, case["question"])
        problems = check(case, answer, tools)
        results.append({"id": case["id"], "passed": not problems, "problems": problems,
                        "tools": tools, "seconds": round(time.time() - start, 1), "answer": answer})
        print(f"{'PASS' if not problems else 'FAIL'}  {case['id']:22s} {results[-1]['seconds']:5.1f}s  "
              f"tools={tools}  {'; '.join(problems)}")

    passed = sum(r["passed"] for r in results)
    print(f"\n{passed}/{len(results)} passed")
    (ROOT / "evals" / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("Full answers saved to evals/results.json")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":      # run only when started directly, not when pytest imports it
    asyncio.run(main())