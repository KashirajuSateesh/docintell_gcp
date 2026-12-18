"""Tools for the invoice auditor agent.
The model reads each function's name, type hints and docstring to decide when to call it.
Every tool returns a dict with "status": "success" or "error".
"""
import mimetypes
import time
from datetime import datetime, timezone
from pathlib import Path

from services import bucket
from services.docai import to_number

SAMPLES = Path(__file__).resolve().parents[1] / "samples"


def _summary(record: dict) -> dict:
    """Short view of one processed invoice."""
    failed = [c for c in record["checks"] if c["status"] != "pass"]
    return {
        "file": record["file"].removeprefix("incoming/"),
        "supplier": record["fields"].get("supplier_name"),
        "invoice_id": record["fields"].get("invoice_id"),
        "invoice_date": record["fields"].get("invoice_date"),
        "due_date": record["fields"].get("due_date"),
        "total": to_number(record["fields"].get("total_amount")),
        "verdict": record["verdict"],
        "problems": [f"{c['check']}: {c['detail']}" for c in failed],
        "processed_at": record.get("processed_at"),
    }


def list_invoices(verdict: str = "") -> dict:
    """List processed invoices, newest first, with supplier, total, verdict and problems.

    Args:
        verdict: Optional filter: "READY", "NEEDS REVIEW", or "" for all invoices.
    """
    results = bucket.list_results()
    if verdict.strip():
        results = [r for r in results if r["verdict"].upper() == verdict.strip().upper()]
    return {"status": "success", "count": len(results), "invoices": [_summary(r) for r in results]}


def get_invoice(invoice: str) -> dict:
    """Get full details of a processed invoice: fields, line items and every check.

    Args:
        invoice: Invoice number (e.g. "RL-5531") or file name (e.g. "invoice_RL-5531.pdf").
    """
    key = invoice.strip().lower().removesuffix(".pdf")
    matches = [r for r in bucket.list_results()
               if key in r["file"].lower() or key in str(r["fields"].get("invoice_id", "")).lower()]
    if not matches:
        return {"status": "error",
                "message": f"No processed invoice matches '{invoice}'. Call list_invoices to see what exists."}
    return {"status": "success", "count": len(matches),
            "invoices": [{"summary": _summary(r), "fields": r["fields"],
                          "line_items": r["line_items"], "checks": r["checks"]} for r in matches]}


def summarize_invoices() -> dict:
    """Counts and money totals of processed invoices, by verdict and by supplier.
    Use this for any "how many" or "how much" question.
    """
    by_verdict, by_supplier = {}, {}
    for r in bucket.list_results():
        total = to_number(r["fields"].get("total_amount")) or 0.0
        for group, key in ((by_verdict, r["verdict"]), (by_supplier, r["fields"].get("supplier_name", "Unknown"))):
            group.setdefault(key, {"count": 0, "total": 0.0})
            group[key]["count"] += 1
            group[key]["total"] = round(group[key]["total"] + total, 2)
    return {"status": "success",
            "invoice_count": sum(v["count"] for v in by_verdict.values()),
            "grand_total": round(sum(v["total"] for v in by_verdict.values()), 2),
            "by_verdict": by_verdict, "by_supplier": by_supplier}


def process_invoice(file_name: str) -> dict:
    """Process a new invoice from the samples folder through the cloud pipeline
    (Document AI + rule checks) and return the result. Takes about 5-30 seconds.

    Args:
        file_name: e.g. "invoice_RL-5602.pdf". Part of the name, like "RL-5602", also works.
    """
    key = Path(file_name.strip()).name.lower()
    files = [p for p in sorted(SAMPLES.iterdir()) if p.is_file()]
    candidates = [p for p in files if key in p.name.lower()]
    if len(candidates) != 1:
        return {"status": "error",
                "message": f"Found {len(candidates)} files matching '{file_name}'.",
                "available_files": [p.name for p in files]}
    path = candidates[0]

    sent_at = datetime.now(timezone.utc)
    bucket.upload_invoice(path.read_bytes(), path.name, mimetypes.guess_type(path.name)[0])
    result_name = bucket.result_name_for(path.name)
    deadline = time.time() + 90
    while time.time() < deadline:
        record = bucket.get_result(result_name, newer_than=sent_at)
        if record:
            return {"status": "success", "seconds": round(time.time() - sent_at.timestamp()),
                    "invoice": _summary(record)}
        time.sleep(3)
    return {"status": "error",
            "message": f"{path.name} was uploaded but no result arrived in 90 seconds. Check the Cloud Run logs."}