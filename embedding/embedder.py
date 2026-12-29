"""Text -> normalised vectors, using a local Ollama model."""
import httpx
import numpy as np

import config as C

BATCH = 16  # texts per request: much faster than one request per text


class ModelError(RuntimeError):
    """Ollama is not running, timed out, or the model is not downloaded."""


def _embed(texts: list[str]) -> np.ndarray:
    rows = []
    try:
        for i in range(0, len(texts), BATCH):
            r = httpx.post(f"{C.OLLAMA_URL}/api/embed", timeout=120,
                           json={"model": C.EMBED_MODEL, "input": texts[i : i + BATCH]})
            r.raise_for_status()
            rows += r.json()["embeddings"]
    except httpx.HTTPError as e:
        raise ModelError(f"Embedding failed. Is Ollama running? {e}") from e
    vectors = np.array(rows, dtype="float32")
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def embed_chunks(chunks: list[dict]) -> np.ndarray:
    """The file and section names are included, because short chunks often lack their topic word."""
    return _embed([f"search_document: {c['file_name']} > {c['section']}\n{c['chunk_text']}" for c in chunks])


def embed_query(query: str) -> np.ndarray:
    return _embed([f"search_query: {query}"])[0]
