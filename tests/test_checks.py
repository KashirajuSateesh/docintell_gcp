"""Rule checks: plain arithmetic, no AI."""
from services.checks import run_checks, verdict


def make_invoice(total="216.00"):
    """A small invoice in the shape services/docai.py produces: 2 x 100.00 + 16.00 tax."""
    def field(value):
        return {"value": value, "confidence": 0.9}
    return {
        "fields": {"supplier_name": field("Acme"), "invoice_id": field("INV-1"),
                   "invoice_date": field("2026-11-01"), "due_date": field("2026-12-01"),
                   "purchase_order": field("PO-1"), "net_amount": field("200.00"),
                   "total_tax_amount": field("16.00"), "total_amount": field(total)},
        "line_items": [{"description": "Chair", "quantity": "2", "unit_price": "100.00", "amount": "200.00"}],
    }


def failed(results):
    return [r["check"] for r in results if r["status"] == "fail"]


def test_clean_invoice_is_ready():
    results = run_checks(make_invoice())
    assert failed(results) == []
    assert verdict(results) == "READY"


def test_wrong_total_needs_review():
    results = run_checks(make_invoice(total="250.00"))
    assert "Subtotal + tax = total" in failed(results)
    assert verdict(results) == "NEEDS REVIEW"


def test_duplicate_is_flagged():
    results = run_checks(make_invoice(), seen_invoice_ids=["INV-1"])
    assert failed(results) == ["Not a duplicate"]