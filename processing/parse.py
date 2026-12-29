"""File bytes -> clean, ordered elements: {"kind": "heading" | "text", "level", "text", "page"}.
A table is a "text" element with "table": True, one line per row."""
import io
import re
import zipfile
from collections import Counter

import docx
import pymupdf
from docx.opc.exceptions import PackageNotFoundError
from docx.table import Table

INVISIBLE = re.compile("[\u200b-\u200d\u2060\ufeff\u00ad\x00-\x08\x0b\x0c\x0e-\x1f]")
LIGATURES = str.maketrans({"ﬁ": "fi", "ﬂ": "fl", "ﬀ": "ff", "ﬃ": "ffi", "ﬄ": "ffl"})
BULLET = re.compile(r"^([•●▪◦‣*–-]|\(?\d{1,2}[.)]|\(?[a-z][.)])\s")
PAGE_NUMBER = re.compile(r"^(page\s*)?\d{1,4}(\s*(of|/)\s*\d{1,4})?$", re.I)
TXT_HEADING = re.compile(r"^(#{1,4})\s+(.+)$")
MAX_HEADING_WORDS = 12


def clean(text: str) -> str:
    """Remove invisible characters (such as Google's BOM), ligatures and extra spaces."""
    return " ".join(INVISIBLE.sub("", text.translate(LIGATURES)).split())


def _element(kind, text, page=None, level=0, table=False):
    return {"kind": kind, "text": text, "page": page, "level": level, "table": table}


def _heading_like(text: str) -> bool:
    letters = sum(c.isalpha() for c in text)
    return letters >= 2 and len(text.split()) <= MAX_HEADING_WORDS and text[-1] not in ".,;"


def _table_rows(rows) -> str:
    """One line per row, so a value stays beside its label."""
    lines = [" | ".join(clean(c or "") for c in row) for row in rows]
    return "\n".join(line for line in lines if line.strip(" |"))


# ---------- PDF ----------

def _pdf_blocks(page):
    """Return (bbox, lines, is_table) for a page; a line is (text, font size, bold)."""
    tables = [(pymupdf.Rect(t.bbox), _table_rows(t.extract())) for t in page.find_tables().tables]
    blocks = [(rect, [(line, 0, False) for line in text.split("\n")], True) for rect, text in tables if text]
    for b in page.get_text("dict")["blocks"]:
        rect, lines = pymupdf.Rect(b["bbox"]), []
        center = (rect.tl + rect.br) / 2
        if b["type"] != 0 or any(text and center in area for area, text in tables):
            continue
        for line in b["lines"]:
            spans = [s for s in line["spans"] if s["text"].strip()]
            text = clean("".join(s["text"] for s in line["spans"]))
            if text and not (lines and lines[-1][0] == text):  # some PDFs print bold text twice
                lines.append((text, round(max(s["size"] for s in spans), 1), all(s["flags"] & 16 for s in spans)))
        if lines:
            blocks.append((rect, lines, False))
    return blocks


def _reading_order(blocks, middle):
    """Left column, then right. A block that crosses the middle ends the columns above it."""
    ordered, left, right = [], [], []
    for b in sorted(blocks, key=lambda b: (b[0].y0, b[0].x0)):
        if b[0].x0 < middle - 10 and b[0].x1 > middle + 10:
            ordered += left + right + [b]
            left, right = [], []
        else:
            (left if b[0].x0 < middle - 10 else right).append(b)
    return ordered + left + right


def _repeated_edges(pages) -> set:
    """Headers and footers: the same first or last line on most pages (page numbers ignored)."""
    seen = Counter()
    for blocks in pages:
        lines = [line[0] for _, block, _ in sorted(blocks, key=lambda b: b[0].y0) for line in block]
        seen.update({re.sub(r"\d+", "#", t) for t in lines[:2] + lines[-2:]})
    return {t for t, n in seen.items() if n >= 3 and n > len(pages) / 2}


def parse_pdf(data: bytes) -> list[dict]:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:
        raise ValueError("Not a readable PDF") from e
    with doc:
        if doc.needs_pass:
            raise ValueError("PDF is password protected")
        pages = [_pdf_blocks(p) for p in doc]
        middles = [p.rect.x0 + p.rect.width / 2 for p in doc]

    noise = _repeated_edges(pages)
    sizes = Counter()
    for _, lines, is_table in (b for p in pages for b in p):
        for text, size, _ in lines:
            sizes[size] += 0 if is_table else len(text)
    body = sizes.most_common(1)[0][0] if sizes else 0
    bigger = sorted((s for s in sizes if s >= body * 1.15), reverse=True)  # biggest font = level 1

    out = []
    for number, (blocks, middle) in enumerate(zip(pages, middles), start=1):
        for _, lines, is_table in _reading_order(blocks, middle):
            if is_table:
                out.append(_element("text", "\n".join(t for t, _, _ in lines), number, table=True))
                continue
            paragraph, heading = [], None

            def end_paragraph():
                if paragraph:
                    out.append(_element("text", " ".join(paragraph), number))
                    paragraph.clear()

            for text, size, bold in lines:
                if PAGE_NUMBER.match(text) or re.sub(r"\d+", "#", text) in noise:
                    continue
                if (size in bigger or bold) and _heading_like(text):
                    end_paragraph()
                    level = bigger.index(size) + 1 if size in bigger else len(bigger) + 1
                    if heading and heading["level"] == level:  # a long heading wraps onto a second line
                        heading["text"] += " " + text
                    else:
                        heading = _element("heading", text, number, level)
                        out.append(heading)
                    continue
                heading = None
                if BULLET.match(text):
                    end_paragraph()
                paragraph.append(text)
            end_paragraph()
    return out


# ---------- DOCX (and Google Docs, exported as DOCX) ----------

def parse_docx(data: bytes) -> list[dict]:
    try:
        doc = docx.Document(io.BytesIO(data))
    except (PackageNotFoundError, zipfile.BadZipFile, KeyError, ValueError) as e:
        raise ValueError("Not a readable DOCX") from e
    out = []
    for item in doc.iter_inner_content():
        if isinstance(item, Table):
            text = _table_rows([[c.text for c in row.cells] for row in item.rows])
            if text:
                out.append(_element("text", text, table=True))
            continue
        text, style = clean(item.text), (item.style.name if item.style else "").lower()
        if not text:
            continue
        if style == "title":
            out.append(_element("heading", text, level=1))
        elif match := re.match(r"heading (\d)", style):
            out.append(_element("heading", text, level=int(match[1]) + 1))
        else:
            out.append(_element("text", text))
    return out


# ---------- TXT ----------

def parse_txt(data: bytes) -> list[dict]:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raw = data.decode("utf-16", errors="replace")
    else:
        try:
            raw = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raw = data.decode("cp1252", errors="replace")  # older Windows files

    out, paragraph = [], []

    def end_paragraph():
        if paragraph:
            out.append(_element("text", " ".join(paragraph)))
            paragraph.clear()

    for line in map(clean, raw.splitlines()):
        match = TXT_HEADING.match(line)
        if match or (line.isupper() and _heading_like(line)):
            end_paragraph()
            out.append(_element("heading", match[2] if match else line, level=len(match[1]) if match else 1))
            continue
        if not line or BULLET.match(line):
            end_paragraph()
        if line:
            paragraph.append(line)
    end_paragraph()
    return out


PARSERS = {"pdf": parse_pdf, "docx": parse_docx, "gdoc": parse_docx, "txt": parse_txt}


def parse(data: bytes, file_type: str) -> list[dict]:
    elements = PARSERS[file_type](data)
    if not elements:
        raise ValueError("No readable text (empty or scanned file). OCR is not supported.")
    return elements
