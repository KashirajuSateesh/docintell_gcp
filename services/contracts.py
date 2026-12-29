"""Contract ingestion, steps 1-4: parse (Layout Parser), normalize, chunk by clause, enrich with metadata.

chunk_contract(pdf_bytes, source_uri) -> {"contract": {...metadata...}, "chunks": [{...}, ...]}
Each chunk matches the fields of the contract-chunks collection (see scripts/create_collection.py).
"""
import hashlib
import os
import re
import unicodedata
from datetime import datetime, timezone

from dotenv import load_dotenv
from google.api_core.client_options import ClientOptions
from google.cloud import documentai

load_dotenv()
PROJECT_ID = os.environ["PROJECT_ID"]
LOCATION = os.environ.get("DOCAI_LOCATION", "us")
LAYOUT_PROCESSOR_ID = os.environ.get("LAYOUT_PROCESSOR_ID", "")
OPEN_END = 99991231          # effective_to of a version that is still in force

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = documentai.DocumentProcessorServiceClient(
            client_options=ClientOptions(api_endpoint=f"{LOCATION}-documentai.googleapis.com"))
    return _client


# ---------- 1. parse ----------
def parse_contract(pdf_bytes: bytes) -> documentai.Document:
    """Send a contract PDF to the Layout Parser. Returns headings, paragraphs and tables as a tree."""
    client = _get_client()
    request = documentai.ProcessRequest(
        name=client.processor_path(PROJECT_ID, LOCATION, LAYOUT_PROCESSOR_ID),
        raw_document=documentai.RawDocument(content=pdf_bytes, mime_type="application/pdf"),
        process_options=documentai.ProcessOptions(
            layout_config=documentai.ProcessOptions.LayoutConfig(
                chunking_config=documentai.ProcessOptions.LayoutConfig.ChunkingConfig(
                    chunk_size=500, include_ancestor_headings=True))),
    )
    return client.process_document(request=request).document


# ---------- 2. normalize ----------
def normalize_text(text: str) -> str:
    """Clean text: unify characters, drop the signature block and blank-lines, collapse whitespace."""
    text = unicodedata.normalize("NFKC", text)        # non-breaking spaces, ligatures -> plain characters
    text = text.split("Signed for")[0]                # the signature block is not a clause
    text = re.sub(r"_{3,}", " ", text)                # signature lines ________
    return re.sub(r"\s+", " ", text).strip()


# ---------- 3. structure and clauses ----------
def _collect(blocks, section, pieces, state):
    """Walk the layout tree; every paragraph/table remembers the heading it sits under."""
    for block in blocks:
        page = block.page_span.page_start
        if "text_block" in block:
            tb = block.text_block
            if tb.type_ == "heading-1":
                pieces.append({"kind": "title", "section": None, "text": normalize_text(tb.text), "page": page})
                _collect(tb.blocks, None, pieces, state)
            elif tb.type_.startswith("heading"):
                state["last_heading"] = normalize_text(tb.text)
                _collect(tb.blocks, state["last_heading"], pieces, state)
            else:
                pieces.append({"kind": "text", "section": section, "text": normalize_text(tb.text), "page": page})
                _collect(tb.blocks, section, pieces, state)
        elif "table_block" in block:
            rows = list(block.table_block.header_rows) + list(block.table_block.body_rows)
            cells = [[normalize_text(" ".join(b.text_block.text for b in c.blocks if "text_block" in b))
                      for c in row.cells] for row in rows]
            pieces.append({"kind": "table", "section": section or state["last_heading"], "rows": cells, "page": page})


# a clause number like "4.2" at the start or after a space, followed by a capital letter
CLAUSE_START = re.compile(r"(?:^|\s)(\d+\.\d+)\s+(?=[A-Z])")


def split_clauses(text: str) -> list[tuple[str, str]]:
    """'4.1 Standard ... 4.2 Expedited ...' -> [('4.1', 'Standard ...'), ('4.2', 'Expedited ...')]"""
    parts = CLAUSE_START.split(text)
    clauses = [("", parts[0].strip())] if parts[0].strip() else []
    return clauses + [(n, b.strip()) for n, b in zip(parts[1::2], parts[2::2]) if b.strip()]


# ---------- 4. metadata ----------
def contract_metadata(pieces: list[dict]) -> dict:
    """Read title, contract id, version, vendor and effective date from the title and the line under it."""
    title = next(p["text"] for p in pieces if p["kind"] == "title").title()
    meta_line = next(p["text"] for p in pieces if p["kind"] == "text" and p["section"] is None)
    ref = re.search(r"Ref\.\s*([A-Z]+-[A-Z]+-\d{4})(?:\s*v(\d+))?", meta_line)
    effective = re.search(r"Effective\s+([A-Z][a-z]+ \d{1,2}, \d{4})", meta_line)
    supersedes = re.search(r"Supersedes\s+v(\d+)", meta_line)
    return {
        "title": title,
        "contract_id": ref.group(1),
        "version": int(ref.group(2) or 1),
        "vendor": meta_line.split(" and ")[0].strip(),
        "effective_from": int(datetime.strptime(effective.group(1), "%B %d, %Y").strftime("%Y%m%d")),
        "supersedes": int(supersedes.group(1)) if supersedes else None,
    }


def _chunk(meta, section, clause, text, page, source_uri, ingested_at) -> dict:
    object_id = f"{meta['contract_id']}-v{meta['version']}-{clause}".lower().replace(".", "-")
    return {
        "id": object_id,                                   # Data Object id, e.g. sa-nw-2026-v1-2-2
        "embed_text": (f"{meta['title']} {meta['contract_id']} v{meta['version']} with {meta['vendor']}. "
                       f"Section: {section}. Clause {clause}: {text}"),
        "data": {
            "text": text, "section": section, "clause": clause,
            "vendor": meta["vendor"], "contract_id": meta["contract_id"], "version": meta["version"],
            "effective_from": meta["effective_from"], "effective_to": OPEN_END, "status": "active",
            "doc_type": "contract", "page": page, "source_uri": source_uri,
            "content_hash": hashlib.sha256(text.encode()).hexdigest()[:16], "ingested_at": ingested_at,
        },
    }


def chunk_document(document, source_uri: str) -> dict:
    """Steps 2-4 on an already parsed document."""
    pieces = []
    _collect(document.document_layout.blocks, None, pieces, {"last_heading": None})
    meta = contract_metadata(pieces)
    ingested_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    chunks = []
    for p in pieces:
        if p["section"] is None:
            continue                                       # title and metadata line are not clauses
        if p["kind"] == "text":
            for number, body in split_clauses(p["text"]):
                clause = number or p["section"].split(" ")[0].rstrip(".:")
                chunks.append(_chunk(meta, p["section"], clause, body, p["page"], source_uri, ingested_at))
        else:                                              # table: one chunk per row, e.g. a price list
            header, *rows = p["rows"]
            for i, row in enumerate(rows, start=1):
                body = "; ".join(f"{h}: {v}" for h, v in zip(header, row))
                chunks.append(_chunk(meta, p["section"], f"A.{i}", body, p["page"], source_uri, ingested_at))
    return {"contract": meta, "chunks": chunks}


def chunk_contract(pdf_bytes: bytes, source_uri: str) -> dict:
    """Steps 1-4: parse, normalize, chunk and enrich one contract PDF."""
    return chunk_document(parse_contract(pdf_bytes), source_uri)