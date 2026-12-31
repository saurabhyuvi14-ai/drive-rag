"""HTTP API.  Run: uvicorn api.main:app --reload"""
import json
from datetime import datetime
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from opensearchpy.exceptions import ConnectionError as SearchDown
from pydantic import BaseModel, StringConstraints

import config as C
import rag
from api import jobs
from connectors import folder
from connectors.google_drive import DriveError
from embedding.embedder import ModelError
from search import index

app = FastAPI(title="DriveProof", description="Ask questions about the documents in a Google Drive folder.")


app.mount("/static", StaticFiles(directory=C.BASE_DIR / "static"), name="static")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(C.BASE_DIR / "static" / "index.html")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


MODEL_DOWN = "The AI model is not available. Start Ollama and try again."
SEARCH_DOWN = "OpenSearch is not available. Run: docker compose up -d"


@app.exception_handler(ModelError)
def model_error(request, exc):
    return _error(503, MODEL_DOWN)


@app.exception_handler(SearchDown)
def search_error(request, exc):
    return _error(503, SEARCH_DOWN)


class Indexed(BaseModel):
    file_name: str
    chunks: int


class Failed(BaseModel):
    file_name: str
    reason: str


class SyncReport(BaseModel):
    added: list[Indexed]
    updated: list[Indexed]
    removed: list[str]
    failed: list[Failed]
    unchanged: int


class FileStep(BaseModel):
    file_name: str
    step: Literal["waiting", "download", "read", "embed", "save", "added", "updated", "unchanged", "failed"]
    detail: str


class SyncStatus(BaseModel):
    status: Literal["idle", "running", "done", "failed"]
    done: int
    total: int
    current: str
    files: list[FileStep]
    started_at: datetime | None
    finished_at: datetime | None
    report: SyncReport | None
    error: str | None


class Folder(BaseModel):
    id: str
    name: str
    url: str


class DriveStatus(BaseModel):
    service_email: str
    folder: Folder | None
    error: str | None = None


class FolderLink(BaseModel):
    link: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Document(BaseModel):
    doc_id: str
    file_name: str
    folder: str
    modified: datetime
    url: str


class Question(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=500)]
    doc_ids: list[str] = []
    file_names: list[str] = []
    folders: list[str] = []


class Match(BaseModel):
    file_name: str
    section: str
    pages: list[int]
    url: str
    score: float
    chunk_text: str


class Answer(BaseModel):
    answer: str
    quote: str
    sources: list[str]
    matches: list[Match]
    cached: bool


@app.get("/drive", response_model=DriveStatus)
def drive():
    """The connected folder, and the address that folders must be shared with."""
    try:
        return {"service_email": folder.service_email(), "folder": folder.current()}
    except DriveError as e:
        return {"service_email": folder.service_email(), "folder": None, "error": str(e)}


@app.post("/drive", response_model=DriveStatus)
def connect_drive(body: FolderLink):
    """Connect another folder and start syncing it. Documents of the previous folder are removed from the search."""
    if jobs.status()["status"] == "running":
        raise HTTPException(409, "A sync is still running. Wait until it is finished.")
    try:
        connected = folder.connect(body.link)
    except DriveError as e:
        raise HTTPException(400, str(e))
    jobs.start()
    return {"service_email": folder.service_email(), "folder": connected}


@app.post("/sync-drive", response_model=SyncStatus, status_code=202)
def sync_drive(full: bool = False):
    """Start bringing the search index up to date with the Drive folder, and return at once.
    Follow it with GET /sync-status. Unchanged files are skipped, unless full=true."""
    if not jobs.start(full):
        raise HTTPException(409, "A sync is already running")
    return jobs.status()


@app.get("/sync-status", response_model=SyncStatus)
def sync_status():
    """Progress of the running sync, or the result of the last one."""
    return jobs.status()


@app.get("/documents", response_model=list[Document])
def documents():
    """The documents that can be searched. Their values can be used as filters in /ask."""
    return sorted(index.stored_documents().values(), key=lambda d: (d["folder"].lower(), d["file_name"].lower()))


def _filters(body: Question) -> dict:
    return {"doc_id": body.doc_ids, "file_name": body.file_names, "folder": body.folders}


@app.post("/ask", response_model=Answer)
def ask(body: Question):
    """Answer a question using only the synced documents, or only those that match the filters."""
    return rag.ask(body.query, _filters(body))


@app.post("/ask/stream")
def ask_stream(body: Question):
    """Like /ask, but sends every step as it happens: one JSON object per line, ending with result or error."""
    def lines():
        try:
            for event in rag.ask_steps(body.query, _filters(body)):
                yield json.dumps(event) + "\n"
        except ModelError:
            yield json.dumps({"error": MODEL_DOWN}) + "\n"
        except SearchDown:
            yield json.dumps({"error": SEARCH_DOWN}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson")
