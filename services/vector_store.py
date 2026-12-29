"""Step 6: store contract chunks as Data Objects in the Agent Retrieval collection, and keep versions valid."""
import os

from dotenv import load_dotenv
from google.cloud import vectorsearch_v1
from google.protobuf import field_mask_pb2

load_dotenv()
COLLECTION = (f"projects/{os.environ['PROJECT_ID']}/locations/{os.environ.get('VECTOR_LOCATION', 'us-central1')}"
              f"/collections/{os.environ.get('COLLECTION_ID', 'contract-chunks')}")
_clients = {}


def data_client():
    if "data" not in _clients:
        _clients["data"] = vectorsearch_v1.DataObjectServiceClient()
    return _clients["data"]


def search_client():
    if "search" not in _clients:
        _clients["search"] = vectorsearch_v1.DataObjectSearchServiceClient()
    return _clients["search"]


def query_objects(filter: dict) -> list:
    """All Data Objects matching a filter, e.g. {"contract_id": {"$eq": "SA-NW-2026"}}."""
    request = vectorsearch_v1.QueryDataObjectsRequest(
        parent=COLLECTION, filter=filter, output_fields=vectorsearch_v1.OutputFields(data_fields=["*"]))
    return list(search_client().query_data_objects(request=request))


def _version_filter(contract_id: str, version: int) -> dict:
    return {"$and": [{"contract_id": {"$eq": contract_id}}, {"version": {"$eq": version}}]}


def delete_version(contract_id: str, version: int) -> int:
    """Remove the chunks of one contract version (so re-ingesting the same file never duplicates)."""
    objects = query_objects(_version_filter(contract_id, version))
    for obj in objects:
        data_client().delete_data_object(name=obj.name)
    return len(objects)


def store_chunks(chunks: list[dict], vectors: list[list[float]]) -> int:
    """Create one Data Object per chunk: its data fields plus its embedding. Max 1000 per batch."""
    requests = [vectorsearch_v1.CreateDataObjectRequest(
        parent=COLLECTION, data_object_id=chunk["id"],
        data_object=vectorsearch_v1.DataObject(data=chunk["data"],
                                               vectors={"embedding": {"dense": {"values": vector}}}))
        for chunk, vector in zip(chunks, vectors)]
    for start in range(0, len(requests), 1000):
        data_client().batch_create_data_objects(request=vectorsearch_v1.BatchCreateDataObjectsRequest(
            parent=COLLECTION, requests=requests[start:start + 1000]))
    return len(requests)


def set_validity(contract_id: str, version: int, effective_to: int, status: str) -> int:
    """Change only effective_to and status on every chunk of one version (e.g. when it gets superseded)."""
    objects = query_objects(_version_filter(contract_id, version))
    for obj in objects:
        data_client().update_data_object(request=vectorsearch_v1.UpdateDataObjectRequest(
            data_object=vectorsearch_v1.DataObject(name=obj.name,
                                                   data={"effective_to": effective_to, "status": status}),
            update_mask=field_mask_pb2.FieldMask(paths=["data.effective_to", "data.status"])))
    return len(objects)