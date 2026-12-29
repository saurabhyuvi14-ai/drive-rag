"""Offline connector tests: Google's own client, with prepared HTTP replies."""
import json

import pytest
from googleapiclient.discovery import build
from googleapiclient.http import HttpMockSequence

import config as C
from connectors import google_drive as gd

OK = {"status": "200"}


def drive(*replies):
    http = HttpMockSequence([(s, b if isinstance(b, bytes) else json.dumps(b)) for s, b in replies])
    return build("drive", "v3", http=http, static_discovery=True)


def item(id, name, mime):
    return {"id": id, "name": name, "mimeType": mime, "modifiedTime": "2026-12-29T10:00:00Z"}


def test_lists_pages_and_subfolders_and_skips_other_types():
    d = drive(
        (OK, {"id": "root"}),
        (OK, {"files": [item("1", "refund.pdf", "application/pdf"), item("sub", "HR", gd.FOLDER)],
              "nextPageToken": "p2"}),
        (OK, {"files": [item("2", "photo.png", "image/png"), item("3", "Leave", gd.GOOGLE_DOC)]}),
        (OK, {"files": [item("4", "a.txt", "text/plain")]}),
    )
    files = gd.list_files(d, "root")
    assert [(f["file_name"], f["type"]) for f in files] == [("a.txt", "txt"), ("Leave", "gdoc"), ("refund.pdf", "pdf")]
    assert all(f["source"] == "gdrive" for f in files)


@pytest.mark.parametrize("kind", ["pdf", "gdoc"])
def test_download_returns_bytes(kind):
    assert gd.download(drive((OK, b"hello")), {"doc_id": "1", "type": kind}) == b"hello"


def test_unshared_folder_has_a_clear_error():
    with pytest.raises(gd.DriveError, match="shared with the service account"):
        gd.list_files(drive(({"status": "404"}, {"error": {"message": "File not found"}})), "root")


def test_missing_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(C, "GOOGLE_KEY_FILE", tmp_path / "none.json")
    with pytest.raises(gd.DriveError, match="Key file not found"):
        gd.connect()
    with pytest.raises(gd.DriveError, match="DRIVE_FOLDER_ID"):
        gd.list_files(None, "")


def test_drive_is_asked_only_for_text_documents():
    assert "application/pdf" in gd.WANTED and "text/plain" in gd.WANTED
    assert "image/" not in gd.WANTED and "video/" not in gd.WANTED


def test_archive_and_restricted_folders_are_skipped():
    d = drive(
        (OK, {"id": "root"}),
        (OK, {"files": [item("a", "Archive", gd.FOLDER), item("r", "restricted", gd.FOLDER), item("h", "HR", gd.FOLDER)]}),
        (OK, {"files": [item("1", "Leave.pdf", "application/pdf")]}),
    )
    assert [(f["folder"], f["file_name"]) for f in gd.list_files(d, "root")] == [("HR", "Leave.pdf")]
