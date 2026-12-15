"""Step 3 test: run the checks on the JSON saved by step2_test.py. No Document AI calls, no cost."""
import json
from pathlib import Path

from services.checks import run_checks, verdict

seen = []
for path in sorted(Path("output").glob("invoice_*.json")):
    invoice = json.loads(path.read_text())
    results = run_checks(invoice, seen)
    print(f"\n=== {path.stem}  ->  {verdict(results)} ===")
    for r in results:
        mark = "OK  " if r["status"] == "pass" else "FAIL"
        print(f"  {mark} {r['check']:34s} {r['detail']}")
    seen.append(invoice["fields"].get("invoice_id", {}).get("value"))