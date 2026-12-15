"""Rule-based checks on a normalized invoice. No AI: every rule is plain arithmetic or logic,
so the clerk (and an auditor) can see exactly why an invoice was flagged.

run_checks(invoice, seen_invoice_ids) -> list of {"check", "status", "detail"}   status: pass | fail
verdict(results)                      -> "READY" or "NEEDS REVIEW"
"""
from datetime import date

from services.docai import to_number

REQUIRED_FIELDS = {"supplier_name": "Supplier", "invoice_id": "Invoice #",
                   "invoice_date": "Invoice date", "total_amount": "Total"}
KEY_FIELDS = ["supplier_name", "invoice_id", "invoice_date", "due_date",
              "purchase_order", "net_amount", "total_tax_amount", "total_amount"]
MIN_CONFIDENCE = 0.50      # this parser often reports totals at 53-67%, so 70% would flag every invoice
TOLERANCE = 0.01           # allow one cent of rounding


def _value(invoice: dict, key: str):
    field = invoice["fields"].get(key)
    return field["value"] if field else None


def _money(invoice: dict, key: str):
    value = _value(invoice, key)
    return value if isinstance(value, (int, float)) else to_number(value)


def _date(invoice: dict, key: str):
    try:
        return date.fromisoformat(str(_value(invoice, key)))
    except (TypeError, ValueError):
        return None


def _result(check: str, ok: bool, detail: str) -> dict:
    return {"check": check, "status": "pass" if ok else "fail", "detail": detail}


def run_checks(invoice: dict, seen_invoice_ids=()) -> list[dict]:
    results = []

    # 1. required fields are present
    missing = [label for key, label in REQUIRED_FIELDS.items() if _value(invoice, key) in (None, "")]
    results.append(_result("Required fields present", not missing,
                           "All present" if not missing else "Missing: " + ", ".join(missing)))

    # 2. every line item: has a description and qty x unit price = amount
    problems = []
    for i, item in enumerate(invoice["line_items"], start=1):
        qty, price, amount = (to_number(item.get(k)) for k in ("quantity", "unit_price", "amount"))
        if not str(item.get("description") or "").strip():
            problems.append(f"line {i} has no description")
        if None not in (qty, price, amount) and abs(qty * price - amount) > TOLERANCE:
            problems.append(f"line {i}: {qty:g} x {price:,.2f} = {qty * price:,.2f}, not {amount:,.2f}")
    results.append(_result("Line items are complete", not problems,
                           "Every line checks out" if not problems else "; ".join(problems)))

    # 3. line items add up to the subtotal
    lines_sum = round(sum(to_number(i.get("amount")) or 0 for i in invoice["line_items"]), 2)
    subtotal = _money(invoice, "net_amount")
    tax = _money(invoice, "total_tax_amount") or 0.0
    total = _money(invoice, "total_amount")
    if subtotal is None and total is not None:
        subtotal = round(total - tax, 2)              # no subtotal printed: total minus tax
    ok = subtotal is not None and abs(lines_sum - subtotal) <= TOLERANCE
    results.append(_result("Line items add up to subtotal", ok,
                           f"Lines {lines_sum:,.2f} vs subtotal {subtotal:,.2f}" if subtotal is not None
                           else "No subtotal or total to compare"))

    # 4. subtotal + tax = total
    ok = None not in (subtotal, total) and abs(subtotal + tax - total) <= TOLERANCE
    detail = (f"{subtotal:,.2f} + {tax:,.2f} tax = {subtotal + tax:,.2f}, invoice says {total:,.2f}"
              if None not in (subtotal, total) else "Subtotal or total missing")
    results.append(_result("Subtotal + tax = total", ok, detail))

    # 5. due date is on or after the invoice date
    inv_date, due = _date(invoice, "invoice_date"), _date(invoice, "due_date")
    if inv_date and due:
        results.append(_result("Due date after invoice date", due >= inv_date,
                               f"{(due - inv_date).days} days to pay"))
    else:
        results.append(_result("Due date after invoice date", False, "Invoice date or due date missing"))

    # 6. key fields read with enough confidence
    low = [f"{k} ({invoice['fields'][k]['confidence']:.0%})" for k in KEY_FIELDS
           if k in invoice["fields"] and invoice["fields"][k]["confidence"] < MIN_CONFIDENCE]
    results.append(_result(f"Key fields above {MIN_CONFIDENCE:.0%} confidence", not low,
                           "All key fields read clearly" if not low else "Low: " + ", ".join(low)))

    # 7. not already processed in this session
    invoice_id = _value(invoice, "invoice_id")
    duplicate = invoice_id in set(seen_invoice_ids)
    results.append(_result("Not a duplicate", not duplicate,
                           f"{invoice_id} was already processed" if duplicate else "First time seen"))
    return results


def verdict(results: list[dict]) -> str:
    return "READY" if all(r["status"] == "pass" for r in results) else "NEEDS REVIEW"