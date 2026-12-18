import os
import sys
from pathlib import Path

# ADK only knows the agents/ folder, so add the project folder to make
# services/, tools/ and prompts/ importable
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(PROJECT_ROOT / ".env")

from google.adk.agents import Agent  # noqa: E402

from prompts import load_prompt  # noqa: E402
from tools.invoice_tools import get_invoice, list_invoices, process_invoice, summarize_invoices  # noqa: E402

root_agent = Agent(
    name="invoice_auditor",
    model=os.environ.get("GEMINI_MODEL", "gemini-3.8-flash"),
    description="Answers questions about processed vendor invoices and processes new ones",
    instruction=load_prompt("invoice_auditor"),
    tools=[get_invoice, list_invoices, process_invoice, summarize_invoices],
)