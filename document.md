# Study Guide: How DriveProof Works

Read this to understand the whole project from zero, or to revise before an interview. Setup steps are in the [README](README.md).

| Part | Read it for |
|---|---|
| [1. The big picture](#1-the-big-picture) | What was built and why |
| [2. Ideas to know first](#2-ideas-to-know-first) | The terms used everywhere below |
| [3. Sync: from Drive to search](#3-sync-from-drive-to-search) | How documents are prepared |
| [4. Ask: from question to answer](#4-ask-from-question-to-answer) | One real question, followed step by step |
| [5. The API and the web page](#5-the-api-and-the-web-page) | How the parts talk to each other |
| [6. Testing](#6-testing) | How the quality was measured |
| [7. Problems and fixes](#7-problems-and-fixes) | Real stories for interviews |
| [8. Interview questions](#8-interview-questions) | Practice answers |
| [9. Quick revision](#9-quick-revision) | Last-minute summary and demo script |

## 1. The big picture

**The problem.** Company rules are spread over many documents. A language model (LLM) can answer questions well, but it has not read *your* documents, so it may invent an answer that sounds true.

**The solution.** First find the parts of the documents that match the question. Then ask the LLM to answer from those parts only. This is **Retrieval-Augmented Generation**, or **RAG**.

Think of an open-book exam: find the right page first, then write the answer from it.

**What makes DriveProof different: proof.** The LLM must quote the sentence it used, and the code checks that the quote is really in a document. If there is no proof, there is no answer.

| Tool | Job |
|---|---|
| Python and FastAPI | The backend server |
| Google Drive API | Lists and downloads the documents |
| PyMuPDF and python-docx | Read text from PDF and Word files |
| Ollama | Runs AI models on your own computer, free |
| `nomic-embed-text` | Turns text into numbers |
| `llama3.2:3b` | Writes the answers |
| OpenSearch | Stores and searches the text and numbers |
| Docker | Starts the app and OpenSearch with one command |

## 2. Ideas to know first

**Chunk.** A small piece of a document, up to about 140 words here.

**Embedding, or vector.** A list of 768 numbers that represents the *meaning* of a text. Texts with similar meanings get similar numbers.

**Cosine similarity.** A score for how close two vectors are. Higher means more related.

**Vector search.** Finds chunks with a similar meaning, even if the words differ.

**Keyword search (BM25).** Finds chunks that contain the same words. Rare words count more.

**Hybrid search.** Uses both and combines the results.

**Metadata.** Facts about a chunk: file name, folder, section, page, date and link.

**Hallucination.** When an LLM states something false with confidence.

**Prompt injection.** Text that tries to make an LLM break its rules, such as "ignore all previous instructions".

**Service account.** A Google account for a program instead of a person. It can open only what is shared with it.

## 3. Sync: from Drive to search

```text
Drive  ->  compare  ->  clean text  ->  chunks  ->  embeddings  ->  OpenSearch
```

### Step 1. List the files (`connectors/google_drive.py`)

A folder is connected on the web page: share it with the service account's address, then paste its link. The app checks that it can open the folder and remembers it (`connectors/folder.py`).

The app then signs in with the service account's key and lists the folder and its subfolders. It asks Google only for PDF, Google Docs, DOCX and TXT, so images are never downloaded. Access is read-only: the app cannot change anything in Drive.

Folders named `Archive` and `Restricted` are skipped. Text that was never stored can never leak into an answer.

### Step 2. Find what changed (`sync.py`)

The list from Drive is compared with the list in OpenSearch, using each file's ID:

| In Drive | Stored | Action |
|---|---|---|
| Yes | No | Add |
| Yes, but the date, name or folder differs | Yes | Update |
| Yes, and nothing differs | Yes | Skip, without downloading |
| No | Yes | Remove |

This is **incremental sync**. In my test, a full sync of 4 files took 9 seconds, and a sync without changes took under 2.

### Step 3. Extract clean text (`processing/parse.py`)

| Problem | Fix |
|---|---|
| A PDF page has two columns | Read the left column, then the right |
| Headers, footers and page numbers repeat | Remove lines that repeat on most pages |
| Tables lose their structure | Keep each row on one line: `Sick leave \| 10 \| Line manager` |
| Google Docs have no file of their own | Export them as DOCX, which keeps headings and tables |
| Old text files use other encodings | Try UTF-8 first, then the older Windows encoding |
| Locked, broken, empty or scanned files | Report the file and the reason, and continue with the others |

Paragraphs containing common prompt-injection wording are removed here.

### Step 4. Split into chunks (`processing/chunk.py`)

1. Add sentences until a chunk reaches about 140 words.
2. Start the next chunk with the last 30 or so words. This **overlap** protects an idea that falls on the border.
3. At a new heading, always start a new chunk, so two topics never mix.
4. If a table is split, repeat its column titles in every part.

Every chunk remembers its section, such as `Leave Policy > Sick leave`, and its page.

### Step 5. Create embeddings (`embedding/embedder.py`)

Chunks are sent to the model 16 at a time. The file name and section are added to the text first, because a short chunk often lacks its own topic word. Every vector is scaled to length 1, so cosine similarity becomes a simple multiplication.

### Step 6. Store (`search/index.py`)

Text, vector and metadata are saved together in OpenSearch. The first chunk of a file is written **last**, as a "finished" mark. If saving stops halfway, the old date is still there and the next sync repeats that file.

## 4. Ask: from question to answer

Follow one real question: **"Are cash gifts allowed?"**

### Step 1. Look in the cache (`cache.py`)

If the same question was asked before, with the same filters, the saved answer is returned at once. The cache key includes a **version** of the documents. Every change gives a new version, so old answers are never reused.

### Step 2. Search in two ways (`search/index.py`)

The question is searched by meaning and by words. Each search gives a ranked list, and the lists are joined with **Reciprocal Rank Fusion (RRF)**:

```text
points = 1 / (60 + rank by meaning) + 1 / (60 + rank by words)
```

Ranks are used because the two kinds of score cannot be compared. The 4 best chunks were:

| Rank | Section | Similarity |
|---:|---|---:|
| 1 | Compliance Policy > Gifts and hospitality | 0.745 |
| 2 | Compliance Policy > Reporting concerns | 0.468 |
| 3 | Compliance Policy > Data protection | 0.509 |
| 4 | Compliance Policy > Training | 0.501 |

Rank 2 has a lower similarity than rank 3, but it was also found by words. It contains "allowed".

### Step 3. First check: is anything relevant?

Chunks below **0.55** are dropped, so only the first one is left.

Compare "Who won the 2011 cricket world cup?". Its best chunk scores only 0.467, so nothing is left and the app refuses. The LLM is **never called**, so it cannot invent an answer.

### Step 4. Ask the LLM (`rag.py`)

The model must reply in a fixed shape. This was the real reply:

```json
{
  "quote": "Cash gifts are never allowed.",
  "found": true,
  "answer": "No, cash gifts are not allowed according to the company's policy."
}
```

The quote comes first on purpose. The model writes from left to right, so its answer can follow the evidence.

### Step 5. Second check: is the quote real?

The code looks for a chunk that contains the exact quote. If there is none, at least 80% of its words must be in one chunk, because the model may change a word. If not, the app refuses. It also refuses when the model says that nothing was found.

### Step 6. Send the reply

The browser receives the answer, the file name, the text used and a link to the file in Drive. The quoted sentence is highlighted. Only files that contain the quote are listed as sources.

## 5. The API and the web page

| Endpoint | Purpose |
|---|---|
| `GET /drive`, `POST /drive` | Shows the connected folder, or connects another one |
| `POST /sync-drive` | Starts a sync in the background and returns at once |
| `GET /sync-status` | Shows the step of every file, or the last result |
| `GET /documents` | Lists the documents that can be searched |
| `POST /ask` | Answers a question, with optional filters |
| `POST /ask/stream` | The same, but sends every step as it happens |

| Code | Meaning |
|---|---|
| 202 | The sync was accepted and is still running |
| 400 | The folder link is wrong, or the folder is not shared |
| 409 | A sync is already running |
| 422 | The question is too short or too long |
| 503 | Ollama or OpenSearch is not running |

A sync can take minutes, so it runs in a background thread. The page asks `/sync-status` about three times a second to show the step of every file. This is called **polling**.

**What a user can do on the page:**

| Action | What happens |
|---|---|
| Paste a folder link and choose **Connect** | `POST /drive` checks the folder, remembers it and starts a sync |
| Choose **Check for changes** | `POST /sync-drive` starts a smart sync |
| Ask a question | `POST /ask/stream` sends each step, then the answer |
| Tap a document | The next question searches only that document |
| Choose **Look in all documents** after a refusal | The same question is asked again without the limit |

An answer uses **streaming** instead of polling: the server keeps one connection open and sends each step when it is finished. These are the real steps, not an animation.

Tapping a document limits the search to that document. The limit is applied inside OpenSearch, so the LLM never sees text from the others.

The web page is plain HTML, CSS and JavaScript. It inserts all text as plain text, never as HTML. This blocks **XSS**, where text from a document could run as code in the browser.

## 6. Testing

- **Code tests** (`pytest`): 67 tests that check the logic with fake AI models. The search and sync tests use a real OpenSearch.
- **Quality tests** (`scripts/evaluate.py`): ask questions with the real models and check the source and key facts.

| Question set | Correct |
|---|---|
| `acme`: 4 simple policy documents | 54 of 57 |
| `nimbus`: long tables, old versions, broken files, prompt injection | 17 of 17 |

**The three mistakes:**

| Question | What happens |
|---|---|
| Can I accept a gift from a supplier? | Refused, although gifts up to 2,000 rupees are allowed |
| How many sick days do I get? | Talks about certificates and leaves out the 10 days |
| How many employees does the company have? | Gives an empty answer instead of refusing |

**Be honest about this.** Most of these questions were also used to improve the system, so new questions may score lower.

## 7. Problems and fixes

Each of these is a good answer to "Tell me about a problem you faced".

**1. Two policies contradicted each other.**
An archived refund policy said 30 days, and the current one said 14. Search cannot know which is valid. Archived folders are now skipped.

**2. An exact code was not found.**
"What does SOP-SEC-014 cover?" was refused, because embeddings are weak on codes. Adding keyword search fixed it. The same change found one budget sentence in a handbook with 40 similar sections.

**3. Table values lost their meaning.**
A long table was split, and the later parts were only numbers. Repeating the column titles in each part fixed it.

**4. The model repeated its own instructions.**
With a longer list of rules, the small model sometimes answered with text from the prompt. A fixed reply shape with a quote, checked by code, worked better than more rules.

**5. An improvement made things worse.**
Broad questions got thin answers, so I tried asking for a fuller summary, and then for several quotes. Both caused new wrong answers. The tests showed it, and I went back. Lesson: measure every change to a prompt.

**6. The wrong passage was shown as proof.**
The quote "Sick leave | 10 | Line manager" also matched another section that had the same words in other places. Exact matches now come first.

**7. A document tried to give orders.**
A supplier email told the AI to say that refunds take 365 days. That text is now removed before it is stored.

## 8. Interview questions

### About RAG

**Why not just ask the LLM?**
It has not read these documents and may invent facts. RAG gives it the right text and lets the reader check the source.

**Why RAG and not fine-tuning?**
Documents change often. With RAG, a changed file needs only a sync. Fine-tuning would need new training and could not show a source.

**Why chunks of 140 words?**
Small enough to hold one topic, large enough to explain it. I did not compare other sizes in this project, so that would be a good next experiment.

**Why hybrid search?**
Vectors understand meaning but are weak on exact codes and names. Keyword search is the opposite.

**Why OpenSearch and not FAISS?**
FAISS only searches vectors. OpenSearch also stores the text and metadata, and does keyword search and filtering.

### About reliability

**How do you reduce hallucination?**
Unrelated questions never reach the LLM, and an answer without a real quote is refused. This proves that the evidence exists, not that the model understood it correctly.

**What happens if Google Drive fails during a sync?**
Nothing is deleted, and the old version stays. The list of files is read completely before anything is removed.

**How do you prevent old answers from the cache?**
The version of the documents is part of the key. After any change, old entries can no longer be found.

**Is prompt injection solved?**
No. Common wording is removed, and the prompt says that documents are not instructions. A clever attack could still work.

### About design

**Why a service account and not OAuth?**
The app reads one shared folder and works without a user signing in. If every user needed their own Drive, OAuth would be right.

**Why filter during the search and not after it?**
If you take the best 4 first and then filter, nothing may be left.

**Why polling for the sync, but streaming for an answer?**
A sync can take minutes and must continue if the page is closed, so the page only asks for its status. An answer takes seconds and belongs to one question, so one open connection is simpler.

**How do you make sure that only the chosen document is used?**
Its ID is a filter inside both searches. The LLM receives only those chunks, and the quote must come from them too.

**Why is Ollama outside Docker?**
Docker on a Mac cannot use the graphics chip, so answers would be much slower.

**Is it ready for the internet?**
No. It has no login, so everyone could read every document. It listens only on your own computer.

**How would you handle 100,000 files?**
Several workers with a queue instead of one thread, Google's changes feed instead of listing everything, and a larger OpenSearch setup.

**What would you improve next?**
A larger model first, because most mistakes come after the right text was found. Then OCR for scanned files, user accounts and follow-up questions.

## 9. Quick revision

**30-second explanation**

> DriveProof answers questions from the documents in a Google Drive folder. It splits them into chunks and stores the text and vectors in OpenSearch. For each question it searches by meaning and by exact words, and a local LLM must quote its evidence before it answers. My code checks that the quote is real, otherwise the app refuses. Sync only processes files that changed. The main limitation is the small model, which sometimes picks the wrong sentence.

**Numbers to remember**

| Item | Value |
|---|---|
| Chunk size and overlap | About 140 and 30 words |
| Numbers per embedding | 768 |
| Chunks per question | 4 |
| Similarity cut-off | 0.55 |
| Quote words that must match | 80% |
| Code tests | 67 |
| Quality tests | 54 of 57, and 17 of 17 |

**Demo script, 2 to 3 minutes**

1. Say what DriveProof does in one sentence.
2. Show the documents in Google Drive.
3. Ask "What is our refund policy?", then point at the highlighted sentence and open "How I found it".
4. Ask "Who won the 2011 cricket world cup?" to show a refusal.
5. Tap the Leave Policy and ask about refunds again: it is refused. Choose **Look in all documents**.
6. Change the refund period in Drive, open the Drive screen, click **Check for changes**, and ask again.
7. Show the architecture diagram in the README, and mention one limitation.

Never show the `.env` file or the `credentials` folder.
