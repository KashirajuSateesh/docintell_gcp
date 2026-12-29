"""The invoice auditor's 3 tools. Each returns a dict with "status": success | not_found | error."""
from services import bucket, registry
from services.docai import to_number
from services.retrieval import get_contract_clauses, hybrid_search


def _clause(c: dict) -> dict:
    return {"citation": f"{c['contract_id']} v{int(c['version'])} clause {c['clause']}",
            "section": c["section"], "text": c["text"],
            "source": f"{c['source_uri']} (page {int(c['page'])})"}

def _vendor(name: str) -> str:
    """'BluePeak' -> 'BluePeak Cloud Consulting Inc.' (the full name stored with the contracts)."""
    if not name:
        return ""
    vendors = {entry["vendor"] for entry in registry.load().values()}
    return next((v for v in vendors if name.lower() in v.lower()), name)


def list_invoices(verdict: str = "", supplier: str = "") -> dict:
    """List processed invoices, newest first, with counts and money totals per verdict.

    Args:
        verdict: "READY", "NEEDS REVIEW", or "" for all invoices.
        supplier: Part of the supplier name, e.g. "Redline", or "" for all suppliers.
    """
    rows = []
    for r in bucket.list_results():
        if verdict and r["verdict"] != verdict.strip().upper():
            continue
        if supplier and supplier.lower() not in str(r["fields"].get("supplier_name", "")).lower():
            continue
        rows.append({"invoice": r["fields"].get("invoice_id"), "supplier": r["fields"].get("supplier_name"),
                     "total": to_number(r["fields"].get("total_amount")), "verdict": r["verdict"]})
    totals = {}
    for row in rows:
        t = totals.setdefault(row["verdict"], {"count": 0, "total": 0.0})
        t["count"] += 1
        t["total"] = round(t["total"] + (row["total"] or 0), 2)
    return {"status": "success", "count": len(rows), "totals_by_verdict": totals, "invoices": rows}


def audit_invoice(invoice: str) -> dict:
    """Everything needed to decide whether an invoice can be paid: its fields, line items,
    failed rule checks, and every clause of the supplier's contract in force on the invoice date.

    Args:
        invoice: The invoice number, e.g. "NW-10482".
    """
    key = invoice.strip().lower()
    matches = [r for r in bucket.list_results()
               if key in r["file"].lower() or key in str(r["fields"].get("invoice_id", "")).lower()]
    if not matches:
        return {"status": "not_found", "message": f"Invoice '{invoice}' was not found in processed invoices."}
    numbers = sorted({str(r["fields"].get("invoice_id", "")) for r in matches})
    if len(numbers) > 1:
        return {"status": "ambiguous", "message": f"'{invoice}' matches several invoices.", "invoices": numbers}
    r, f = matches[0], matches[0]["fields"]                    # newest match
    invoice_date = str(f.get("invoice_date", ""))
    clauses = get_contract_clauses(f.get("supplier_name", ""), int(invoice_date.replace("-", "") or 0))
    return {
        "status": "success",
        "invoice": {"file": r["file"], "verdict": r["verdict"], "fields": f, "po_number": f.get("purchase_order") or "MISSING", "other_copies": [m["file"] for m in matches[1:]], "line_items": r["line_items"],
                    "failed_checks": [f"{c['check']}: {c['detail']}" for c in r["checks"] if c["status"] != "pass"]},
        "contract": (f"{clauses[0]['contract_id']} v{int(clauses[0]['version'])}" if clauses
                     else f"none on file for {f.get('supplier_name')} on {invoice_date}"),
        "clauses": [_clause(c) for c in clauses],
    }


def search_contracts(query: str, vendor: str = "", date: str = "") -> dict:
    """Find the 3 contract clauses most relevant to an open question.

    Args:
        query: What to look for, e.g. "late payment fees".
        vendor: Supplier name or part of it, e.g. "BluePeak", or "" for all vendors.
        date: YYYY-MM-DD to use the contract versions in force on that date, or "" for today.
    """
    try:
        as_of = int(date.replace("-", "")) if date else None
        chunks = hybrid_search(query, vendor=_vendor(vendor), as_of=as_of)["chunks"]
    except Exception as error:
        return {"status": "error", "message": f"Contract search failed: {error}"}
    if not chunks:
        return {"status": "not_found", "message": "No contract clause matched."}
    return {"status": "success", "clauses": [_clause(c) for c in chunks]}