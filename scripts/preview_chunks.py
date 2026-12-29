"""D3a test: parse every contract in contracts/ and print its metadata and chunks. Nothing is stored yet.
Parsed results are cached in output/ so re-runs cost nothing."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # make services/ importable

from google.cloud import documentai  # noqa: E402

from services.contracts import chunk_document, parse_contract  # noqa: E402

OUT = Path("output")
OUT.mkdir(exist_ok=True)

for pdf in sorted(Path("contracts").glob("*.pdf")):
    cache = OUT / f"{pdf.stem}_layout.json"
    if cache.exists():
        document = documentai.Document.from_json(cache.read_text(encoding="utf-8"))
    else:
        document = parse_contract(pdf.read_bytes())
        cache.write_text(documentai.Document.to_json(document), encoding="utf-8")

    result = chunk_document(document, source_uri=f"contracts/{pdf.name}")
    print(f"\n=== {pdf.name} ===")
    print("metadata:", result["contract"])
    for c in result["chunks"]:
        print(f"  {c['id']:24s} [{c['data']['section']}] {c['data']['text'][:60]}")
    print(f"  {len(result['chunks'])} chunks")