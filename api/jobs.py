"""Runs one sync at a time in a background thread and remembers how far it is."""
import logging
from datetime import datetime, timezone
from threading import Lock, Thread

from opensearchpy.exceptions import ConnectionError as SearchDown

import sync
from connectors.google_drive import DriveError
from embedding.embedder import ModelError

FINISHED = ("added", "updated", "unchanged", "failed")
_lock = Lock()
_state = {"status": "idle", "done": 0, "total": 0, "current": "", "files": [],
          "started_at": None, "finished_at": None, "report": None, "error": None}


def _update(**changes) -> None:
    with _lock:
        _state.update(changes)


def _now():
    return datetime.now(timezone.utc)


def _progress(files: list[dict]) -> None:
    finished = [f for f in files if f["step"] in FINISHED]
    active = [f["file_name"] for f in files if f["step"] not in FINISHED and f["step"] != "waiting"]
    _update(files=files, done=len(finished), total=len(files), current=active[0] if active else "")


def _run(full: bool) -> None:
    error = report = None
    try:
        report = sync.sync(full, progress=_progress)
    except DriveError as e:
        error = str(e)
    except ModelError:
        error = "The AI model is not available. Start Ollama and sync again."
    except SearchDown:
        error = "OpenSearch is not available. Run: docker compose up -d"
    except Exception:  # without this, the status would say "running" forever
        logging.exception("Sync failed")
        error = "The sync failed unexpectedly. See the server log."
    _update(status="failed" if error else "done", report=report, error=error, current="", finished_at=_now())


def status() -> dict:
    with _lock:
        return dict(_state)


def start(full: bool = False) -> bool:
    """Return False if a sync is already running."""
    with _lock:
        if _state["status"] == "running":
            return False
        _state.update(status="running", done=0, total=0, current="", files=[], started_at=_now(), finished_at=None, report=None, error=None)
    Thread(target=_run, args=(full,), daemon=True).start()
    return True
