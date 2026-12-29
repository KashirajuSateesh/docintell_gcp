"""DocIntel stage 1: upload an invoice, Document AI reads it, rule checks verify it,
the clerk corrects anything wrong, then saves and exports it.
Run with:  streamlit run app.py
"""
import asyncio
import json
import time
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from services import bucket
from services.checks import run_checks, verdict
from services.docai import HEADER_FIELDS, extract_invoice, to_number

from google.adk.runners import InMemoryRunner
from google.genai import types

from agents.invoice_auditor.agent import root_agent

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
    review, inbox, chat = st.tabs(["Upload and review", "Inbox (bucket)", "Ask the auditor"])
    with review:
        review_tab(ss)
    with inbox:
        inbox_tab()
    with chat:
        chat_tab(ss)


# ---------- tab 1: upload here, parse here, review and correct ----------
def review_tab(ss):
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


# ---------- tab 2: event-driven, the cloud function does the work ----------
def show_result(record: dict):
    """Show one result from processed/: verdict, checks, fields, line items."""
    (st.success if record["verdict"] == "READY" else st.warning)(f"Verdict: {record['verdict']}")
    left, right = st.columns([1, 1], gap="large")
    with left:
        st.markdown("**Checks**")
        for r in record["checks"]:
            icon = "✅" if r["status"] == "pass" else "❌"
            st.markdown(f"{icon} **{r['check']}**  \n{r['detail']}")
    with right:
        st.markdown("**Fields**")
        confidence = record.get("confidence", {})
        st.dataframe(pd.DataFrame([{"Field": label, "Value": record["fields"].get(key, ""),
                                    "Confidence": f"{confidence[key]:.0%}" if key in confidence else ""}
                                   for key, label in HEADER_FIELDS.items()]),
                     hide_index=True, width="stretch")
    st.markdown("**Line items**")
    st.dataframe(pd.DataFrame(record["line_items"], columns=LINE_COLUMNS), hide_index=True, width="stretch")


def inbox_tab():
    if not bucket.BUCKET_NAME:
        st.info("Add BUCKET_NAME to your .env to use the inbox.")
        return
    st.caption(f"Files sent here go to gs://{bucket.BUCKET_NAME}/incoming/. The Cloud Run function "
               "processes each one automatically and writes the result to processed/.")

    # 1. send files to the bucket, then wait for the cloud function's results
    files = st.file_uploader("Send invoices to the bucket", type=list(MIME_TYPES),
                             accept_multiple_files=True, key="inbox_upload")
    if files and st.button(f"Send {len(files)} file(s) to the bucket", type="primary"):
        sent_at = datetime.now(timezone.utc)
        for f in files:
            bucket.upload_invoice(f.getvalue(), f.name, f.type)
        waiting = {f.name: bucket.result_name_for(f.name) for f in files}
        with st.status(f"Uploaded {len(files)} file(s). Waiting for the cloud function...", expanded=True) as status:
            deadline = time.time() + 90                     # the first run can be slow (cold start)
            while waiting and time.time() < deadline:
                for name, result_name in list(waiting.items()):
                    record = bucket.get_result(result_name, newer_than=sent_at)
                    if record:
                        st.write(f"{name}: **{record['verdict']}** "
                                 f"({(datetime.now(timezone.utc) - sent_at).seconds} s)")
                        del waiting[name]
                if waiting:
                    time.sleep(2)
            if waiting:
                status.update(label=f"Still waiting for {len(waiting)} file(s). Check Cloud Run logs, then refresh.",
                              state="error")
            else:
                status.update(label="All files processed by the cloud function", state="complete")

    # 2. everything already processed
    st.subheader("Processed invoices")
    st.button("Refresh")                                    # any click re-runs the page and re-reads the bucket
    results = bucket.list_results()
    if not results:
        st.info("Nothing in processed/ yet. Send an invoice above, or upload one to incoming/ in the Console.")
        return
    ready = sum(r["verdict"] == "READY" for r in results)
    c1, c2, c3 = st.columns(3)
    c1.metric("Processed", len(results))
    c2.metric("Ready", ready)
    c3.metric("Needs review", len(results) - ready)
    table = pd.DataFrame([{"Processed at": r.get("processed_at", "").replace("T", " ")[:19],
                           "File": r["file"].removeprefix("incoming/"),
                           "Supplier": r["fields"].get("supplier_name", ""),
                           "Invoice #": r["fields"].get("invoice_id", ""),
                           "Total": money(r["fields"].get("total_amount")),
                           "Verdict": r["verdict"]} for r in results])
    st.dataframe(table, hide_index=True, width="stretch")

    # 3. open one result
    labels = [f"{r['file'].removeprefix('incoming/')} · {r['verdict']}" for r in results]
    choice = st.selectbox("Open a result", range(len(results)), format_func=lambda i: labels[i])
    show_result(results[choice])

# ---------- tab 3: chat with the ADK agent ----------
@st.cache_resource
def setup_tracing():
    """Send ADK's traces (agent, model and tool steps) to Cloud Trace. Runs once per app start."""
    import os

    from opentelemetry import trace
    from opentelemetry.exporter.cloud_trace import CloudTraceSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    os.environ.setdefault("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")  # let ADK record prompts too

    provider = TracerProvider(resource=Resource.create({"service.name": "docintel-streamlit"}))
    provider.add_span_processor(BatchSpanProcessor(CloudTraceSpanExporter(project_id=os.environ["PROJECT_ID"])))
    trace.set_tracer_provider(provider)
    return provider


@st.cache_resource
def agent_runtime():
    """One runner and one event loop for the whole app (created once, reused on every rerun)."""
    setup_tracing()
    return asyncio.new_event_loop(), InMemoryRunner(agent=root_agent, app_name="docintel")


async def _ask_agent(runner, session_id: str, question: str):
    """Send one question; return the final answer and the tools used. Everything is recorded in Cloud Trace."""
    from opentelemetry import trace

    message = types.Content(role="user", parts=[types.Part(text=question)])
    answer, tools_used, sources = "", [], []
    with trace.get_tracer("docintel").start_as_current_span("chat_question") as span:
        span.set_attribute("chat.question", question)
        async for event in runner.run_async(user_id="clerk", session_id=session_id, new_message=message):
            for call in event.get_function_calls() or []:          # the agent decided to call a tool
                tools_used.append(call.name)
                span.add_event("tool_call", {"tool": call.name, "args": json.dumps(call.args or {})})
            for result in event.get_function_responses() or []:   # what the tool returned
                span.add_event("tool_result", {"tool": result.name,
                                               "result": json.dumps(result.response, default=str)[:2000]})
                sources += (result.response or {}).get("clauses", [])
            if event.is_final_response() and event.content and event.content.parts:
                answer = "".join(part.text or "" for part in event.content.parts)
        span.set_attribute("chat.tools_used", ", ".join(tools_used))
        span.set_attribute("chat.answer", answer[:2000])
        
    return answer, tools_used, sources


def chat_tab(ss):
    loop, runner = agent_runtime()
    if "chat_session_id" not in ss:                       # one ADK session per browser session
        session = loop.run_until_complete(
            runner.session_service.create_session(app_name="docintel", user_id="clerk"))
        ss.chat_session_id, ss.chat_history = session.id, []

    st.caption("Ask about processed invoices, or ask the auditor to process a file from samples/.")
    if st.button("New conversation"):
        del ss["chat_session_id"]
        st.rerun()

    for msg in ss.chat_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["text"])
            if msg.get("tools"):
                st.caption("Tools used: " + ", ".join(msg["tools"]))
            if msg.get("sources"):
                with st.expander(f"Clauses cited ({len(msg['sources'])})"):
                    for s in msg["sources"]:
                        st.markdown(f"**{s['citation']}** · {s['section']} · {s['source']}  \n{s['text']}")

    question = st.chat_input("Which invoices need review, and why?")
    if question:
        ss.chat_history.append({"role": "user", "text": question})
        with st.spinner("The auditor is working..."):
            answer, tools_used, sources = loop.run_until_complete(
                _ask_agent(runner, ss.chat_session_id, question))
        setup_tracing().force_flush()                      # send this question's spans to Cloud Trace now
        used = [s for s in sources if s["citation"] in (answer or "")]   # only clauses the answer cites
        ss.chat_history.append({"role": "assistant", "text": answer or "(no answer)",
                                "tools": tools_used, "sources": used})
        st.rerun()


if __name__ == "__main__":
    main()