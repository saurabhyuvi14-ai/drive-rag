"""API and answer rules, with stand-ins for Drive, OpenSearch and the models."""
import time
from threading import Event

import pytest
from fastapi.testclient import TestClient
from opensearchpy.exceptions import ConnectionError as SearchDown

import cache
import rag
from api import jobs
from api.main import app
from connectors.google_drive import DriveError
from embedding.embedder import ModelError

client = TestClient(app)


def hit(file_name, score):
    return {"file_name": file_name, "section": "S", "pages": [1], "url": "", "score": score, "chunk_text": f"text of {file_name}"}


def fail(error):
    def run(*args, **kwargs):
        raise error
    return run


@pytest.fixture
def world(monkeypatch):
    """Two good matches from one file, one from another, and one weak match."""
    cache.clear()
    state = {"version": "1", "filters": [], "hits": [hit("a.pdf", .8), hit("b.docx", .7), hit("a.pdf", .68), hit("weak.txt", .4)], "reply": {"quote": "text of a.pdf", "found": True, "answer": "30 days."}, "prompts": []}
    monkeypatch.setattr(rag, "embed_query", lambda q: None)
    monkeypatch.setattr(rag.index, "search", lambda q, v, filters: state["filters"].append(filters) or state["hits"])
    monkeypatch.setattr(rag.index, "version", lambda: state["version"])
    monkeypatch.setattr(rag, "_generate", lambda p: state["prompts"].append(p) or state["reply"])
    return state


def ask(query="What is the refund policy?", **filters):
    return client.post("/ask", json={"query": query, **filters})


def test_sources_are_unique_and_contain_the_quote(world):
    body = ask().json()
    assert body["answer"] == "30 days." and body["sources"] == ["a.pdf"]
    assert len(body["matches"]) == 2 and "weak.txt" not in world["prompts"][0]


def test_irrelevant_question_never_calls_the_llm(world):
    world["hits"] = [hit("a.pdf", .4)]
    assert ask().json() == {"answer": rag.REFUSAL, "sources": [], "matches": [], "cached": False}
    assert world["prompts"] == []


@pytest.mark.parametrize("change", [{"found": False}, {"quote": "an invented rule"}, {"quote": ""}, {"answer": " "}])
def test_no_answer_or_no_evidence_is_refused(world, change):
    world["reply"].update(change)
    assert ask().json() == {"answer": rag.REFUSAL, "sources": [], "matches": [], "cached": False}


@pytest.mark.parametrize("query", ["", "   ", "x" * 501])
def test_bad_questions(query):
    assert ask(query).status_code == 422


@pytest.mark.parametrize("error, text", [(ModelError("x"), "Ollama"), (SearchDown("N/A", "x", Exception()), "OpenSearch")])
def test_service_down(world, monkeypatch, error, text):
    monkeypatch.setattr(rag.index, "search", fail(error))
    r = ask()
    assert r.status_code == 503 and text in r.json()["detail"]


def test_repeated_question_uses_the_cache_until_documents_change(world):
    assert ask("Refund policy?").json()["cached"] is False
    again = ask("  refund  POLICY ").json()
    assert again["cached"] is True and again["answer"] == "30 days." and len(world["prompts"]) == 1
    assert ask("Refund policy?", folders=["HR"]).json()["cached"] is False  # other filters, other answer
    world["version"] = "2"  # a sync changed something
    assert ask("Refund policy?").json()["cached"] is False


def test_errors_are_not_cached(world, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(rag, "_generate", fail(ModelError("x")))
        assert ask().status_code == 503
    assert ask().json()["answer"] == "30 days."


def test_only_given_filters_reach_the_search(world):
    ask(file_names=["a.pdf"], folders=["HR"])
    assert world["filters"] == [{"file_name": ["a.pdf"], "folder": ["HR"]}]


def finish():
    for _ in range(200):
        if (state := client.get("/sync-status").json())["status"] != "running":
            return state
        time.sleep(0.01)
    raise AssertionError("sync did not finish")


def test_sync_runs_in_the_background_one_at_a_time(monkeypatch):
    go = Event()

    def slow(full, progress):
        progress(1, 4, "Leave.pdf")
        go.wait(5)
        return {"added": [{"file_name": "a", "chunks": 2}], "updated": [], "removed": ["b"], "failed": [], "unchanged": 1}
    monkeypatch.setattr(jobs.sync, "sync", slow)
    assert client.post("/sync-drive").status_code == 202
    while (state := client.get("/sync-status").json())["total"] == 0:
        time.sleep(0.01)
    assert (state["status"], state["done"], state["total"], state["current"]) == ("running", 1, 4, "Leave.pdf")
    assert client.post("/sync-drive").status_code == 409
    go.set()
    state = finish()
    assert state["status"] == "done" and state["report"]["removed"] == ["b"]


@pytest.mark.parametrize("error, text", [
    (DriveError("Key file not found"), "Key file"), (ModelError("x"), "Ollama"),
    (SearchDown("N/A", "x", Exception()), "OpenSearch"), (KeyError("bug"), "server log")])
def test_sync_failure_is_reported_and_can_be_retried(monkeypatch, error, text):
    monkeypatch.setattr(jobs.sync, "sync", fail(error))
    for _ in range(2):
        assert client.post("/sync-drive").status_code == 202
        state = finish()
        assert state["status"] == "failed" and text in state["error"]


def test_page_and_its_files_are_served():
    page = client.get("/")
    assert page.status_code == 200 and "Drive Assistant" in page.text
    for path in ("/static/app.js", "/static/style.css"):
        assert path in page.text and client.get(path).status_code == 200
