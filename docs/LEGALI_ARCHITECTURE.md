# LEGALI: architecture and how it works

Written 29 November 2026 from the code at that time. Nothing in this project has
been reviewed by a lawyer. Section 13 lists what is unfinished or unmeasured.

## 1. What it is

A local question-and-answer app for three Indian criminal laws of 2023:

| Short name | Law | Covers | Sections |
|---|---|---|---|
| BNS | Bharatiya Nyaya Sanhita | offences and punishments | 358 |
| BNSS | Bharatiya Nagarik Suraksha Sanhita | police and court procedure | 531 |
| BSA | Bharatiya Sakshya Adhiniyam | evidence | 170 |

It also holds the BNSS First Schedule (288 entries): for each listed offence,
whether it is cognizable, whether it is bailable and which court tries it.

A user asks in everyday English. The app finds one section (or one per part of a
two-part question) and quotes it exactly. A model-written explanation is off by
default. The user
is assumed to have no legal knowledge, so wrong answers are the main risk.

## 2. Technology

| Part | Choice |
|---|---|
| Web API | FastAPI, which also serves a plain HTML/JavaScript page |
| Other interface | Streamlit (same answering code) |
| Vector database | ChromaDB (local folder), collection `legali_corpus_v3`, cosine |
| Keyword search | BM25 (LangChain `BM25Retriever`), built in memory at startup |
| Embedding model | `BAAI/bge-base-en-v1.5`, fine-tuned for this project |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2`, fine-tuned for this project |
| Example-question search | the same BGE model, **not** fine-tuned |
| Answering model | `qwen2.5:7b-instruct` on Ollama (4096-token context) |
| Chat history | SQLite |
| Hardware | RTX 4050 6 GB. Search models run on the CPU, Qwen on the GPU |

A second model, `legali` (1.5B, fine-tuned), exists for an older answer mode. It
is **not** used in the current mode.

## 3. Answer modes (`ANSWER_MODE` in `.env`)

| Mode | How it works | Status |
|---|---|---|
| `choose` | search, Qwen picks a section, code quotes it | **current** |
| `direct` | search, the 1.5B model writes the whole answer | older; picked wrong sections often |
| `staged` | the model rewrites searches, filters, then answers | experimental |

Everything below describes `choose`.

## 4. The whole flow

```
Browser / API / Streamlit
        |
        v
1. Input checks (length, session id, rate limit)
        |
        v
2. Follow-up handling (code only)
        |
        v
3. Section number named?  --yes-->  look it up directly --------------+
        | no                         (or refuse another law)          |
        v                                                             |
4. Bail/cognizable/triable question naming an act?                    |
        | yes: pick among offences in the First Schedule table ------+
        | no                                                          |
        v                                                             |
5. Search: meaning (Chroma) + keywords (BM25) -> reranker             |
   best reranker score < -3.0 ?  --yes--> refuse                      |
        |                                                             |
        + example-question search                                     |
        v                                                             |
6. 10 candidates -> Qwen picks one, or none (refuse)                  |
        v                                                             |
7. Several parts? Split, and repeat steps 4-6 for each part           |
        |                                                             |
        v                                                             |
8. For each chosen section  <-----------------------------------------+
     heading (code) -> table lines (code) -> full law text (code)
     -> only if SUMMARY_MODE=unverified: explanation (Qwen) and check
        v
9. Stream to the user, then save the finished question and answer
```

**Main design rule:** code writes section numbers, table rows and quoted law. The
model only chooses among found sections (and, if turned on, explains them). So an answer
cannot cite a section that does not exist. It can still choose the wrong one.

## 5. Preparing the data (done once)

```
Official Gazette PDFs
  -> parse_gazette.py + parse_schedule.py  -> legali_corpus.json (1347 entries)
  -> create_chunks.py                      -> legali_chunks.json (1568 chunks)
  -> finalize_chunks.py                    -> legali_ready.json
  -> backend/scripts/ingest.py             -> ChromaDB index
```

- **Parsing:** the law is in a middle column, section titles in the margins. The
  parser reads them by position. (A fixed bug used to drop letters at the column
  edge in some sections.)
- **Chunking:** at most 384 tokens, counted with the embedding model's own
  tokenizer, because longer text was silently cut off. Cuts are made at legal
  boundaries (sub-section, clause, proviso, Explanation, Illustration), then
  sentences, then smaller marks. Every chunk starts with the section title. A cut
  list repeats its opening words.
- **Ingestion** is atomic: it builds `<name>_building`, checks the chunk count,
  then renames it into place. A failure leaves the old index. The index records
  which embedding model built it, and the app refuses to start on a mismatch.

## 6. Search in detail (`retrieval.py`, `choose.py`)

**Law search**

1. Meaning search: the question, with the BGE query prefix, against Chroma. Top 15.
2. Keyword search: BM25, top 15. Words are lowercased, stop words removed and
   plurals reduced.
3. The two lists are fused by weighted reciprocal rank: meaning 0.8, keywords 0.2.
4. The reranker scores each chunk against the question. Final order combines both
   ranks: `1/(60 + reranker place) + 1/(60 + search place)`.
5. At most 2 First Schedule chunks are kept. Chunks become a list of unique
   sections (table entries left out).

**Refusal threshold:** if the best reranker score is below `MIN_RELEVANCE`
(-3.0), the question is refused without asking Qwen. The value fits this reranker
only.

**Example search:** the question is compared with about 1,150 example questions,
each labelled with its section (AI-written). It helps with everyday wording, but
only knows sections that have examples.

**Combining into 10 candidates:** the law search's top 9 are always included. One
more place goes to the best of the rest. Order uses `1/(10 + place)`, with the
example list weighted 0.7.

## 7. Choosing, splitting and answering

All Qwen calls use temperature 0. There are up to five kinds:

| Call | Purpose | Reply |
|---|---|---|
| Act name | only for bail/cognizable questions: which act is named? | JSON |
| Choose | read 10 candidates (title + first 900 characters), pick one or 0, plus up to 2 related | JSON |
| Split | only if the question has "and", "also" and similar: list separate questions (max 3) | JSON |
| Summarise | put one section in simple words, at most about 120 words | text |
| Verify | one call per summary sentence: does the law say this? | JSON true/false |

The choosing prompt tells the model to match the facts to the section's
conditions, prefer the most exact section, pick procedure when asked what police
or a court can do, and pick 0 for other areas of law.

Rules in code around the model:

- **Section lookup** (`references.py`): "section 303 of BNS" is looked up
  directly. A number without a law gets a question back. IPC, CrPC, POCSO and
  other outside laws are refused, and their numbers are never mapped to these laws.
- **BNS section 4** (the general list of punishments) is removed from the choice
  unless the question asks about kinds of punishment.
- **Bail questions** show the First Schedule rows and no model summary. If no
  listed offence matches the named act, the app refuses.

**Summary check** (`verify.py`):

1. Code rejects a sentence with a number, duration or amount that is not in the
   section; words such as death, bailable, compensation or police that the
   section does not use; "you/your"; or a judgment of the user's own case.
2. Qwen is asked about each remaining sentence.
3. Failed sentences are removed. If more than half fail, no summary is shown.
4. The full section text is always quoted.

## 8. Application behaviour

| Endpoint | Does |
|---|---|
| `POST /chat` | streams events: `{"chunk"}`, `{"citations"}`, then `{"done": true}` or `{"error"}` |
| `POST /query` | same pipeline, collected into one JSON reply (503 on failure) |
| `POST /chat/stream` | same as `/chat`, session id required |
| `GET /api/sessions/{id}/messages` | read a saved chat |
| `DELETE /api/sessions/{id}` | delete it |
| `GET /health` | 200 only if the index is readable and the model is available, else 503 |

- **Follow-ups** (`followups.py`): earlier turns are never sent to the model,
  because it copied them. A short question (8 words or fewer) that plainly points
  back ("is it bailable?") is joined to the previous standalone question, and the
  answer says so. Other follow-ups are not recognised.
- **History:** only finished answers are saved, as question and answer together.
  The web page keeps one chat per browser tab and restores the last answer after a
  reload.
- **Statuses** (`status.py`): answered, partial, no_match, out_of_corpus,
  needs_clarification, system_error, model_unavailable.
- **Failures:** an unusable model reply is asked for once more, then reported as
  an error, never as "no law found". The law is quoted before any explanation is
  asked for. A cut-off answer is marked incomplete. The model timeout is 120
  seconds with one retry.
- **Concurrency:** search runs in a thread with a lock, so the server stays
  responsive while answering.
- **Startup:** a missing index, empty index or missing model folder gives a clear
  message.

## 9. Security and privacy

- 2000-character question limit, validated history, session ids of 16-64 characters.
- 20 questions per minute per address, held in memory.
- No other websites may call the API unless listed in `ALLOWED_ORIGINS`.
- Logs hold section ids and timings, not question text (`LOG_QUESTIONS=false`).
- Chats are stored unencrypted. There are no user accounts: anyone with a session
  id can read that chat. The app listens on the local computer only and is not
  ready for a public network.

## 10. Files

```
backend/app/
  api.py            web API, input checks, health
  rag.py            settings, startup, the single answering path
  choose.py         candidates, choosing, splitting, answer text
  retrieval.py      Chroma + BM25 + reranker
  references.py     section-number lookup, other-law refusal
  verify.py         summary checking
  status.py         how a question ended
  parse_table.py    the two tables in BNSS section 359
  check_corpus.py   compares the corpus with the Gazette PDFs
  followups.py      follow-up questions
  chat_store.py     SQLite history
  rate_limit.py     request limit
  keywords.py       word handling for BM25
  parse_gazette.py, parse_schedule.py, create_chunks.py,
  finalize_chunks.py, files.py      data preparation
  staged.py, prompts.py             older answer modes, shared prompts
  streamlit_app.py
backend/scripts/    ingest.py, auto_ingest.py, check_setup.py
backend/tests/      unit, API and end-to-end tests
frontend/           app.js and pages
training/           training and evaluation scripts, question files
```

## 11. Current settings (`.env`)

```
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=legali                 # only used by the older modes
ANSWER_MODE=choose
CHOOSE_MODEL=qwen2.5:7b-instruct
RAG_TOP_K=4                      # direct mode only
QUERY_EXPANSION=false            # direct mode only
EMBEDDING_MODEL=training/outputs/search_embedder_plain
RERANKER_MODEL=training/outputs/search_reranker_plain
COLLECTION_NAME=legali_corpus_v3
MIN_RELEVANCE=-3.0
```

## 12. Measured results

"First correct" means the first section shown is the one the question writer
expected. It does not mean the answer is legally right. Recall counts the expected
section among the candidates given to Qwen, in the top 1 / 4 / 10.

These come from the last full run, made **before** the missing-letter fix, a
change to the summary prompt, the BNS 4 rule and the application changes.

| Question set | Answerable | Recall 1/4/10 | First correct | Mean / p95 seconds |
|---|---|---|---|---|
| random | 52 | 37 / 46 / 50 | 43 | 10.5 / 23.0 |
| generated (by another model) | 96 | 5 / 47 / 89 | 72 | 12.9 / 18.8 |
| handwritten | 12 | 10 / 12 / 12 | 12 | 13.3 / 29.7 |
| two-part | 12 | 9 / 12 / 12 | 9 (all parts: 9) | 30.0 / 39.1 |
| bail | 14 | 6 / 12 / 13 | 12 | 7.3 / 8.1 |
| section lookup | 15 | not searched | 15 | 6.2 / 14.3 |

- All out-of-scope questions in these sets were refused (44 of 44).
- The candidate list order differs from the law search alone. On the generated
  set the law search by itself has recall 70 / 84 / 89, so the example search
  lowers the early places there while the model still sees the section in its 10.
- Summaries, rerun on 201 summaries after the prompt change: 7 withheld, 40
  sentences removed (before: 10 and 92).
- Summary checker on sentences with a known answer: removed 0 of 40 copied ones
  and 131 of 133 wrong ones (measured before the last two code rules).

## 13. Known weaknesses and unfinished work

**Weaknesses**

- Choosing the section loses more answers than search does. Known cases: "robbery"
  and "kidnapping" punishment questions get a special or aggravated section
  first; "can police arrest a woman after sunset" picked an unrelated offence.
- "Can a small child give evidence in court" no longer gets the right section
  into the candidates.
- Two-part questions are slow, and some one-part questions are split wrongly.
- Summaries can be wrong even after checking.
- Civil, land, rent and family law outside these three Acts is not covered.
- The law text is as of 25 December 2023, without later amendments.

**Not measured**

- Whether answers and summaries are legally correct. No unsupported-claim rate on
  a separately reviewed set exists; this needs a legal expert.
- The test questions were written by AI, so they are not independent ground truth.

**Unfinished**

- A final full evaluation of the current code.
- The setup test on a fresh copy of the project was still running when this was
  written.
- The Docker image has not been built or run.

## 14. Useful questions to ask about this design

1. How could section choice be improved within a 6 GB GPU and a local 7B model?
2. Is the example search worth keeping, given that it only knows some sections?
3. What would an expert-reviewed evaluation set need to contain?
