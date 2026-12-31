"""Smart sync against a real OpenSearch, with the Nimbus files standing in for Google Drive."""
from pathlib import Path

import numpy as np
import pytest

import config as C
import sync
from search import index

NIMBUS = Path(__file__).resolve().parent.parent / "samples" / "nimbus"


@pytest.fixture
def drive(monkeypatch):
    """A pretend Drive: {doc_id: [path, modified, name, folder]}. It also counts downloads."""
    if not index.client().ping():
        pytest.skip("OpenSearch is not running")
    up = NIMBUS / "drive_upload"
    state = {"downloads": [], "files": {
        "refund": [up / "Policies/Refund_Policy.pdf", "2026-12-01T00:00:00Z", "Refund_Policy.pdf", "Policies"],
        "sop": [up / "SOPs/IT_Security_SOP.txt", "2026-12-01T00:00:00Z", "IT_Security_SOP.txt", "SOPs"],
        "leave": [up / "HR/Leave_Policy.docx", "2026-12-01T00:00:00Z", "Leave_Policy.docx", "HR"],
        "locked": [up / "Edge_Cases/Board_Minutes_Locked.pdf", "2026-12-01T00:00:00Z", "Board_Minutes_Locked.pdf", "Edge_Cases"],
    }}

    def listing(d, folder_id):
        return [{"doc_id": i, "file_name": n, "folder": f, "type": p.suffix[1:], "modified": m, "url": "", "source": "gdrive"}
                for i, (p, m, n, f) in state["files"].items()]

    def download(d, file):
        state["downloads"].append(file["doc_id"])
        return state["files"][file["doc_id"]][0].read_bytes()

    monkeypatch.setattr(C, "INDEX", "drive-chunks-test")
    monkeypatch.setattr(sync.gd, "connect", lambda: None)
    monkeypatch.setattr(sync.gd, "list_files", listing)
    monkeypatch.setattr(sync.gd, "download", download)
    monkeypatch.setattr(sync, "embed_chunks", lambda chunks: np.ones((len(chunks), C.EMBED_DIM)) / C.EMBED_DIM**0.5)
    index.client().indices.delete(index=C.INDEX, ignore=[404])
    state["first"] = sync.sync()
    state["downloads"].clear()
    yield state
    index.client().indices.delete(index=C.INDEX, ignore=[404])


def text_of(doc_id):
    hits = index.client().search(index=C.INDEX, body={"size": 99, "query": {"term": {"doc_id": doc_id}}})["hits"]["hits"]
    return " ".join(h["_source"]["chunk_text"] for h in hits)


def names(items):
    return [i["file_name"] for i in items]


def test_first_sync_adds_everything_and_reports_the_bad_file(drive):
    r = drive["first"]
    assert names(r["added"]) == ["Refund_Policy.pdf", "IT_Security_SOP.txt", "Leave_Policy.docx"]
    assert r["failed"] == [{"file_name": "Board_Minutes_Locked.pdf", "reason": "PDF is password protected"}]


def test_second_sync_downloads_no_unchanged_file(drive):
    r = sync.sync()
    assert r["unchanged"] == 3 and not (r["added"] or r["updated"] or r["removed"])
    assert drive["downloads"] == ["locked"]  # a failed file is tried again


def test_nimbus_edit_rename_and_delete(drive):
    assert "14 days" in text_of("refund")
    drive["files"]["refund"][:2] = [NIMBUS / "sync_changes/Refund_Policy.pdf", "2026-12-29T00:00:00Z"]
    drive["files"]["sop"][2] = "SOP-SEC-014.txt"
    del drive["files"]["leave"]
    r = sync.sync()
    assert names(r["updated"]) == ["Refund_Policy.pdf", "SOP-SEC-014.txt"] and r["removed"] == ["Leave_Policy.docx"]
    assert "10 days" in text_of("refund") and "14 days" not in text_of("refund")
    assert index.stored_documents()["sop"]["file_name"] == "SOP-SEC-014.txt" and text_of("leave") == ""


def test_file_that_becomes_unreadable_loses_its_old_text(drive):
    drive["files"]["refund"][:2] = [NIMBUS / "drive_upload/Edge_Cases/Corrupt_Report.pdf", "2026-12-29T00:00:00Z"]
    assert "Refund_Policy.pdf" in names(sync.sync()["failed"]) and text_of("refund") == ""


def test_drive_errors_never_delete_anything(drive, monkeypatch):
    def broken(*args):
        raise sync.gd.DriveError("temporary")
    drive["files"]["refund"][1] = "2026-12-29T00:00:00Z"
    monkeypatch.setattr(sync.gd, "download", broken)
    assert "Refund_Policy.pdf" in names(sync.sync()["failed"]) and "14 days" in text_of("refund")
    monkeypatch.setattr(sync.gd, "list_files", broken)
    with pytest.raises(sync.gd.DriveError):
        sync.sync()
    assert len(index.stored_documents()) == 3


def test_interrupted_save_is_repeated(drive, monkeypatch):
    drive["files"]["refund"][1] = "2026-12-29T00:00:00Z"
    real = index.helpers.bulk
    monkeypatch.setattr(index.helpers, "bulk", lambda c, actions, **kw: real(c, list(actions)[:2], **kw) and 1 / 0)
    with pytest.raises(ZeroDivisionError):
        sync.sync()
    monkeypatch.setattr(index.helpers, "bulk", real)
    assert names(sync.sync()["updated"]) == ["Refund_Policy.pdf"]


def test_full_sync_processes_everything(drive):
    assert len(sync.sync(full=True)["updated"]) == 3


def test_every_step_of_every_file_is_reported(drive):
    drive["files"]["refund"][1] = "2026-12-29T00:00:00Z"
    seen = []
    sync.sync(progress=lambda files: seen.append({f["file_name"]: f["step"] for f in files}))
    refund = list(dict.fromkeys(s["Refund_Policy.pdf"] for s in seen))
    assert refund == ["download", "read", "embed", "save", "updated"]
    assert seen[-1]["Board_Minutes_Locked.pdf"] == "failed" and seen[-1]["Leave_Policy.docx"] == "unchanged"
