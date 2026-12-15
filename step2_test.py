"""Step 2 test: parse every sample invoice, print what came out, save it as JSON."""
import json
from pathlib import Path

from services.docai import HEADER_FIELDS, extract_invoice

OUT = Path("output")
OUT.mkdir(exist_ok=True)

for pdf in sorted(Path("samples").glob("*.pdf")):
    print(f"\n=== {pdf.name} ===")
    invoice = extract_invoice(pdf.read_bytes(), "application/pdf")

    for key, label in HEADER_FIELDS.items():
        f = invoice["fields"].get(key)
        if f:
            print(f"  {label:13s} {str(f['value']):32s} {f['confidence']:.0%}")
        else:
            print(f"  {label:13s} -- not found --")

    print(f"  Line items ({len(invoice['line_items'])}):")
    for item in invoice["line_items"]:
        print(f"    {item['description'][:38]:38s} qty {item['quantity']}  x {item['unit_price']}  = {item['amount']}")

    (OUT / f"{pdf.stem}.json").write_text(json.dumps(invoice, indent=2))

print(f"\nDone. Clean JSON for each invoice saved in {OUT}/")