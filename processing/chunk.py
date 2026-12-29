"""Elements -> overlapping chunks that never mix two sections. No text is ever dropped."""
import re

import config as C

SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9(\"“])")


def _count(units) -> int:
    return sum(len(text.split()) for text, _, _ in units)


def _units(element, max_words):
    """Yield (text, page, separator) pieces: table rows and sentences stay whole."""
    for line in element["text"].split("\n"):
        separator = "\n"
        for sentence in SENTENCE.split(line):
            words = sentence.split()
            for i in range(0, len(words), max_words):  # hard-split only very long sentences
                yield " ".join(words[i : i + max_words]), element["page"], separator
                separator = " "


def chunk(elements: list[dict], target=C.CHUNK_WORDS, overlap=C.OVERLAP_WORDS) -> list[dict]:
    """Return [{"text", "section", "pages"}] in reading order."""
    chunks, path = [], []  # path = open headings as (level, text), such as Leave Policy > Sick leave
    buf, fresh = [], False  # fresh = buf holds more than overlap from the previous chunk
    bare = None  # a heading that has no text under it yet

    def add(text, pages):
        chunks.append({
            "text": text,
            "section": " > ".join(t for _, t in path),
            "pages": sorted({p for p in pages if p}),
        })

    def flush():
        if fresh:
            add("".join(sep + text for text, _, sep in buf).strip(), [p for _, p, _ in buf])

    for e in elements + [{"kind": "heading", "level": 0, "text": "", "page": None}]:  # the last one ends the document
        if e["kind"] == "heading":
            flush()
            if bare and e["level"] <= bare["level"]:  # nothing below it, so keep the heading's own words
                add(bare["text"], [bare["page"]])
            path = [h for h in path if h[0] < e["level"]] + [(e["level"], e["text"])]
            buf, fresh, bare = [], False, e
            continue
        bare = None
        header = (e["text"].split("\n")[0], e["page"], "\n")
        for unit in _units(e, target // 2):
            buf.append(unit)
            fresh = True
            if _count(buf) >= target:
                flush()
                if e.get("table"):  # the next chunk starts with the column titles, or its numbers mean nothing
                    buf, fresh = [header], False
                    continue
                tail = []
                while _count(tail) < overlap:
                    tail.insert(0, buf.pop())
                buf, fresh = tail, False
    return chunks
