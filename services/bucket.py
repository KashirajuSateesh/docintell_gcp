"""Cloud Storage helpers for the event-driven flow.

upload_invoice()  puts a file in incoming/, which triggers the Cloud Run function
get_result()      reads one result from processed/ (None if it isn't there yet)
list_results()    reads every result in processed/, newest first
"""
import json
import os
from datetime import datetime
from pathlib import PurePosixPath

from dotenv import load_dotenv
from google.cloud import storage

load_dotenv()
BUCKET_NAME = os.environ.get("BUCKET_NAME", "")
_bucket = None


def _get_bucket():
    """Connect to the bucket once and reuse the connection."""
    global _bucket
    if _bucket is None:
        _bucket = storage.Client(project=os.environ.get("PROJECT_ID")).bucket(BUCKET_NAME)
    return _bucket


def upload_invoice(file_bytes: bytes, filename: str, content_type: str | None = None) -> str:
    """Upload a file to incoming/. Returns its name in the bucket."""
    name = f"incoming/{PurePosixPath(filename).name}"
    _get_bucket().blob(name).upload_from_string(file_bytes, content_type=content_type)
    return name


def result_name_for(filename: str) -> str:
    """incoming/invoice_RL-5531.pdf -> processed/invoice_RL-5531.json (the name main.py writes)."""
    return f"processed/{PurePosixPath(filename).stem}.json"


def get_result(result_name: str, newer_than: datetime | None = None) -> dict | None:
    """Read one result. With newer_than, ignore an older result for a file uploaded again."""
    blob = _get_bucket().get_blob(result_name)
    if blob is None or (newer_than is not None and blob.updated < newer_than):
        return None
    return json.loads(blob.download_as_bytes())


def list_results() -> list[dict]:
    """Every result in processed/, newest first."""
    results = []
    for blob in _get_bucket().list_blobs(prefix="processed/"):
        if blob.name.endswith(".json"):
            record = json.loads(blob.download_as_bytes())
            record["result_name"] = blob.name
            results.append(record)
    return sorted(results, key=lambda r: r.get("processed_at", ""), reverse=True)