"""Google Drive -> chunks -> vectors -> OpenSearch. Only new, changed and deleted files cost any work.
Run: python -m sync          or, to rebuild everything: python -m sync --full"""
import sys

from connectors import folder, google_drive as gd
from embedding.embedder import embed_chunks
from processing.pipeline import process
from search import index

TRACKED = ("modified", "file_name", "folder")  # if any of these differ, the file is processed again


def sync(full: bool = False, progress=lambda files: None) -> dict:
    """full=True processes every file again, which is needed after changing the chunking or the embedding model.
    progress is called at every step with [{"file_name", "step", "detail"}], one entry per file."""
    drive = gd.connect()
    files = gd.list_files(drive, folder.current_id())  # if this fails, nothing has been deleted yet
    stored = index.stored_documents()
    report = {"added": [], "updated": [], "removed": [], "failed": [], "unchanged": 0}
    board = [{"file_name": f["file_name"], "step": "waiting", "detail": ""} for f in files]

    def mark(step, detail=""):
        board[number].update(step=step, detail=detail)
        progress([dict(row) for row in board])

    def fail(error):
        report["failed"].append({"file_name": file["file_name"], "reason": str(error)})
        mark("failed", str(error))

    for number, file in enumerate(files):
        old = stored.pop(file["doc_id"], None)  # what stays in "stored" is no longer in Drive
        if old and not full and all(old[key] == file[key] for key in TRACKED):
            report["unchanged"] += 1
            mark("unchanged")
            continue
        try:
            mark("download")
            data = gd.download(drive, file)
            mark("read")
            chunks = process(file, data)
        except gd.DriveError as e:  # perhaps temporary, so the old version is kept
            fail(e)
            continue
        except ValueError as e:  # unreadable now, so an old version would be out of date
            fail(e)
            if old:
                index.delete_document(file["doc_id"])
            continue
        mark("embed")
        vectors = embed_chunks(chunks)
        mark("save")
        index.save_document(file["doc_id"], chunks, vectors)
        result = "updated" if old else "added"
        report[result].append({"file_name": file["file_name"], "chunks": len(chunks)})
        mark(result, f"{len(chunks)} piece{'s' if len(chunks) != 1 else ''}")

    for doc_id, old in stored.items():  # deleted, moved away, or now in a skipped folder
        index.delete_document(doc_id)
        report["removed"].append(old["file_name"])
    return report


if __name__ == "__main__":
    try:
        for key, value in sync(full="--full" in sys.argv).items():
            print(f"{key}: {value}")
    except gd.DriveError as e:
        raise SystemExit(f"Error: {e}")
