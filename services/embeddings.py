"""Step 5: turn text into 768-number vectors with gemini-embedding-001 (Vertex AI, us-central1)."""
import os

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()
EMBED_MODEL = os.environ.get("EMBED_MODEL", "gemini-embedding-001")
DIMENSIONS = 768
_client = None


def _get_client():
    global _client
    if _client is None:
        _client = genai.Client(vertexai=True, project=os.environ["PROJECT_ID"],
                               location=os.environ.get("EMBED_REGION", "us-central1"))
    return _client


def embed_text(text: str, task_type: str) -> list[float]:
    """task_type: RETRIEVAL_DOCUMENT for chunks we store, RETRIEVAL_QUERY for questions."""
    result = _get_client().models.embed_content(
        model=EMBED_MODEL, contents=text,
        config=types.EmbedContentConfig(task_type=task_type, output_dimensionality=DIMENSIONS))
    return list(result.embeddings[0].values)


def embed_texts(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> list[list[float]]:
    """One call per text: gemini-embedding-001 on Vertex AI takes a single input per request."""
    return [embed_text(t, task_type) for t in texts]