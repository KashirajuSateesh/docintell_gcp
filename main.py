"""Event-driven invoice processing.

Cloud Storage calls handle_upload() every time a file is written to the bucket.
Files in incoming/ are parsed (services/docai.py), checked (services/checks.py),
and the result is written to processed/<file name>.json. Everything else is ignored.
"""
import json
from datetime import datetime, timezone
from pathlib import PurePosixPath

import functions_framework
from google.cloud import storage

from services.checks import run_checks, verdict
from services.docai import extract_invoice

MIME_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg",
              ".jpeg": "image/jpeg", ".tif": "image/tiff", ".tiff": "image/tiff"}
storage_client = storage.Client()


def earlier_invoice_ids(bucket, skip_blob: str) -> list:
    """Invoice numbers already processed (read from processed/*.json), for the duplicate check."""
    ids = []
    for blob in bucket.list_blobs(prefix="processed/"):
        if blob.name.endswith(".json") and blob.name != skip_blob:
            ids.append(json.loads(blob.download_as_bytes()).get("fields", {}).get("invoice_id"))
    return ids


@functions_framework.cloud_event
def handle_upload(cloud_event):
    bucket_name = cloud_event.data["bucket"]
    name = cloud_event.data["name"]
    path = PurePosixPath(name)

    # 1. only react to real files inside incoming/ (this also stops our own results re-triggering us)
    if not name.startswith("incoming/") or name.endswith("/"):
        print(f"Skipped {name}: not a file in incoming/")
        return
    mime_type = MIME_TYPES.get(path.suffix.lower())
    if mime_type is None:
        print(f"Skipped {name}: {path.suffix} is not a supported file type")
        return

    # 2. download the file and run the same code the Streamlit app uses
    print(f"Processing gs://{bucket_name}/{name}")
    bucket = storage_client.bucket(bucket_name)
    invoice = extract_invoice(bucket.blob(name).download_as_bytes(), mime_type)

    # 3. run the checks, using earlier results in processed/ for the duplicate check
    result_name = f"processed/{path.stem}.json"
    results = run_checks(invoice, earlier_invoice_ids(bucket, skip_blob=result_name))

    # 4. write the result next to the others in processed/
    record = {
        "file": name,
        "verdict": verdict(results),
        "fields": {k: f["value"] for k, f in invoice["fields"].items()},
        "confidence": {k: f["confidence"] for k, f in invoice["fields"].items()},
        "line_items": invoice["line_items"],
        "checks": results,
        "processed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    bucket.blob(result_name).upload_from_string(json.dumps(record, indent=2, default=str),
                                                content_type="application/json")
    print(f"{path.name}: {record['verdict']} -> gs://{bucket_name}/{result_name}")