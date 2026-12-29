"""Load a sample folder into its own index and ask its test questions with the real models.
Run: python -m scripts.evaluate acme      or: python -m scripts.evaluate nimbus"""
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import config as C
import rag
from embedding.embedder import embed_chunks, embed_query
from processing.pipeline import process
from search import index

FOLDERS = {"acme": C.BASE_DIR / "samples" / "acme", "nimbus": C.BASE_DIR / "samples" / "nimbus" / "drive_upload"}


def load(root) -> None:
    """Index local files the way a sync would index them from Drive."""
    index.client().indices.delete(index=C.INDEX, ignore=[404])
    for path in sorted(p for p in root.rglob("*") if p.suffix in (".pdf", ".docx", ".txt")):
        folder = path.relative_to(root).parent
        if any(part.lower() in C.SKIP_FOLDERS for part in folder.parts):
            continue
        name = str(path.relative_to(root))
        file = {"doc_id": name, "file_name": path.name, "folder": str(folder), "type": path.suffix[1:],
                "source": "local", "url": "", "modified": "2026-12-29T00:00:00Z"}
        try:
            chunks = process(file, path.read_bytes())
            index.save_document(name, chunks, embed_chunks(chunks))
        except ValueError as e:
            print(f"not indexed: {name}: {e}")


def check(item):
    top = max(h["score"] for h in index.search(item["q"], embed_query(item["q"])))
    r = rag.ask(item["q"])
    if "source" not in item:
        return r["answer"] == rag.REFUSAL, top, r
    text = r["answer"].lower()
    ok = item["source"] in r["sources"] and any(w in text for w in item["words"])
    ok = ok and not re.match(rf"{item.get('wrong_start', '-')}\\b", text)  # such as "Yes" when the rule says no
    return ok, top, r


if __name__ == "__main__":
    name = sys.argv[1] if len(sys.argv) > 1 else "acme"
    C.INDEX = f"drive-chunks-eval-{name}"
    load(FOLDERS[name])
    questions = json.loads((C.BASE_DIR / "tests" / f"questions_{name}.json").read_text(encoding="utf-8"))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(check, questions))
    for item, (ok, top, r) in zip(questions, results):
        print(f"{'OK   ' if ok else 'CHECK'} {top:.3f} {item['q'][:55]:55} {r['sources']}\n            {r['answer'][:170]}")
    print(f"{name}: {sum(ok for ok, _, _ in results)}/{len(results)}")
    index.client().indices.delete(index=C.INDEX)  # temporary test data
