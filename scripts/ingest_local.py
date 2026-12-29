"""D3b: run the full ingestion pipeline on contract PDFs from your computer.
Usage:  python scripts/ingest_local.py                      (every PDF in contracts/)
        python scripts/ingest_local.py path/to/contract.pdf (one file, e.g. a new version)"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # make services/ importable

from services.ingest import ingest_contract  # noqa: E402

files = [Path(p) for p in sys.argv[1:]] or sorted(Path("contracts").glob("*.pdf"))
for pdf in files:
    print(f"Ingesting {pdf.name} ...")
    summary = ingest_contract(pdf.read_bytes(), source_uri=f"local/{pdf.name}")
    print("  ", summary)