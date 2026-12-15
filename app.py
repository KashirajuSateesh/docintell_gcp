"""DocIntel stage 1: upload an invoice, Document AI reads it, rule checks verify it,
the clerk corrects anything wrong, then saves and exports it.
Run with:  streamlit run app.py
"""
import json
import time
from datetime import datetime

import pandas as pd
import streamlit as st

from services.checks import run_checks, verdict
from services.docai import HEADER_FIELDS, extract_invoice, to_number

MIME_TYPES = {"pdf": "application/pdf", "png": "image/png", "jpg": "image/jpeg",
              "jpeg": "image/jpeg", "tif": "image/tiff", "tiff": "image/tiff"}
LINE_COLUMNS = ["description", "quantity", "unit_price", "amount"]


# ---------- helpers: move data between the invoice dict and the editable tables ----------
def fields_table(invoice: dict) -> pd.DataFrame:
    """One row per header field, ready for st.data_editor."""
    rows = []
    for key, label in HEADER_FIELDS.items():
        field = invoice["fields"].get(key)
        rows.append({"key": key, "Field": label,
                     "Value": "" if field is None else str(field["value"]),
                     "Confidence": None if field is None else round(field["confidence"] * 100)})
    return pd.DataFrame(rows)


def lines_table(invoice: dict) -> pd.DataFrame:
    return pd.DataFrame(invoice["line_items"], columns=LINE_COLUMNS)


def apply_edits(invoice: dict, fields_df: pd.DataFrame, lines_df: pd.DataFrame) -> dict:
    """Build the invoice as the clerk now sees it. A field the clerk changed counts as 100% confident."""
    edited = {"fields": {}, "line_items": [], "page_count": invoice.get("page_count", 1)}
    for row in fields_df.to_dict("records"):
        value = "" if row["Value"] is None or pd.isna(row["Value"]) else str(row["Value"]).strip()
        if not value:
            continue
        old = invoice["fields"].get(row["key"], {})
        unchanged = str(old.get("value", "")) == value
        edited["fields"][row["key"]] = {"value": value, "raw_text": old.get("raw_text", ""),
                                        "confidence": old.get("confidence", 1.0) if unchanged else 1.0}
    for key, field in invoice["fields"].items():          # keep fields the table doesn't show
        if key not in HEADER_FIELDS:
            edited["fields"][key] = field
    clean = lines_df.astype(object).where(pd.notna(lines_df), None)
    for row in clean.to_dict("records"):
        if all(row.get(c) in (None, "") for c in LINE_COLUMNS):
            continue                                       # skip empty rows the clerk added
        edited["line_items"].append({c: row.get(c) for c in LINE_COLUMNS})
    return edited


def money(value) -> str:
    number = to_number(value)
    return "-" if number is None else f"${number:,.2f}"


# ---------- the page ----------
def main():
    st.set_page_config(page_title="DocIntel", page_icon="🧾", layout="wide")
    ss = st.session_state
    ss.setdefault("parsed", {})      # file key -> invoice from Document AI
    ss.setdefault("history", [])     # invoices the clerk saved

    with st.sidebar:
        st.header("DocIntel")
        st.write("Accounts payable, Hudson Meridian Trust")
        st.markdown("1. Upload an invoice\n2. Document AI reads it\n3. Checks verify it\n"
                    "4. Correct anything wrong\n5. Save and export")
        st.metric("Invoices saved this session", len(ss.history))
        if st.button("Clear session"):
            ss.parsed, ss.history = {}, []
            st.rerun()

    st.title("🧾 DocIntel: invoice parsing")
    st.caption("Upload an invoice. Document AI extracts it, rule checks verify it, "
               "you fix anything that's wrong, then save and export.")

    uploaded = st.file_uploader("Invoice (PDF or image)", type=list(MIME_TYPES))
    if uploaded:
        file_key = f"{uploaded.name}-{uploaded.size}"
        if file_key not in ss.parsed:                       # only call Document AI once per file
            with st.spinner("Document AI is reading the invoice..."):
                start = time.perf_counter()
                invoice = extract_invoice(uploaded.getvalue(),
                                          MIME_TYPES[uploaded.name.rsplit(".", 1)[-1].lower()])
                invoice["seconds"] = round(time.perf_counter() - start, 1)
            ss.parsed[file_key] = invoice
        invoice = ss.parsed[file_key]

        st.caption(f"Read {uploaded.name} in {invoice['seconds']} s · {invoice['page_count']} page(s) · "
                   f"{len(invoice['line_items'])} line item(s)")
        summary = st.container()                           # filled in once the checks have run

        left, right = st.columns([3, 2], gap="large")
        with left:
            st.subheader("Extracted fields")
            fields_df = st.data_editor(
                fields_table(invoice), key=f"fields-{file_key}", hide_index=True, width="stretch",
                disabled=["Field", "Confidence"],
                column_config={"key": None,
                               "Value": st.column_config.TextColumn("Value (click to edit)"),
                               "Confidence": st.column_config.NumberColumn("Confidence", format="%d%%")})
            st.subheader("Line items")
            lines_df = st.data_editor(
                lines_table(invoice), key=f"lines-{file_key}", num_rows="dynamic", hide_index=True,
                width="stretch",
                column_config={"description": st.column_config.TextColumn("Description", width="large"),
                               "quantity": st.column_config.NumberColumn("Qty"),
                               "unit_price": st.column_config.NumberColumn("Unit price", format="%.2f"),
                               "amount": st.column_config.NumberColumn("Amount", format="%.2f")})
            st.caption("Missing a line? Add it in the empty row at the bottom of the table.")

        current = apply_edits(invoice, fields_df, lines_df)
        seen = [h["Invoice #"] for h in ss.history if h["file_key"] != file_key]
        results = run_checks(current, seen)
        result = verdict(results)

        with right:
            st.subheader("Checks")
            (st.success if result == "READY" else st.warning)(f"Verdict: {result}")
            for r in results:
                icon = "✅" if r["status"] == "pass" else "❌"
                st.markdown(f"{icon} **{r['check']}**  \n{r['detail']}")

        fields = {k: f["value"] for k, f in current["fields"].items()}
        with summary:
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Supplier", fields.get("supplier_name", "-"))
            c2.metric("Invoice #", fields.get("invoice_id", "-"))
            c3.metric("Total", money(fields.get("total_amount")))
            c4.metric("Verdict", result)

        st.divider()
        stem = uploaded.name.rsplit(".", 1)[0]
        record = {"file": uploaded.name, "verdict": result, "fields": fields,
                  "line_items": current["line_items"], "checks": results,
                  "processed_at": datetime.now().isoformat(timespec="seconds")}
        b1, b2, b3 = st.columns(3)
        b1.download_button("Download JSON", json.dumps(record, indent=2, default=str),
                           file_name=f"{stem}.json", mime="application/json")
        b2.download_button("Download line items (CSV)", pd.DataFrame(current["line_items"]).to_csv(index=False),
                           file_name=f"{stem}_lines.csv", mime="text/csv")
        if b3.button("Save to history", type="primary"):
            ss.history = [h for h in ss.history if h["file_key"] != file_key] + [{
                "file_key": file_key, "File": uploaded.name, "Supplier": fields.get("supplier_name", ""),
                "Invoice #": fields.get("invoice_id", ""), "Total": money(fields.get("total_amount")),
                "Verdict": result, "Saved at": datetime.now().strftime("%H:%M:%S")}]
            st.rerun()

    if ss.history:
        st.subheader("Processed this session")
        history = pd.DataFrame(ss.history).drop(columns="file_key")
        st.dataframe(history, hide_index=True, width="stretch")
        st.download_button("Download history (CSV)", history.to_csv(index=False),
                           file_name="docintel_history.csv", mime="text/csv")


if __name__ == "__main__":
    main()