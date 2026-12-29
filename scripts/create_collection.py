"""D2: create the Agent Retrieval collection for contract chunks. Run once."""
import os

from dotenv import load_dotenv
from google.cloud import vectorsearch_v1

load_dotenv()
PROJECT = os.environ["PROJECT_ID"]
LOCATION = os.environ["VECTOR_LOCATION"]
COLLECTION_ID = os.environ["COLLECTION_ID"]

# What each Data Object (one contract chunk) holds
data_schema = {
    "type": "object",
    "properties": {
        "text": {"type": "string"},            # the clause text (keyword search + re-ranking)
        "section": {"type": "string"},         # e.g. "2. Pricing and Shipping"
        "clause": {"type": "string"},          # e.g. "2.2"
        "vendor": {"type": "string"},
        "contract_id": {"type": "string"},     # same across versions, e.g. SA-NW-2026
        "version": {"type": "number"},
        "effective_from": {"type": "number"},  # YYYYMMDD
        "effective_to": {"type": "number"},    # YYYYMMDD, 99991231 = still in force
        "status": {"type": "string"},          # active | superseded
        "doc_type": {"type": "string"},        # contract
        "page": {"type": "number"},
        "source_uri": {"type": "string"},
        "content_hash": {"type": "string"},
        "ingested_at": {"type": "string"},
    },
}
# The vector field: our own 768-number gemini-embedding-001 vectors
vector_schema = {"embedding": {"dense_vector": {"dimensions": 768}}}

client = vectorsearch_v1.VectorSearchServiceClient()
operation = client.create_collection(
    request=vectorsearch_v1.CreateCollectionRequest(
        parent=f"projects/{PROJECT}/locations/{LOCATION}",
        collection_id=COLLECTION_ID,
        collection=vectorsearch_v1.Collection(data_schema=data_schema, vector_schema=vector_schema),
    )
)
print("Creating collection... (can take a minute)")
print("Created:", operation.result().name)