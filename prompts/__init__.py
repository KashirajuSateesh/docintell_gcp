from pathlib import Path

PROMPTS_DIR = Path(__file__).parent

def load_prompt(name: str) -> str:
    """load_prompt("invoice_auditor") -> text of prompts/invoice_auditor.md"""
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")