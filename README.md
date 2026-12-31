# DriveProof: answers from your Google Drive, with proof

![The DriveProof home page with the connected documents and the question box](docs/home.png)

**[Watch the 1-minute demo video](https://drive.google.com/file/d/1emhUxsUnJjxCXKngOinXcndWEqBAIQzT/view?usp=sharing)**

Ask questions about the documents in a Google Drive folder. Answers come only from those documents and show the exact sentence they are based on. If the documents don't contain the answer, the app says so.

Everything except Google Drive runs on your computer, with free models. No paid API is used.

- **Reads** PDF, Google Docs, DOCX and TXT, including subfolders. Images and other file types are ignored.
- **Connect a folder on the page**: share it, paste its link, and watch every file being read.
- **Smart sync**: only new, changed, renamed and deleted files are processed, in the background.
- **Hybrid search**: finds text by meaning and by exact words, such as `SOP-SEC-014`.
- **Checked answers**: the model must quote its evidence, and the code checks that the quote is really in a document.
- **Visible steps**: every new answer shows how it was found, with the quoted sentence highlighted.
- **Ask one document only**: tap a document and answers come from that one. Repeated questions are answered at once.

See [real questions and answers](docs/sample_outputs.md), including known mistakes. To learn how everything works, read the [study guide](document.md).

## How to use it

1. **Connect.** Share a Drive folder with the address shown on the page, then paste the folder's link.
2. **Watch.** Each file is fetched, read, understood and saved. Files that cannot be read are listed with the reason.
3. **Ask.** The app searches, keeps what fits, writes an answer with a quote, and checks that the quote is real.
4. **Check the proof.** The quoted sentence is highlighted, with a link to the file in Drive.
5. **Focus.** Tap one or more documents to get answers only from those.
6. **Update.** After a file changes in Drive, choose **Check for changes**.

## Architecture

```mermaid
flowchart TB
    subgraph Sync["POST /sync-drive (background)"]
        direction LR
        Drive[Google Drive] -->|new or changed files| Parse[Extract and<br/>clean text]
        Parse --> Chunk[Chunks with<br/>metadata]
        Chunk --> Embed[Embeddings<br/>nomic-embed-text]
    end
    Embed --> OS[(OpenSearch<br/>text, vectors, metadata)]
    subgraph Ask["POST /ask"]
        direction LR
        Q[Question] --> Cache{In cache?}
        Cache -->|no| Search[Hybrid search<br/>and filters]
        Search --> LLM[llama3.2:3b<br/>quote and answer]
        LLM --> Check{Quote in<br/>a document?}
        Check -->|yes| A[Answer and sources]
        Check -->|no| R[Refusal]
        Cache -->|yes| A
    end
    OS --> Search
```

| Path | Purpose |
|---|---|
| `connectors/` | Lists and downloads files from Google Drive, and remembers the connected folder |
| `processing/` | Extracts text, cleans it, splits it into chunks, adds metadata |
| `embedding/` | Turns text into vectors, 16 chunks at a time |
| `search/` | Stores and searches chunks in OpenSearch |
| `api/` | HTTP endpoints and the background sync job |
| `static/` | The web page |
| `sync.py`, `rag.py`, `cache.py` | Smart sync, question answering, answer cache |

## Setup

You need [Docker](https://docs.docker.com/get-docker/), [Ollama](https://ollama.com/download) and a Google account.

### 1. Give the app read access to a Drive folder

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and enable the **Google Drive API**.
2. Go to **IAM & Admin > Service Accounts** and create a service account. It needs no roles.
3. Open it, choose **Keys > Add key > Create new key > JSON**, and save the file as `credentials/service-account.json`. Treat this file like a password. Git ignores it.
4. In Google Drive, share your folder with the service account's email address as **Viewer**. The web page shows the address too.

### 2. Configure

```bash
cp .env.example .env
```

You can connect the folder later on the web page. To set a default folder instead, put the last part of its link in `DRIVE_FOLDER_ID`. A folder connected on the page replaces it.

### 3. Download the models

```bash
ollama pull nomic-embed-text
ollama pull llama3.2:3b
```

### 4. Start

```bash
docker compose up -d --build
```

Open <http://localhost:8010>, paste the folder's link and choose **Connect**. If you set a default folder, choose **Check for changes** instead. API documentation is at <http://localhost:8010/docs>.

On Linux, Ollama must accept connections from Docker: start it with `OLLAMA_HOST=0.0.0.0`, and block port 11434 from outside with a firewall. The key file must also be readable by the container's user.

<details>
<summary>Run without Docker for the app (for development, Python 3.11)</summary>

```bash
docker compose up -d opensearch
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn api.main:app --reload --port 8010
```
</details>

## API

| Endpoint | Purpose |
|---|---|
| `GET /drive` | The connected folder, and the address to share folders with |
| `POST /drive` | Connects a folder by its link and starts a sync. Documents of the previous folder are removed from the search. |
| `POST /sync-drive` | Starts a sync and returns at once (202). A second one while it runs gets 409. `?full=true` processes every file again. |
| `GET /sync-status` | The current step of every file, or the report of the last sync |
| `GET /documents` | Documents that can be searched |
| `POST /ask` | Answers a question |
| `POST /ask/stream` | The same, but sends each step as it happens, one JSON object per line |

```bash
curl localhost:8010/ask -H 'Content-Type: application/json' \
  -d '{"query": "What is our refund policy?", "folders": ["Policies"]}'
```

`doc_ids`, `file_names` and `folders` are optional filters. The reply has `answer` and `sources`, plus `quote` (the evidence), `matches` (the text used, with a link to the file) and `cached`.

## Design decisions

| Decision | Reason |
|---|---|
| Service account, not OAuth | The app reads one shared folder and needs no user sign-in. It can only read, and only what is shared with it. |
| Chunks of about 140 words, 30 overlapping | Small enough for one topic, and the overlap keeps sentences near a border in context. Chunks follow headings, and each part of a split table repeats its column titles. |
| File name and section are embedded with the text | It doubled the score gap between relevant and unrelated questions in my test (0.050 to 0.105). |
| Hybrid search joined by rank (RRF) | Vectors are weak on exact codes and names; keyword search is weak on meaning. |
| Quote first, then answer | An invented answer usually has no matching quote, so it is refused. |
| Steps of an answer are streamed | The model needs a few seconds. Showing the real steps makes the wait clear and the answer easier to trust. |
| Cache key includes a document version | Every change to the documents gives a new version, so old answers are never reused. |
| `Archive` and `Restricted` folders are skipped | There are no logins, so everyone sees everything that is indexed. Old versions would also contradict current ones. Change this with `SKIP_FOLDERS`. |

**Failures during a sync.** If Google Drive fails, nothing is deleted. If an edited file can no longer be read, its old text is removed and the file is reported. If a sync is interrupted, the next one repeats the unfinished file.

## Tests

The search and sync tests need OpenSearch, and are skipped without it.

```bash
.venv/bin/pytest
.venv/bin/python -m scripts.evaluate acme
.venv/bin/python -m scripts.evaluate nimbus
```

`scripts/evaluate.py` asks questions with the real models and checks the source and key facts in each answer.

| Question set | Correct |
|---|---|
| `acme`: 4 simple policy documents | 54 of 57 |
| `nimbus`: long tables, conflicting versions, locked and broken files, prompt injection | 17 of 17 |

The system was improved using most of these questions, so expect a lower score on new ones.

## Limitations

- `llama3.2:3b` is small. It can pick the wrong sentence, give thin answers to broad questions, or refuse a question it should answer. A larger model can be set with `CHAT_MODEL`.
- The quote check proves that the evidence exists, not that the answer explains it correctly.
- Scanned PDFs are reported as unreadable, because there is no OCR.
- Text with common prompt-injection wording is removed. This does not stop every such attack.
- There are no user accounts, so the app only listens on `localhost`. Add a login before putting it online.
- Each question is answered on its own; earlier questions are not remembered.
- Changes in Drive are not noticed automatically; a sync must be started.
- One folder is connected at a time.
- Files are processed one at a time, and the cache is lost on restart.
