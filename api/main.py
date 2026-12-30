"""HTTP API.  Run: uvicorn api.main:app --reload"""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from opensearchpy.exceptions import ConnectionError as SearchDown
from pydantic import BaseModel, StringConstraints

import config as C
import rag
from api import jobs
from embedding.embedder import ModelError
from search import index

app = FastAPI(title="DriveProof", description="Ask questions about the documents in a Google Drive folder.")


app.mount("/static", StaticFiles(directory=C.BASE_DIR / "static"), name="static")


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(C.BASE_DIR / "static" / "index.html")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"detail": message}, status_code=status)


@app.exception_handler(ModelError)
def model_error(request, exc):
    return _error(503, "The AI model is not available. Start Ollama and try again.")


@app.exception_handler(SearchDown)
def search_error(request, exc):
    return _error(503, "OpenSearch is not available. Run: docker compose up -d")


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


class SyncStatus(BaseModel):
    status: Literal["idle", "running", "done", "failed"]
    done: int
    total: int
    current: str
    started_at: datetime | None
    finished_at: datetime | None
    report: SyncReport | None
    error: str | None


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
    sources: list[str]
    matches: list[Match]
    cached: bool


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


@app.post("/ask", response_model=Answer)
def ask(body: Question):
    """Answer a question using only the synced documents, or only those that match the filters."""
    return rag.ask(body.query, {"doc_id": body.doc_ids, "file_name": body.file_names, "folder": body.folders})
