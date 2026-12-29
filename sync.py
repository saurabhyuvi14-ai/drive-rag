"""Google Drive -> chunks -> vectors -> OpenSearch. Only new, changed and deleted files cost any work.
Run: python -m sync          or, to rebuild everything: python -m sync --full"""
import sys

import config as C
from connectors import google_drive as gd
from embedding.embedder import embed_chunks
from processing.pipeline import process
from search import index

TRACKED = ("modified", "file_name", "folder")  # if any of these differ, the file is processed again


def sync(full: bool = False, progress=lambda done, total, name: None) -> dict:
    """full=True processes every file again, which is needed after changing the chunking or the embedding model."""
    drive = gd.connect()
    files = gd.list_files(drive, C.DRIVE_FOLDER_ID)  # if this fails, nothing has been deleted yet
    stored = index.stored_documents()
    report = {"added": [], "updated": [], "removed": [], "failed": [], "unchanged": 0}

    for number, file in enumerate(files):
        progress(number, len(files), file["file_name"])
        old = stored.pop(file["doc_id"], None)  # what stays in "stored" is no longer in Drive
        if old and not full and all(old[key] == file[key] for key in TRACKED):
            report["unchanged"] += 1
            continue
        try:
            chunks = process(file, gd.download(drive, file))
        except gd.DriveError as e:  # perhaps temporary, so the old version is kept
            report["failed"].append({"file_name": file["file_name"], "reason": str(e)})
            continue
        except ValueError as e:  # unreadable now, so an old version would be out of date
            report["failed"].append({"file_name": file["file_name"], "reason": str(e)})
            if old:
                index.delete_document(file["doc_id"])
            continue
        index.save_document(file["doc_id"], chunks, embed_chunks(chunks))
        report["updated" if old else "added"].append({"file_name": file["file_name"], "chunks": len(chunks)})

    for doc_id, old in stored.items():  # deleted, moved away, or now in a skipped folder
        index.delete_document(doc_id)
        report["removed"].append(old["file_name"])
    progress(len(files), len(files), "")
    return report


if __name__ == "__main__":
    try:
        for key, value in sync(full="--full" in sys.argv).items():
            print(f"{key}: {value}")
    except gd.DriveError as e:
        raise SystemExit(f"Error: {e}")
