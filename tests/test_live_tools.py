"""Live tests: real bucket, real contract registry, real Vector Search + embeddings.
No made-up data. Needs your Google login (ADC)."""
from services import bucket, registry
from services.retrieval import hybrid_search
from tools.auditor_tools import audit_invoice, list_invoices, search_contracts


# ---- connections ----
def test_bucket_has_processed_invoices():
    assert len(bucket.list_results()) > 0


def test_registry_has_contracts():
    vendors = {entry["vendor"] for entry in registry.load().values()}
    assert any("Northwind" in v for v in vendors)


def test_vector_search_returns_top_3():
    chunks = hybrid_search("late payment fees")["chunks"]
    assert 0 < len(chunks) <= 3


# ---- list_invoices ----
def test_redline_total_needing_review():
    out = list_invoices(verdict="NEEDS REVIEW", supplier="Redline")
    assert out["totals_by_verdict"]["NEEDS REVIEW"]["total"] == 2695.90


# ---- audit_invoice ----
def test_unknown_invoice_not_found():
    assert audit_invoice("RL-9999")["status"] == "not_found"


def test_vague_number_is_ambiguous():
    out = audit_invoice("RL")
    assert out["status"] == "ambiguous"
    assert {"RL-5531", "RL-5602"} <= set(out["invoices"])


def test_nw_10482_uses_v1_and_po_missing():
    out = audit_invoice("NW-10482")
    assert out["contract"] == "SA-NW-2026 v1"
    assert out["invoice"]["po_number"] == "MISSING"
    citations = " ".join(c["citation"] for c in out["clauses"])
    assert "clause 2.2" in citations and "clause 3.1" in citations


def test_nw_10511_uses_v2():
    assert audit_invoice("NW-10511")["contract"] == "SA-NW-2026 v2"


def test_kestrel_has_no_contract():
    assert audit_invoice("KF-2026-118")["contract"].startswith("none on file")


# ---- search_contracts ----
def test_bluepeak_travel_time_clause():
    out = search_contracts("travel time", vendor="BluePeak")
    assert any("clause 3.2" in c["citation"] for c in out["clauses"])


def test_contract_version_follows_the_date():
    before = search_contracts("monitor arm unit price", vendor="Northwind", date="2026-11-30")
    after = search_contracts("monitor arm unit price", vendor="Northwind", date="2026-12-04")
    assert all(" v1 " in c["citation"] for c in before["clauses"])
    assert all(" v2 " in c["citation"] for c in after["clauses"])