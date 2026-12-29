"""Contract version registry: registry/contracts.json in the docs bucket. The source of truth for
which version of each contract was in force when."""
import json
import os

from dotenv import load_dotenv
from google.cloud import storage

load_dotenv()
OPEN_END = 99991231
REGISTRY_BLOB = "registry/contracts.json"


def _blob():
    return storage.Client(project=os.environ["PROJECT_ID"]).bucket(os.environ["DOCS_BUCKET"]).blob(REGISTRY_BLOB)


def load() -> dict:
    blob = _blob()
    return json.loads(blob.download_as_bytes()) if blob.exists() else {}


def save(registry: dict) -> None:
    _blob().upload_from_string(json.dumps(registry, indent=2), content_type="application/json")


def add_version(registry: dict, meta: dict, source_uri: str, chunk_count: int, ingested_at: str,
                file_hash: str) -> None:
    entry = registry.setdefault(meta["contract_id"], {"vendor": meta["vendor"], "versions": {}})
    entry["versions"][str(meta["version"])] = {
        "effective_from": meta["effective_from"], "effective_to": OPEN_END, "status": "active",
        "supersedes": meta["supersedes"], "source_uri": source_uri, "file_hash": file_hash,
        "chunks": chunk_count, "ingested_at": ingested_at}


def find_file(registry: dict, file_hash: str) -> str | None:
    """'SA-NW-2026 v1' if this exact file was ingested before, else None."""
    for contract_id, entry in registry.items():
        for version, info in entry["versions"].items():
            if info.get("file_hash") == file_hash:
                return f"{contract_id} v{version}"
    return None


def recompute(registry: dict, contract_id: str) -> list[tuple[int, int, str]]:
    """Each version runs until the next version starts; the last one stays open.
    Returns the versions whose (effective_to, status) changed: [(version, effective_to, status), ...]."""
    versions = registry[contract_id]["versions"]
    ordered = sorted(versions.items(), key=lambda kv: kv[1]["effective_from"])
    changed = []
    for i, (number, v) in enumerate(ordered):
        effective_to = ordered[i + 1][1]["effective_from"] if i + 1 < len(ordered) else OPEN_END
        status = "active" if effective_to == OPEN_END else "superseded"
        if (v["effective_to"], v["status"]) != (effective_to, status):
            v["effective_to"], v["status"] = effective_to, status
            changed.append((int(number), effective_to, status))
    return changed