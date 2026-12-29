"""OpenSearch: store chunk text, vectors and metadata, and find the closest chunks."""
from functools import lru_cache
from uuid import uuid4

import numpy as np
from opensearchpy import OpenSearch, helpers

import config as C

CANDIDATES = 20  # results taken from each kind of search before they are combined

MAPPING = {
    "settings": {"index": {"knn": True, "number_of_shards": 1, "number_of_replicas": 0}},
    "mappings": {
        "dynamic": "strict",  # a misspelled field is an error, not a new field
        "properties": {
            "chunk_id": {"type": "keyword"},
            "chunk_no": {"type": "integer"},
            "doc_id": {"type": "keyword"},
            "file_name": {"type": "keyword"},
            "folder": {"type": "keyword"},
            "source": {"type": "keyword"},
            "url": {"type": "keyword", "index": False},
            "modified": {"type": "date"},
            "section": {"type": "text", "analyzer": "english"},
            "pages": {"type": "integer"},
            "chunk_text": {"type": "text", "analyzer": "english"},
            "embedding": {
                "type": "knn_vector",
                "dimension": C.EMBED_DIM,
                "method": {"name": "hnsw", "engine": "lucene", "space_type": "cosinesimil"},
            },
        },
    },
}


@lru_cache(maxsize=1)
def client() -> OpenSearch:
    return OpenSearch(C.OPENSEARCH_URL, timeout=30)


def ensure_index() -> None:
    if not client().indices.exists(index=C.INDEX):
        client().indices.create(index=C.INDEX, body=MAPPING)
        _mark_changed()


def _mark_changed() -> None:
    """Give the stored documents a new version, so cached answers are not used again."""
    client().indices.put_mapping(index=C.INDEX, body={"_meta": {"version": uuid4().hex}})


def version() -> str:
    ensure_index()
    return client().indices.get_mapping(index=C.INDEX)[C.INDEX]["mappings"].get("_meta", {}).get("version", "")


def stored_documents() -> dict:
    """Return {doc_id: its metadata} for every stored document. Each one has exactly one chunk number 0."""
    ensure_index()
    hits = helpers.scan(client(), index=C.INDEX, query={
        "query": {"term": {"chunk_no": 0}}, "_source": ["doc_id", "file_name", "folder", "modified", "url"]})
    return {h["_source"]["doc_id"]: h["_source"] for h in hits}


def save_document(doc_id: str, chunks: list[dict], vectors) -> None:
    """Replace a document. Chunk 0 is written last: if this stops halfway, the next sync sees the old date and repeats it."""
    ensure_index()
    delete_document(doc_id, from_chunk=len(chunks))  # leftovers of a longer old version
    actions = [
        {"_index": C.INDEX, "_id": c["chunk_id"], "_source": {**c, "chunk_no": n, "embedding": v.tolist()}}
        for n, (c, v) in enumerate(zip(chunks, vectors))
    ]
    helpers.bulk(client(), reversed(actions), refresh=True)
    _mark_changed()


def delete_document(doc_id: str, from_chunk: int = 0) -> None:
    client().delete_by_query(index=C.INDEX, refresh=True, body={"query": {"bool": {"filter": [
        {"term": {"doc_id": doc_id}}, {"range": {"chunk_no": {"gte": from_chunk}}}]}}})
    _mark_changed()


def _find(query: dict) -> list[dict]:
    return client().search(index=C.INDEX, body={"size": CANDIDATES, "query": query})["hits"]["hits"]


def search(query: str, vector, k: int = C.TOP_K, filters: dict | None = None) -> list[dict]:
    """Hybrid search: by meaning (vectors) and by exact words (BM25), such as a code like SOP-SEC-014.
    filters = {metadata field: allowed values}, applied during the search, so k good results are still found.
    Returns the k best chunks, each with its cosine similarity as "score"."""
    ensure_index()
    allowed = [{"terms": {field: values}} for field, values in (filters or {}).items()]
    by_meaning = _find({"knn": {"embedding": {
        "vector": vector.tolist(), "k": CANDIDATES, **({"filter": {"bool": {"filter": allowed}}} if allowed else {})}}})
    by_words = _find({"bool": {"filter": allowed, "must": {"multi_match": {
        "query": query, "type": "most_fields", "fields": ["chunk_text", "section"]}}}})

    # Reciprocal rank fusion: the two scores cannot be compared, but the two rankings can.
    points, chunks = {}, {}
    for hits in (by_meaning, by_words):
        for rank, h in enumerate(hits, start=1):
            points[h["_id"]] = points.get(h["_id"], 0) + 1 / (60 + rank)
            chunks[h["_id"]] = h["_source"]
    results = []
    for chunk_id in sorted(points, key=points.get, reverse=True)[:k]:
        chunk = dict(chunks[chunk_id])
        score = float(np.dot(vector, chunk.pop("embedding")))  # vectors have length 1, so this is the cosine
        results.append({**chunk, "score": round(score, 3)})
    return results
