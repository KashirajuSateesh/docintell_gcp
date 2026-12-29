"""The whole ingestion pipeline for one contract: parse -> normalize -> chunk -> enrich -> embed -> store,
plus versioning. Used by scripts/ingest_local.py now and by the Cloud Run Job (D5) later."""
from services import registry, vector_store
from services.contracts import chunk_contract
from services.embeddings import embed_texts
import hashlib


def ingest_contract(pdf_bytes: bytes, source_uri: str) -> dict:
    # skip files we have already ingested (same bytes = same fingerprint)
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()
    reg = registry.load()
    already = registry.find_file(reg, file_hash)
    if already:
        return {"skipped": True, "source_uri": source_uri, "reason": f"already ingested as {already}"}

    # steps 1-4: parse, normalize, chunk, enrich
    result = chunk_contract(pdf_bytes, source_uri)
    meta, chunks = result["contract"], result["chunks"]

    # versioning: register this version, then work out every version's validity window
    registry.add_version(reg, meta, source_uri, len(chunks),
                         chunks[0]["data"]["ingested_at"] if chunks else "", file_hash)
    changes = registry.recompute(reg, meta["contract_id"])
    this = reg[meta["contract_id"]]["versions"][str(meta["version"])]
    for chunk in chunks:                                   # store this version with its correct window
        chunk["data"]["effective_to"], chunk["data"]["status"] = this["effective_to"], this["status"]

    # step 5: embed
    vectors = embed_texts([c["embed_text"] for c in chunks], "RETRIEVAL_DOCUMENT")

    # step 6: store (replace this version if it was ingested before), then fix other versions' windows
    replaced = vector_store.delete_version(meta["contract_id"], meta["version"])
    stored = vector_store.store_chunks(chunks, vectors)
    for version, effective_to, status in changes:
        if version != meta["version"]:
            vector_store.set_validity(meta["contract_id"], version, effective_to, status)
    registry.save(reg)

    return {"contract_id": meta["contract_id"], "version": meta["version"], "vendor": meta["vendor"],
            "effective_from": meta["effective_from"], "effective_to": this["effective_to"],
            "status": this["status"], "chunks_stored": stored, "chunks_replaced": replaced,
            "other_versions_updated": [c for c in changes if c[0] != meta["version"]]}