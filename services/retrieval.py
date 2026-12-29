"""Hybrid retrieval over contract chunks:
filter (vendor + version in force on a date) -> dense search top 20 + keyword search top 20
-> Reciprocal Rank Fusion -> Vertex semantic re-ranker -> top k (default 3)."""
from datetime import date

from google.api_core import exceptions
from google.cloud import vectorsearch_v1

from services.embeddings import embed_text
from services.vector_store import COLLECTION, search_client

from opentelemetry import trace

tracer = trace.get_tracer("docintel.retrieval")

CANDIDATES = 20
RANKER_MODEL = "semantic-ranker-default@latest"


def version_filter(vendor: str, as_of: int) -> dict:
    """Only chunks of the contract version in force on as_of (YYYYMMDD), optionally for one vendor."""
    conditions = [{"effective_from": {"$lte": as_of}}, {"effective_to": {"$gt": as_of}}]
    if vendor:
        conditions.append({"vendor": {"$eq": vendor}})
    return {"$and": conditions}


def _request(query: str, query_vector: list[float], filter: dict, top_k: int, rerank: bool):
    ranker = {"rrf": {"weights": [1.0, 1.0]}}                      # equal say for dense and keyword
    if rerank:
        ranker["vertex_ranker"] = {
            "model": RANKER_MODEL, "top_n": CANDIDATES,
            "text_record_spec": {"query": query, "title_template": "{section}", "content_template": "{text}"},
        }
    return vectorsearch_v1.BatchSearchDataObjectsRequest(
        parent=COLLECTION,
        searches=[
            {"vector_search": {"search_field": "embedding", "vector": {"values": query_vector},
                               "filter": filter, "top_k": CANDIDATES,
                               "output_fields": {"data_fields": ["*"]}}},
            {"text_search": {"search_text": query, "data_field_names": ["text", "section"],
                             "filter": filter, "top_k": CANDIDATES,
                             "output_fields": {"data_fields": ["*"]}}},
        ],
        combine={"ranker": ranker, "top_k": top_k},
    )


def _objects(response) -> list[dict]:
    """Pull the data fields out of the response, in ranked order, without duplicates.
    Handles both a merged list of results and results grouped per search."""
    rows, seen = [], set()
    for result in response.results:
        items = list(result.results) if type(result).__name__ == "SearchDataObjectsResponse" else [result]
        for item in items:
            data = dict(item.data_object.data)
            key = (data["contract_id"], data["version"], data["clause"])
            if key not in seen:
                seen.add(key)
                rows.append(data)
    return rows


def hybrid_search(query: str, vendor: str = "", as_of: int | None = None, top_k: int = 3) -> dict:
    as_of = as_of or int(date.today().strftime("%Y%m%d"))
    with tracer.start_as_current_span("contract_search") as span:
        span.set_attribute("retrieval.query", query)
        span.set_attribute("retrieval.vendor", vendor or "(all)")
        span.set_attribute("retrieval.as_of", as_of)
        with tracer.start_as_current_span("embed_query"):
            query_vector = embed_text(query, "RETRIEVAL_QUERY")
        filter = version_filter(vendor, as_of)
        with tracer.start_as_current_span("hybrid_search_rrf_rerank"):
            try:
                response = search_client().batch_search_data_objects(
                    request=_request(query, query_vector, filter, top_k, rerank=True))
                reranked = True
            except (exceptions.FailedPrecondition, exceptions.InvalidArgument) as error:
                span.add_event("reranker_unavailable", {"error": error.message[:200]})
                response = search_client().batch_search_data_objects(
                    request=_request(query, query_vector, filter, top_k, rerank=False))
                reranked = False
        chunks = _objects(response)[:top_k]
        span.set_attribute("retrieval.reranked", reranked)
        span.set_attribute("retrieval.result_count", len(chunks))
        span.set_attribute("retrieval.citations", ", ".join(
            f"{c['contract_id']} v{int(c['version'])} {c['clause']}" for c in chunks))
    return {"reranked": reranked, "as_of": as_of, "chunks": chunks}

def _clause_order(clause: str) -> tuple:
    """'2.2' -> (0, 2, 2); 'A.3' -> (1, 3): numbered clauses first, then schedule rows."""
    head, _, tail = clause.partition(".")
    if head.isdigit():
        return (0, int(head), int(tail) if tail.isdigit() else 0)
    return (1, int(tail) if tail.isdigit() else 0, 0)


def get_contract_clauses(vendor: str, as_of: int) -> list[dict]:
    """Every clause of the vendor's contract version in force on as_of. A direct fetch: no embedding, no search."""
    from services.vector_store import query_objects

    with tracer.start_as_current_span("contract_fetch") as span:
        span.set_attribute("retrieval.vendor", vendor)
        span.set_attribute("retrieval.as_of", as_of)
        clauses = sorted((dict(o.data) for o in query_objects(version_filter(vendor, as_of))),
                         key=lambda c: _clause_order(c["clause"]))
        span.set_attribute("retrieval.result_count", len(clauses))
        if clauses:
            span.set_attribute("retrieval.contract", f"{clauses[0]['contract_id']} v{int(clauses[0]['version'])}")
    return clauses