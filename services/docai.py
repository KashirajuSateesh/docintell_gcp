"""Invoice parsing with Google Document AI.

parse_invoice()   sends the file to the Invoice Parser and returns Google's raw result
normalize()       turns that raw result into a small, clean dictionary our app understands
extract_invoice() does both in one call (this is the function a future ADK agent will use as a tool)
"""
import os
import re
from datetime import date

from dotenv import load_dotenv
from google.api_core.client_options import ClientOptions
from google.cloud import documentai

load_dotenv()
PROJECT_ID = os.environ["PROJECT_ID"]
LOCATION = os.environ.get("DOCAI_LOCATION", "us")
PROCESSOR_ID = os.environ["INVOICE_PROCESSOR_ID"]

# Friendly names for the fields we show first (Document AI's own names on the left)
HEADER_FIELDS = {
    "supplier_name": "Supplier",
    "invoice_id": "Invoice #",
    "invoice_date": "Invoice date",
    "due_date": "Due date",
    "purchase_order": "PO number",
    "net_amount": "Subtotal",
    "total_tax_amount": "Tax",
    "total_amount": "Total",
    "currency": "Currency",
    "receiver_name": "Bill to",
}
MONEY_FIELDS = {"net_amount", "total_tax_amount", "total_amount", "freight_amount", "amount_paid_since_last_invoice"}
DATE_FIELDS = {"invoice_date", "due_date", "delivery_date", "ship_date"}

_client = None


def _get_client() -> documentai.DocumentProcessorServiceClient:
    """Create the Document AI client once and reuse it."""
    global _client
    if _client is None:
        _client = documentai.DocumentProcessorServiceClient(
            client_options=ClientOptions(api_endpoint=f"{LOCATION}-documentai.googleapis.com")
        )
    return _client


def parse_invoice(file_bytes: bytes, mime_type: str = "application/pdf") -> documentai.Document:
    """Send one invoice (PDF, PNG, JPG or TIFF) to the Invoice Parser. Returns Google's raw Document."""
    client = _get_client()
    request = documentai.ProcessRequest(
        name=client.processor_path(PROJECT_ID, LOCATION, PROCESSOR_ID),
        raw_document=documentai.RawDocument(content=file_bytes, mime_type=mime_type),
    )
    return client.process_document(request=request).document


def to_number(text) -> float | None:
    """'$2,245.00' -> 2245.0 ; '10' -> 10.0 ; '32\\n32' -> 32.0 (first number only) ; '' -> None"""
    if text is None:
        return None
    match = re.search(r"-?\d[\d,]*(?:\.\d+)?", str(text))
    if not match:
        return None
    try:
        return float(match.group().replace(",", ""))
    except ValueError:
        return None


def _clean_value(entity):
    """Dates become 'YYYY-MM-DD', money becomes a number, everything else stays text."""
    if entity.type_ in DATE_FIELDS:
        d = entity.normalized_value.date_value
        if d.year:
            return date(d.year, d.month, d.day).isoformat()
    if entity.type_ in MONEY_FIELDS:
        number = to_number(entity.mention_text)
        return number if number is not None else to_number(entity.normalized_value.text)
    return entity.mention_text.replace("\n", " ").strip()


def _split_line_item(entity) -> list[dict]:
    """One line_item entity can hold several table rows (repeated columns). Split them back into rows."""
    columns = {}
    for p in entity.properties:
        columns.setdefault(p.type_.replace("line_item/", ""), []).append(p.mention_text.strip())
    n_rows = max(len(columns.get("amount", [])), 1)          # one amount per row is the most reliable signal
    for key, values in columns.items():
        lines = values[0].split("\n") if len(values) == 1 else values
        if len(values) == 1 and n_rows > 1 and len(lines) == n_rows:
            columns[key] = lines                             # one text block covering several rows
    return [{key: (values[i] if i < len(values) else "") for key, values in columns.items()}
            for i in range(n_rows)]


def normalize(document) -> dict:
    """Turn the raw Document into {"fields": {...}, "line_items": [...], "page_count": n}."""
    fields, line_items = {}, []
    for entity in document.entities:
        if entity.type_ == "line_item":
            for row in _split_line_item(entity):
                line_items.append({
                    "description": row.get("description", "").replace("\n", " ").strip(),
                    "quantity": to_number(row.get("quantity")),
                    "unit_price": to_number(row.get("unit_price")),
                    "amount": to_number(row.get("amount")),
                    "confidence": round(float(entity.confidence), 2),
                })
            continue
        # a field can appear more than once; keep the one Document AI is most sure about
        current = fields.get(entity.type_)
        if current is None or entity.confidence > current["confidence"]:
            fields[entity.type_] = {
                "value": _clean_value(entity),
                "raw_text": entity.mention_text.replace("\n", " ").strip(),
                "confidence": round(float(entity.confidence), 2),
            }
    return {"fields": fields, "line_items": line_items, "page_count": len(document.pages)}


def extract_invoice(file_bytes: bytes, mime_type: str = "application/pdf") -> dict:
    """Parse and normalize in one step."""
    return normalize(parse_invoice(file_bytes, mime_type))