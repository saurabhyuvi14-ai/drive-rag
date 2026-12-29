"""All settings in one place. Values come from .env or environment variables."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

DRIVE_FOLDER_ID = os.getenv("DRIVE_FOLDER_ID", "")
# Folders that are never read. The app has no logins, so everyone could see what is indexed,
# and archived versions would contradict the current ones.
SKIP_FOLDERS = {n.strip().lower() for n in os.getenv("SKIP_FOLDERS", "Archive,Restricted").split(",") if n.strip()}
GOOGLE_KEY_FILE = BASE_DIR / os.getenv("GOOGLE_KEY_FILE", "credentials/service-account.json")

CHUNK_WORDS = int(os.getenv("CHUNK_WORDS", "140"))
OVERLAP_WORDS = int(os.getenv("OVERLAP_WORDS", "30"))

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
EMBED_DIM = int(os.getenv("EMBED_DIM", "768"))  # must match the model

OPENSEARCH_URL = os.getenv("OPENSEARCH_URL", "http://localhost:9200")
INDEX = os.getenv("INDEX", "drive-chunks")
TOP_K = int(os.getenv("TOP_K", "4"))
CHAT_MODEL = os.getenv("CHAT_MODEL", "llama3.2:3b")
MIN_SIM = float(os.getenv("MIN_SIM", "0.55"))  # chunks below this are ignored; the evidence check in rag.py is stricter
