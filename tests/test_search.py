"""Search checks against a real OpenSearch, in a separate test index. Skipped if it is not running."""
import numpy as np
import pytest

import config as C
from search import index


def vec(*values):
    v = np.zeros(C.EMBED_DIM, dtype="float32")
    v[: len(values)] = values
    return v / np.linalg.norm(v)


def chunk(doc, n, text):
    return {"chunk_id": f"{doc}:{n}", "doc_id": doc, "file_name": f"{doc}.pdf", "folder": "", "source": "gdrive", "url": "",
            "modified": "2026-12-29T10:00:00Z", "section": "", "pages": [1], "chunk_text": text}


@pytest.fixture(autouse=True)
def test_index(monkeypatch):
    if not index.client().ping():
        pytest.skip("OpenSearch is not running")
    monkeypatch.setattr(C, "INDEX", "drive-chunks-test")
    index.client().indices.delete(index=C.INDEX, ignore=[404])
    index.save_document("a", [chunk("a", 0, "refund"), chunk("a", 1, "leave")], [vec(1, 0), vec(0, 1)])
    index.save_document("b", [chunk("b", 0, "gifts")], [vec(1, 1)])
    yield
    index.client().indices.delete(index=C.INDEX, ignore=[404])


def test_best_match_first_with_true_cosine_score():
    hits = index.search("", vec(1, 0), k=3)
    assert [h["chunk_text"] for h in hits] == ["refund", "gifts", "leave"]
    assert [h["score"] for h in hits] == pytest.approx([1, 0.707, 0], abs=0.002)
    assert "embedding" not in hits[0]


def test_filter_by_file():
    assert [h["file_name"] for h in index.search("", vec(1, 0), k=3, filters={"file_name": ["b.pdf"]})] == ["b.pdf"]


def test_saving_a_shorter_version_removes_old_chunks():
    index.save_document("a", [chunk("a", 0, "new refund")], [vec(1, 0)])
    assert {h["chunk_text"] for h in index.search("", vec(1, 0), k=9)} == {"new refund", "gifts"}


def test_delete_document():
    index.delete_document("a")
    assert [h["doc_id"] for h in index.search("", vec(1, 0), k=9)] == ["b"]


def test_exact_word_beats_a_closer_vector():
    assert index.search("gifts", vec(3, 2), k=1)[0]["chunk_text"] == "gifts"
    index.save_document("c", [chunk("c", 0, "SOP-SEC-014 laptop loss")], [vec(0, 0, 1)])
    assert "SOP-SEC-014" in [h["chunk_text"] for h in index.search("What is SOP-SEC-014?", vec(1, 0), k=2)][0]


def test_filter_by_folder_applies_to_both_kinds_of_search():
    index.save_document("c", [{**chunk("c", 0, "refund"), "folder": "HR"}], [vec(0, 1)])
    assert [h["doc_id"] for h in index.search("refund", vec(1, 0), k=3, filters={"folder": ["HR"]})] == ["c"]


def test_every_change_gives_a_new_version():
    first = index.version()
    assert index.version() == first
    index.delete_document("a")
    assert index.version() != first
