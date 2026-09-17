# LEGALI architecture audit

Audit date: 28 November 2026. Based on reading the code in this folder and on
read-only checks of the running setup. No application code was changed during
the audit.

**Update after the audit:** finding 1 (the unreachable bail table) has since been
fixed, and section-number lookup, summary checking, multi-part questions and
refusal of other laws have been added. The audit text below, including its line
numbers, describes the code **before** those changes. See "Search-and-choose
pipeline" in `training/README.md`.

## Read this first

**Names in the request do not match this code.**

| Requested | What is actually here |
|---|---|
| Project "NyayaSetu" | The project is **LEGALI**. A text search found no "NyayaSetu" (the search skipped `.venv`, `tools`, `outputs` and `data` folders). |
| Milvus | **No Milvus.** The vector database is **ChromaDB**, stored in `backend/data/chroma_db/`. |
| A local 7B LLM | Correct in the current mode: `qwen2.5:7b-instruct` (7.6B parameters, Q4_K_M) on Ollama 0.40.18. A fine-tuned 1.5B model, `legali`, is also installed and used by one other path. |

**Disclosure:** this audit was written by the same AI assistant that built
`choose.py`, the training scripts and parts of the current pipeline. Several
faults listed below are in that work.

**The five findings that matter most** (details in Part 9):

1. In the current mode the app **can never retrieve the bail table**, and it gave
   a one-sided answer to "Is theft bailable or non-bailable?".
2. **Choosing the section loses more answers than search does** on both test sets
   measured.
3. **BM25 keyword search is very weak** as configured and adds little.
4. The trained embedding model **cuts off 174 of 1422 chunks** at 384 tokens.
5. The web page **ignores chat history and never saves chats**.

Labels used: **UNVERIFIED** means not established from code or a check.

---

## Part 1: Project structure

```
LEGALI/
├── .env                      active settings (mode, models, collection)
├── start.ps1 / startup.sh    start uvicorn on 127.0.0.1:8000
├── setup.ps1                 create .venv, install, ingest, create chat tables
├── frontend/
│   ├── pages/index.html      the question page (Tailwind from a CDN)
│   ├── pages/…               acts.html, disclaimer.html, search.html
│   └── app.js                sends the question, reads the stream, renders it
├── backend/
│   ├── app/api.py            FastAPI routes; serves the web page
│   ├── app/rag.py            LegalRAG: loading, search, the answer paths
│   ├── app/choose.py         current pipeline ("choose" mode)
│   ├── app/staged.py         experimental pipeline; also load_sections, shorten
│   ├── app/prompts.py        prompts for "direct" mode and training
│   ├── app/streamlit_app.py  second interface, calls rag.query
│   ├── app/parse_gazette.py  official PDFs -> sections
│   ├── app/parse_schedule.py BNSS First Schedule table -> entries
│   ├── app/create_chunks.py  sections -> chunks
│   ├── app/finalize_chunks.py text cleanup
│   ├── scripts/ingest.py     chunks -> embeddings -> ChromaDB
│   ├── scripts/…             mostly one-off checks and older tools
│   ├── data/official/        bns.pdf, bnss.pdf, bsa.pdf
│   ├── data/final/           corpus, chunks (JSON)
│   ├── data/chroma_db/       vector database
│   ├── data/legali.db        SQLite chat tables
│   ├── logs/audit.log        request log
│   └── tests/test_api.py     4 API tests with the RAG class mocked
└── training/                 dataset building, training, export, evaluations
    ├── data/                 questions used for training, testing AND at runtime
    └── outputs/              adapters and trained search models used at runtime
```

| Item | Actual implementation |
|---|---|
| Frontend | Plain HTML and JavaScript, no framework. Entry: `frontend/pages/index.html` + `frontend/app.js` |
| Backend | FastAPI 0.165.0 on uvicorn. Entry: `backend.app.api:app` |
| Databases | ChromaDB 1.5.9 (vectors), SQLite (chat tables), JSON files (corpus and BM25) |
| Collections | `legali_corpus_plain` (active), `legali_corpus` (previous), 1422 items each |
| Embedding model | `training/outputs/search_embedder_plain` (trained from `BAAI/bge-base-en-v1.5`), loaded in `LegalRAG.__init__`, `rag.py:139` |
| Second embedding model | untrained `BAAI/bge-base-en-v1.5` for example questions, `choose.py:102` |
| Reranker | `training/outputs/search_reranker_plain` (from `ms-marco-MiniLM-L-6-v2`), `rag.py:143` |
| LLM | `qwen2.5:7b-instruct` through Ollama's OpenAI-compatible API, client built at `rag.py:213-222` |
| Ingestion | `parse_gazette.py` → `create_chunks.py` → `finalize_chunks.py` → `ingest.py` |
| Prompts | `choose.py:36-74`, `prompts.py`, `staged.py:30-92`, `rag.py:93-117`, `rag.py:356-370` |
| Background workers | None. Only async request handling |

### API routes (`backend/app/api.py`)

| Route | Lines | Used by | Calls |
|---|---|---|---|
| `GET /` | 75-77 | health check | returns a fixed "online" |
| `POST /chat` | 120-131 | **the web page** | `rag.stream_search` |
| `POST /chat/stream` | 133-146 | `scripts/test_streaming.py` only, among files checked | `rag.stream_search` with a session |
| `POST /query` | 105-118 | tests, Streamlit calls `rag.query` directly | `rag.query` |
| `GET /api/sessions` | 79-90 | nothing in `frontend/` | SQLite |
| `GET /api/sessions/{id}/messages` | 92-103 | nothing in `frontend/` | SQLite |
| `/` static mount | 149-150 | browser | files in `frontend/` |

### Configuration (`.env`, read at `rag.py:30-80`)

| Variable | Current value | Effect | Default if unset |
|---|---|---|---|
| `ANSWER_MODE` | `choose` | which pipeline `/chat` uses | `direct` |
| `CHOOSE_MODEL` | `qwen2.5:7b-instruct` | picks and summarises | same |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | model server | OpenRouter |
| `LLM_MODEL` | `legali` | `direct` mode and `/query` | `google/gemini-2.5-flash` |
| `EMBEDDING_MODEL` | trained folder | question and chunk vectors | BGE base |
| `RERANKER_MODEL` | trained folder | reranking | MiniLM |
| `COLLECTION_NAME` | `legali_corpus_plain` | collection | `legali_corpus` |
| `RAG_TOP_K` | `4` | chunks in `direct` mode (not used by `choose`) | 10 |
| `QUERY_EXPANSION` | `false` | query rewriting in `direct` mode | **`true`** |
| `SEARCH_DEVICE` | unset → `cpu` in choose mode | device for search models | GPU if present |
| `STAGED_MODEL` | unset | `staged` mode | `LLM_MODEL` |
| `OPENROUTER_API_KEY`, `LLM_API_KEY` | unset | keys | `"local"` for a local server |

---

## Part 2: The complete execution pipeline (current mode)

| # | Step | Where | In → out | Next |
|---|---|---|---|---|
| 1 | User presses Enter or a chip | `app.js:11-30` | text → `handleSearch` | `handleSearch` |
| 2 | Send request | `app.js:72-76` | `{query, history, session_id}` → `POST /chat` | `query_rag` |
| 3 | Receive | `api.py:120-131` | body parsed as `QueryRequest` (`query`, `history`). `session_id` is not a field, so it is **dropped** | `stream_search` |
| 4 | Validation | Pydantic type check only | no length, empty or language check | |
| 5 | Log; save chat if a session id exists | `rag.py:542-557` | query → `audit.log`. No session id from `/chat`, so **nothing saved** | `stream_chosen` (`rag.py:559-562`) |
| 6 | Query classification / rewriting / expansion | **None in this mode** | | |
| 7 | Law search | `choose.law_search`, `choose.py:120-131` | question → `LegalRAG.retrieve(top_k=30)` → section keys; **First Schedule entries removed** | `retrieve` |
| 7a | Dense search | `rag.py:239-263` | question with BGE prefix → vector → Chroma, 15 chunks | |
| 7b | Keyword search | `rag.py:199, 268` | raw question → BM25, 15 chunks | |
| 7c | Fusion | `rag.py:266-268` | `EnsembleRetriever`, weights 0.5/0.5, rank constant 60, duplicates matched by text | |
| 7d | Reranking | `rag.py:283-308` | (question, chunk) pairs → score; final rank = `1/(60+reranker rank) + 1/(60+search rank)` | |
| 7e | Cap and cut | `rag.py:326-340` | at most 2 schedule chunks, first 30 | back to `law_search` |
| 8 | Example search | `ExampleIndex.search`, `choose.py:109-117` | question → cosine against 1155 stored questions → up to 30 sections (891 sections have examples) | `combine` |
| 9 | Combine | `choose.py:134-140`, `178-181` | two rankings → score `1/(10+rank)` summed → **top 10 sections** | `pick` |
| 10 | Filtering / similarity threshold | **None.** Ten candidates are produced for any input, relevant or not | | |
| 11 | Context for choosing | `choose.py:143-153` | for each candidate: title + first **500 characters** of the whole section | LLM call 1 |
| 12 | LLM call 1: choose | `choose.py:154-160` | prompt → JSON `{facts, best, others}` | parse |
| 13 | Parse choice | `choose.py:161-175` | numbers → section keys. `best` 0, missing or bad JSON → **refusal** | `stream_answer` |
| 14 | Context for explaining | `choose.py:201-204` | the **first** section only, up to 9000 characters from the corpus | LLM call 2 |
| 15 | Header written by code | `choose.py:205-208` | title, section number, Act | |
| 16 | LLM call 2: summarise | `choose.py:210-226` | streamed text | |
| 17 | Quote, related sections, notice | `choose.py:228-239` | quote up to 6000 characters, up to 2 other titles, warning | |
| 18 | Stream to browser | `rag.py:741-746` | `data: {"chunk": …}` events | |
| 19 | Citations | `rag.py:752-753`, `choose.citation` | chosen keys → citation cards | |
| 20 | Output checking | **None** in this mode. The summary is not verified | | |
| 21 | Render | `app.js:87-117, 138-151` | escaped text, bold and `[Section N]` styling, cards | |

### Other execution paths

| Path | When | Chain | How it differs |
|---|---|---|---|
| `direct` | `ANSWER_MODE=direct` | `stream_search` → optional `analyze_query_for_filters` → `retrieve(top_k=RAG_TOP_K)` → `build_context_block` → `choose_system_prompt` → one streamed call to `LLM_MODEL` | one model writes the whole answer and its citations; every retrieved chunk is listed as a citation |
| `staged` | `ANSWER_MODE=staged` | `staged.find_sections` → `understand` → `find_candidates` → `keep_applicable` → answer call | model writes searches; documented as unreliable in `training/README.md` |
| `/query` | always, **ignores `ANSWER_MODE`** | `rag.query` → `retrieve(top_k=5)` → `generate_response` → `validate_response` | asks `LLM_MODEL` for JSON; used by Streamlit |

In `direct` mode, a "refusal" is detected by the phrase "does not contain
information" (`rag.py:710`) and citations are then cleared.

If search returns nothing, `direct`/`staged` return a fixed refusal
(`rag.py:595-601`). With a populated vector database this effectively never
happens.

---

## Part 3: How the LLM and retrieval communicate

| # | Question | Answer from the code |
|---|---|---|
| 1 | Does the LLM talk to the vector database? | **No.** Python searches Chroma and BM25, then pastes text into prompts. |
| 2 | Does the LLM make embeddings? | **No.** Separate sentence-transformer models do. |
| 3 | Does the LLM rewrite the query before retrieval? | Not in `choose`. Code exists for `direct` (`QUERY_EXPANSION`, off) and `staged`. |
| 4 | Does the LLM decide scope? | **Indirectly.** The choosing prompt allows `0` for "another area of law, or no section fits". There is no separate classifier. |
| 5 | Does it receive retrieved documents? | Yes: ten shortened sections in call 1, one section in call 2. |
| 6 | Exact prompts | below |
| 7 | Inserted as plain text? | Yes, by Python `str.format`. |
| 8 | Only retrieved material, or own knowledge? | The prompt asks it to add nothing. **Nothing enforces it**, so pretrained knowledge can appear in the summary, and has (Part 9, finding 1). |
| 9 | How are citations made? | By code from the chosen section keys. In `direct` mode the model types `[Section X]` itself, unchecked. |
| 10 | Tools or function calling? | **None used.** Plain chat completions; call 1 requests JSON output. |

### Prompt for call 1 (`choose.py:36-56`), `{braces}` are dynamic

```
A person in India asked a legal help service:

"{question}"

The service only holds three laws: offences and their punishment, police and
court procedure (including land possession disputes and maintenance), and
evidence. Below are sections found by search. Most of them do not fit.

{candidates}      <- "1. <title>\n<first 500 characters>" … up to 10

Pick the ONE section that answers this person best.
- If they describe something that happened, pick the section for that act. Check
  its conditions against the facts: who did it, to whom, with what, and how.
- Prefer the most exact section over a general one.
- If they ask what they, the police or a court can do, pick the procedure.
- If the question belongs to another area of law, or no section fits, pick 0.

Reply in JSON, in this order:
{"facts": "what the person is asking, in one sentence",
 "best": number of the best section, or 0,
 "others": [numbers of up to 2 other sections that also help]}
```

The candidates are numbered 1 to 10 and show the **title, not the Act or section
number**. The model therefore cannot match a question that names "Section 329".

### Prompt for call 2 (`choose.py:60-74`)

```
Put a rule from Indian law into simple English.

THE RULE: {title}
{text}

A reader wants to know about this: "{question}"

Write at most 120 words saying what the rule says, starting with the part that
matters for the reader.
- Write only about "a person", "the police", "the court" and so on, as the rule
  does. Never write "you" or "your".
- Do not say whether the rule applies to the reader and do not give advice.
- Add nothing that is not in the rule.
- Give any punishment, time limit or condition exactly as the rule states it.
- Do not write any section number.
```

Neither call sends a system message. The Ollama model has a default one ("You
are Qwen … a helpful assistant"); whether Ollama adds it to these calls is
**UNVERIFIED**.

### Prompt in `direct` mode (`prompts.py`)

System message: `SYSTEM_PROMPT` (answer only from context, cite as
`[Section X]`), or `COMPARE_PROMPT` if the question contains "difference",
"compare", "vs", "versus", "distinction" or "punishment between" (a substring
match, so "vs" also matches inside words). User message:

```
LEGAL CONTEXT:
--- START {act}, SECTION {section} ---
TITLE: {title}
SOURCE_ID: [{chunk id}]
TEXT:
{chunk text}
--- END {act}, SECTION {section} ---
…
USER QUESTION:
{question}

ANSWER (As a Legal Stenographer):
```

### Function-call chain

```
api.query_rag                      api.py:120
└─ LegalRAG.stream_search          rag.py:538
   └─ LegalRAG.stream_chosen       rag.py:732
      ├─ choose.find_sections      choose.py:178
      │  ├─ choose.law_search      choose.py:120
      │  │  └─ LegalRAG.retrieve   rag.py:229   (Chroma + BM25 + reranker)
      │  ├─ ExampleIndex.search    choose.py:109
      │  ├─ choose.combine         choose.py:134
      │  └─ choose.pick            choose.py:143  → LLM call 1
      ├─ choose.stream_answer      choose.py:195  → LLM call 2
      ├─ choose.citation           choose.py:185
      └─ LegalRAG.save_answer      rag.py:723
```

---

## Part 4: RAG classification

**A hybrid, multi-stage, modular RAG with an LLM selection step.** It is not
agentic and not graph-based. The "advanced" label fits because of fusion and
reranking.

| Capability | Implemented? | Evidence in code | Explanation |
|---|---|---|---|
| Dense retrieval | Yes | `rag.py:239-263` | BGE-based vectors, cosine, Chroma |
| Sparse / BM25 | Yes | `rag.py:171-202` | LangChain default splitting: `text.split()`, case-sensitive, punctuation kept |
| Hybrid search | Yes | `rag.py:266-268` | rank fusion 0.5/0.5 |
| Reranking | Yes | `rag.py:283-311` | cross-encoder rank blended with search rank |
| Second-source retrieval | Yes (`choose`) | `choose.py:88-140` | similar example questions point to sections |
| LLM selection of documents | Yes (`choose`, `staged`) | `choose.py:143` | picks from ten |
| Query rewriting | Only `direct`/`staged`; off now | `rag.py:92-134`, `staged.py:135` | |
| Query decomposition | Only `staged` | `staged.py:135-172` | several searches |
| Multi-query retrieval | Only `staged` | `staged.py:156-172` | |
| Metadata filtering | **No** | the router's `act` output is never used (`rag.py:580-581`) | only a post-filter removes schedule entries |
| Similarity threshold | **No** | | |
| Context compression | **No**, despite the class name | `rag.py:312` | `ContextualCompressionRetriever` only reorders and cuts the list; text is truncated by characters in `choose` |
| Parent-child retrieval | Partly (`choose`, `staged`) | `staged.py:102`, `choose.py:204` | chunks are searched, whole sections are read. The README's "Recursive RAG (Parent–Child)" has no recursive implementation |
| Agent-based retrieval | **No** | prompt text says "Agent" only | |
| Iterative retrieval | **No** | | |
| Citation verification | **No** | | numbers are correct by construction in `choose`; claims are not checked |
| Retrieval evaluation | Offline only | `training/test_search.py`, `test_pipeline.py` | nothing at runtime |
| Graph RAG | **No** | | |

---

## Part 5: Document ingestion

| # | Topic | Implementation |
|---|---|---|
| 1 | Sources | Three official Gazette of India PDFs dated 25 December 2023 (`backend/data/README.md`) |
| 2 | Formats | PDF into JSON. No upload feature |
| 3 | Loading | `pdfplumber`, `parse_gazette.py:115-123` |
| 4 | OCR | **None** |
| 5 | Extraction | By page layout: body column x 117-481 and font size separate law text from margin titles (`parse_gazette.py:24-57`) |
| 6 | Structure | **Chapters and sections** only. A section starts at the next expected number (`159-171`). Subsections, clauses, provisos and illustrations stay inside the section text. Sub-headings are dropped. The run stops if the section count is wrong (`194-195`) |
| 6b | Offence table | `parse_schedule.py` reads columns by position: one entry per BNS section with punishment, cognizable, bailable, court (288 entries) |
| 7-8 | Chunking | `create_chunks.py`: target maximum 700 "tokens" **estimated as characters ÷ 4**. Sections above that are split at `Explanation`, `Illustration`, `(1)`, `(a)`, else sentences, then merged. **No overlap.** The 400 minimum is declared but not enforced. Title is put on top of every chunk |
| | Result | 1347 corpus entries → 1422 chunks; 61 sections have more than one |
| 8b | Cleanup | `finalize_chunks.py`: Unicode normalisation, control characters and "Page N" lines removed |
| 9 | Metadata | `act`, `chapter`, `section_number`, `title`, `chunk_index` (`ingest.py:77-83`) |
| 10 | Embedding | `EMBEDDING_MODEL`, normalised, no query prefix on documents (correct for BGE) |
| 11 | Storage | **ChromaDB** upsert in batches of 100 (`ingest.py:116-127`) |
| 12 | Duplicates | Repeated ids get `-dupN` (`72-75`); currently 0 repeats and 1422 distinct texts |
| 13 | Updates / deletion | **Full rebuild only:** the collection is deleted, then refilled (`21-27`). No per-document update |

Risks visible in the code:

- The splitting pattern also matches **references** such as "sub-section (1)", so
  long sections can be broken mid-sentence. 54 chunks contain a line break
  between "sub-section", "clause" or a section number and the following "(".
- The collection is deleted **before** embeddings are made, and batch errors are
  only printed. A failed run can leave a missing or partial collection.
- Any `*vectors*.json` in `data/final` would be used instead of the model,
  whatever model made it (`ingest.py:41-53`). None is there now.
- BM25 reads `*_ready.json` at startup while dense search reads Chroma. After a
  rebuild without ingest they can disagree. All 1422 texts match today.
- `legali_corpus.json` (whole sections) is a third copy, used by `choose`.
- `scripts/auto_ingest.py`, `migrate_to_db.py`, `patch_v2.py` and the
  `parse_bns/bnss/bsa/it_act` files are older tools outside this pipeline.

---

## Part 6: Vector database (ChromaDB, not Milvus)

| Setting | Value |
|---|---|
| Connection | embedded `chromadb.PersistentClient(path=backend/data/chroma_db)`, `rag.py:154` |
| Collection | `COLLECTION_NAME` → `legali_corpus_plain` |
| Schema | id, document text, 768-number embedding, metadata (5 fields above) |
| Primary key | id such as `BNS-1-1` |
| Index | HNSW: `max_neighbors` 16, `ef_construction` 100, `ef_search` 100 |
| Metric | cosine |
| Search | `collection.query(query_embeddings, n_results=15)`, `rag.py:251-254` |
| Filters | none |
| Results to text | stored documents and metadata become LangChain `Document`s (`rag.py:255-261`); `choose` then looks up the whole section by `(act, section_number)` |

Population is described in Part 5. `fetch_k` is fixed at 15 even when 30 results
are requested, so `retrieve` can return at most 30 chunks (26 to 29 in the
traces). The `lambda_mult` argument is unused.

---

## Part 7: The local LLM

| Item | `choose` call 1 | `choose` call 2 | `direct` mode |
|---|---|---|---|
| Model | qwen2.5:7b-instruct | qwen2.5:7b-instruct | `LLM_MODEL` (`legali`, 1.5B Q8_0) |
| Temperature | 0.0 | 0.0 | 0.0 |
| Top-p | not set (server default, **UNVERIFIED**) | same | same |
| Max output tokens | 200 | 250 | 2000 (`/query`: 1000) |
| Output | JSON object | stream | stream |
| Timeout | none set: client default 600 s, 2 retries | same | 180 s local, 30 s OpenRouter |
| Context window | 4096, as reported by Ollama for the loaded model; the app does not set it | same | `legali` has `num_ctx 8192` |

- **Runtime:** Ollama, a separate local process. The app calls it over HTTP with
  the `openai` library. Nothing leaves the machine with the current `.env`.
- **Loading:** Python creates the client once. Ollama loads and unloads model
  weights itself. Observed earlier: about 4.2 of 5.15 GB of the 7B model on the
  graphics card, so part of it ran on the processor.
- **Errors:** `choose` mode sends one error event to the page (`rag.py:747-750`).
  If call 2 fails, part of the answer may already be shown.
- **Fallback models** are used only with OpenRouter and only by `/query`
  (`rag.py:73-80, 390`). If all fail, `/query` returns the text "System Error:
  API Connection Failed. (Showing Mock Data)" as an answer.
- **The fine-tuned model:** QLoRA adapter (r=16, alpha=32) on
  `Qwen2.5-1.5B-Instruct`, merged into dequantised 4-bit weights and converted to
  GGUF (`training/export_to_ollama.py`). It is not used in `choose` mode.

---

## Part 8: Diagrams

### A. High-level architecture

```mermaid
flowchart LR
    U[Browser: index.html and app.js] -->|POST /chat| A[FastAPI api.py]
    A --> R[LegalRAG rag.py]
    R --> C[choose.py]
    C --> E1[Trained embedder] --> V[(ChromaDB)]
    C --> B[BM25 in memory]
    C --> X[Trained reranker]
    C --> E2[BGE base + 1155 example questions]
    C -->|whole sections| J[(legali_corpus.json)]
    C -->|HTTP, two calls| L[Ollama: qwen 7B]
    R --> S[(audit.log and SQLite)]
    P[Gazette PDFs] --> I[Parse, chunk, ingest] --> V
    I --> K[(legali_ready.json)] --> B
    I --> J
```

### B. Runtime sequence

```mermaid
sequenceDiagram
    participant U as app.js
    participant A as api.py
    participant R as LegalRAG
    participant S as Search
    participant L as Ollama 7B
    U->>A: POST /chat {query}
    A->>R: stream_search(query)
    R->>S: dense 15 + BM25 15, fuse, rerank
    S-->>R: ranked sections
    R->>S: similar example questions
    S-->>R: ranked sections
    R->>R: combine, keep 10
    R->>L: choose one (500 characters each)
    L-->>R: JSON {best, others}
    alt best is 0 or unreadable
        R-->>U: fixed refusal
    else a section is chosen
        R-->>U: title and section number (code)
        R->>L: summarise that section
        L-->>U: streamed summary
        R-->>U: quoted law, related sections, notice
    end
    R-->>U: citations
```

### C. Ingestion

```mermaid
flowchart TD
    P[bns.pdf, bnss.pdf, bsa.pdf] --> G[parse_gazette.py: sections]
    P --> H[parse_schedule.py: offence table]
    G --> J[legali_corpus.json: 1347 entries]
    H --> J
    J --> C[create_chunks.py] --> F[finalize_chunks.py]
    F --> D[legali_ready.json: 1422 chunks]
    D --> I[ingest.py: delete collection, embed, upsert]
    I --> V[(ChromaDB, 768 dimensions, cosine)]
    D -->|read at app start| B[BM25]
```

### D. Who invokes what

```mermaid
flowchart TD
    Q[Question] --> PY[Python code decides every step]
    PY -->|invokes retrieval| RET[retrieve + ExampleIndex]
    RET -->|10 sections| PY
    PY -->|builds prompt 1| L1[LLM: pick a number]
    L1 -->|number or 0| PY
    PY -->|builds prompt 2| L2[LLM: summarise one section]
    L2 -->|text| PY
    PY -->|adds number, quote, citations| OUT[Answer]
```

---

## Part 9: Weaknesses, with evidence

### Retrieval compared with generation

Measured for this audit. "Found" means an accepted section is within the first N
distinct sections.

**52 "random" questions** (written by the pipeline's author and used to set how
the two searches are combined, so optimistic):

| Stage | Top 1 | Top 4 | Top 10 | Top 15 |
|---|---|---|---|---|
| Dense only | 37 | 47 | 49 | 49 |
| BM25 as used | 8 | 15 | 22 | 25 |
| BM25 with lowercase, punctuation removed | 12 | 18 | 24 | 27 |
| Full law search (fused + reranked) | 38 | 47 | 49 | 49 |
| Example questions only | 27 | 41 | 47 | 47 |
| Final candidates | 36 | 45 | **51** | 51 |

**96 generated questions** (a different writer; their sections have no example
questions):

| Stage | Top 1 | Top 4 | Top 10 | Top 15 |
|---|---|---|---|---|
| Dense only | 70 | 84 | 89 | 92 |
| BM25 as used | 25 | 41 | 52 | 55 |
| BM25 with lowercase, punctuation removed | 34 | 53 | 58 | 63 |
| Full law search | 66 | 86 | 88 | 89 |
| Example questions only | 1 | 1 | 2 | 3 |
| Final candidates | 5 | 35 | **85** | 85 |

Where answers were lost, using the earlier end-to-end results of the same code:

| Set | First section correct | Lost in search (not in the 10) | Lost in choosing |
|---|---|---|---|
| 52 random | 45 | 1 | 6 |
| 96 generated | 70 | 11 | 15 |

These sets use clear single-topic questions. Loose real-world wording is likely
to do worse at both steps (**UNVERIFIED** how much).

### Traces of three problem questions

| Question | Accepted-looking candidates present | Model's choice | Failing step |
|---|---|---|---|
| The 5 cents / Section 329 question | BNSS 164 (3rd), BNS 329 (10th) | refused | choosing; the civil-law half is also outside the corpus |
| "My neighbour stole my land" | BNS 329 (3rd), BNSS 164 (4th) | BNS 303 theft | choosing |
| "What to do if someone steals money from me" | BNS 303 (2nd); the police complaint section, BNSS 173, absent | usually refused; once BNSS 499 | both |

**Consistency:** candidate lists were identical on every repeat. "Stole my land"
and a murder question gave the same choice 8 times of 8. The money question was
refused in repeated runs but chose BNSS 499 on one earlier run with the same
code. The cause of that difference is **UNVERIFIED**; temperature 0 did not
guarantee the same result here.

### Critical issues

**1. The bail table is unreachable in `choose` mode.**
`law_search` drops every First Schedule entry (`choose.py:128-129`). The comment
says they are "added later where it helps", but **no code adds them**, and no
example question points to them. Asked "Is theft bailable or non-bailable?", the
running app chose BNSS 480 (bail in non-bailable cases), whose text does not
mention theft, and the summary stated that theft "is a non-bailable offence".
The table in the corpus says theft is non-bailable in general **but bailable and
non-cognizable where the property is worth less than 5,000 rupees** (with
conditions on punishment). The answer left that out and made a claim its quoted
law did not support.

**2. Nothing checks the summary.** Output of call 2 goes straight to the user
(`choose.py:224-226`). The prompt rules are requests only. Summaries have never
been scored.

**3. The choosing step is the largest measured loss.** It sees only the first 500
characters (618 of 1059 sections are longer), no section numbers, and must
return one winner.

**4. BM25 is weak and equally weighted.** Whitespace splitting means "Theft?" and
"theft" differ. Fused and reranked search was barely better than dense search
alone at top 4 on one set (86 against 84) and equal on the other.

**5. Embedding truncation.** `train_search.py:122` sets `max_seq_length = 384` and
the saved model keeps it: **174 of 1422 chunks** are cut, against 98 for the
original model at 512. The reranker's limit is 512; 98 chunks exceed it. Chunk
sizes were estimated in characters, not tokens (longest chunk: 725 tokens).

**6. Example fusion helps unevenly.** It raised random top-10 from 49 to 51, and
lowered generated top-10 from 88 to 85 and top-1 from 66 to 5, because sections
without examples are pushed down. The order matters because the model sees it.

**7. Scope and abstention.** No threshold or classifier. Refusal depends entirely
on one model reply. Unreadable JSON is shown as "law not covered".

**8. Chat history and saving are broken for the web page.** `app.js` sends
`history` and `session_id` to `/chat`; history is ignored (`rag.py:658-659`, on
purpose) and the session id is dropped. Both SQLite tables had 0 rows. Follow-up
questions cannot work.

**9. Two behaviours behind one app.** `/query` and Streamlit ignore `ANSWER_MODE`
and ask the small model for JSON, a format it was not trained on in
`prompts.py` (effect **UNVERIFIED** since the last changes).

**10. A fresh copy would not run.** `.gitignore` excludes `training/data/`,
`training/outputs/` and `backend/data/*`. `choose` mode loads two files from
`training/data` at startup (`choose.py:93-96`), and `.env` points to models in
`training/outputs`.

### Other weaknesses

| Area | Issue | Evidence |
|---|---|---|
| Latency | Searches run synchronously inside `async` code, blocking other requests | `choose.py:178-181` |
| Latency | `retrieve` rebuilds its classes and retrievers on every call | `rag.py:229-314` |
| Latency | Two model calls; about 6 to 15 seconds in earlier tests | test logs |
| Errors | Failed startup leaves `rag=None` while the health check says "online" | `api.py:38-43, 75-77` |
| Errors | No timeout set on `choose` calls | `choose.py:154, 210` |
| Security | No login or rate limit; CORS allows any origin; session routes are open | `api.py:28-34, 79-103` |
| Security | No question length limit; behaviour past the context window **UNVERIFIED** | `api.py:49-55` |
| Privacy | Full questions are written to `audit.log` with no rotation | `rag.py:83-90, 543` |
| Offline claim | Startup calls an NLTK download that no file in `backend/app` then uses; pages load Tailwind from a CDN | `rag.py:23-28`, HTML pages |
| Coverage | No civil, rent or land ownership law, no POCSO or IT Act, no changes after 25 December 2023 | `backend/data/README.md` |
| Frontend | `search.html` calls `switchTab`, which is not defined in `frontend/` | `search.html:196-200` |
| Deployment | Docker runs `app/pdf_processing.py`, not the API | `backend/Dockerfile` |
| CI | Uses Python 3.9 and lints `backend` only; local setup is 3.12. Whether CI passes is **UNVERIFIED** | `ci.yml` |
| Tests | The 4 API tests replace the whole RAG module with a mock, so they test no retrieval or answering | `tests/test_api.py:6-16` |
| Quality | Training and example questions are AI written; nothing is lawyer reviewed | `training/README.md` |

---

## Part 10: Final deliverable

### 10.1 The architecture in plain English

Think of a library with an assistant.

1. The law was copied out of the official PDFs, one section at a time. Long
   sections were cut into pieces.
2. Each piece was turned into a list of numbers that captures its meaning, and
   stored in ChromaDB.
3. When you ask something, Python looks in two ways: by meaning (vectors) and by
   shared words (BM25). A third model re-orders what was found.
4. Python also asks "which earlier example questions sound like this one?" and
   notes their sections.
5. It merges both lists into ten sections.
6. The 7B model sees the start of each and picks one, or none.
7. The same model rewrites that one section simply. Python adds the section
   number, the real text and a warning.

The model never searches. It only chooses and rephrases what Python hands it.

### 10.2 Request lifecycle

1. `handleSearch` (`app.js:33`) posts to `/chat`.
2. `query_rag` (`api.py:120`) calls `stream_search`.
3. `stream_search` (`rag.py:538`) logs and branches on `ANSWER_MODE`.
4. `stream_chosen` (`rag.py:732`) calls `find_sections`.
5. `law_search` → `retrieve` (`choose.py:120`, `rag.py:229`).
6. `ExampleIndex.search` (`choose.py:109`).
7. `combine`, keep 10 (`choose.py:134, 180-181`).
8. `pick`: model call 1 (`choose.py:143`).
9. `stream_answer`: header, model call 2, quote, notice (`choose.py:195`).
10. Citations event, optional save (`rag.py:752-756`).
11. `app.js` renders the stream and cards (`app.js:87-151`).

### 10.3 RAG classification

**Hybrid, multi-stage, modular RAG with LLM-based selection.** Hybrid because of
dense plus BM25; multi-stage because of fusion, reranking, a second retrieval
source and model selection; modular because three answer modes can be switched.
**Not** agentic, iterative or graph RAG: the code fixes every step.

### 10.4 LLM and retrieval

Retrieval happens first and entirely in Python. The model gets text, not access.
Call 1 turns ten candidates into a number; call 2 turns one section into plain
words. Retrieval limits what the model *can* choose; the model decides what the
user *sees*. A wrong answer is a **search failure** if the right section is not
among the ten, otherwise a **choosing or summarising failure**.

### 10.5 Implemented and missing

| Component | Status |
|---|---|
| Web page, streaming API | Implemented |
| Official-source ingestion | Implemented (three Acts, 2023 text) |
| Dense, BM25, fusion, reranking | Implemented |
| Example-question retrieval | Implemented (`choose`) |
| LLM section selection | Implemented (`choose`) |
| Citations built by code | Implemented (`choose`) |
| Offence/bail table lookup | **Broken in `choose`** |
| Scope classifier or score threshold | Missing |
| Summary or citation verification | Missing |
| Section-number lookup ("Section 329") | Missing |
| Follow-up questions | Missing |
| Chat saving from the web page | Not working |
| Document updates | Full rebuild only |
| Runtime quality monitoring | Missing (log only) |
| Authentication, rate limiting | Missing |
| Working Docker deployment | Missing |

### 10.6 Critical issues, in the order to address them

| Order | Issue | Why first |
|---|---|---|
| 1 | Bail/offence table unreachable | gives incomplete legal statements today |
| 2 | Unverified summaries | same risk for every answer |
| 3 | Selection step quality | largest measured loss |
| 4 | Truncated embeddings, then BM25 | measurable retrieval fixes |
| 5 | Runtime files excluded by `.gitignore` | the work cannot be shared or restored from a commit |

No fix has been applied or tested as part of this audit.

### 10.7 Fifteen questions you should be able to answer

Short answers follow; try them yourself first.

1. Which vector database do you use, and what is its distance metric?
2. Does your LLM query the database?
3. Why two embedding models?
4. How are dense and BM25 results merged?
5. How does your reranker's score affect the final order?
6. How are sections chunked, and what is wrong with the token estimate?
7. Why do you search chunks but read whole sections?
8. How many model calls does one answer need, and what does each do?
9. How can the app cite a wrong section if code writes the number?
10. How do you refuse out-of-scope questions?
11. How would you tell a retrieval failure from a generation failure?
12. What is your top-10 retrieval rate, and why is that figure biased?
13. Why does BM25 perform badly here?
14. Is temperature 0 enough for repeatable answers?
15. What would a fresh clone be missing?

<details>
<summary>Answers</summary>

1. ChromaDB, HNSW index, cosine.
2. No. Python does; the model receives text.
3. The trained one searches the law; the untrained one matched example questions better.
4. Rank fusion with equal weights and constant 60.
5. It is blended: `1/(60+reranker rank) + 1/(60+search rank)`.
6. By subsection markers up to about 700 "tokens" counted as characters ÷ 4; real lengths can exceed model limits.
7. Chunks match precisely; punishments and provisos may be in another part of the section.
8. Two: choose a section, then summarise it.
9. The number matches the chosen section, but the chosen section can be the wrong one.
10. Only the choosing model replying 0 (or an unreadable reply).
11. Check whether an accepted section was among the ten candidates.
12. 51/52 random (tuned on them) and 85/96 generated.
13. Whitespace-only splitting, case-sensitive, and everyday words differ from statute words.
14. Not shown here; one question gave two different choices.
15. The corpus, the vector database, the example questions and the trained models.

</details>

---

## How this was checked

- Read the runtime, ingestion, frontend, configuration and main training files.
  Older scripts in `backend/scripts` were only searched, not read in full.
- Checked a **copy** of the Chroma database; opened SQLite read-only.
- Traced searches and model choices with temporary scripts outside the project.
- Sent a few test questions to the running app. These add lines to
  `backend/logs/audit.log`.
- The end-to-end accuracy figures come from earlier runs on the same day and were
  not rerun.
