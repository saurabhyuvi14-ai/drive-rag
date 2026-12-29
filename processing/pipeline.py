"""One file in, chunks with metadata out.
See the real result: python -m processing.pipeline"""
import re

import config as C
from processing.chunk import chunk
from processing.parse import parse


# Text addressed to an AI instead of a reader. This catches the common wording, not every possible attack.
INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(the\s+)?(previous|prior|above|earlier)\s+(instructions|rules|prompts)", re.I)


def process(file: dict, data: bytes) -> list[dict]:
    """Raise ValueError if the file has no readable text."""
    elements = [e for e in parse(data, file["type"]) if not INJECTION.search(e["text"])]
    return [
        {
            "chunk_id": f"{file['doc_id']}:{n}",
            "doc_id": file["doc_id"],
            "file_name": file["file_name"],
            "folder": file["folder"],
            "source": file["source"],
            "url": file["url"],
            "modified": file["modified"],
            "chunk_text": c["text"],
            "section": c["section"],
            "pages": c["pages"],
        }
        for n, c in enumerate(chunk(elements))
    ]


if __name__ == "__main__":
    from connectors import google_drive as gd

    try:
        drive = gd.connect()
        for f in gd.list_files(drive, C.DRIVE_FOLDER_ID):
            try:
                chunks = process(f, gd.download(drive, f))
            except ValueError as e:
                print(f"\n=== {f['file_name']}: skipped, {e}")
                continue
            print(f"\n=== {f['file_name']}: {len(chunks)} chunk(s)")
            for c in chunks:
                print(f"[{c['section'] or 'no heading'}] pages {c['pages'] or '-'}, "
                      f"{len(c['chunk_text'].split())} words\n  {c['chunk_text'][:150]}")
    except gd.DriveError as e:
        raise SystemExit(f"Error: {e}")
