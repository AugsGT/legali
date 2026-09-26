# LEGALI

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Code Style: Black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

LEGALI is a Retrieval-Augmented Generation (RAG) legal assistant for India's
three 2023 criminal laws (BNS, BNSS and BSA), using the official Gazette text. It
can run entirely on one computer with Ollama.

It is a research project, **not legal advice**. It can choose the wrong section.

## Features

- Searches the law by meaning and by keywords, then a model picks the section.
- Quotes the whole section it chose. Model-written explanations are off unless
  `SUMMARY_MODE=unverified` is set; no lawyer has reviewed any of them.
- Shows bail, arrest and court details from the BNSS First Schedule.
- Refuses questions it finds no section for, and reports a failure of the model or
  the search as a failure, not as a refusal.

## Project Structure

```
.
├── backend/
│   ├── app/               # API, search, answering, chat history
│   ├── data/              # Law text; the index and chats are made here
│   ├── scripts/           # Setup, ingestion and evaluation scripts
│   └── tests/
├── frontend/              # Web page, served by the API
├── training/              # Training and evaluation
├── reports/               # Measurements and decisions
├── docs/                  # Architecture, and older design reports
└── docker-compose.yml
```

## Getting Started

Needs [uv](https://docs.astral.sh/uv/) and either
[Ollama](https://ollama.com/) (local) or an OpenRouter key (cloud).

### Windows

Run from the project root:

```powershell
.\setup.ps1
```

It makes `.venv` with the tested versions (`backend/requirements.lock`), copies
`.env.example` to `.env` if there is none, builds the search index and then says
what is missing. Edit `.env` to choose the model, then:

```powershell
.\start.ps1
```

Open `http://localhost:8000/pages/index.html`.

### Linux / macOS

These steps have not been tried on Linux or macOS. With Python 3.12:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
# CPU build for Linux. On macOS leave out --index-url.
# For an NVIDIA card use .../whl/cu128 instead of .../whl/cpu.
pip install "torch==2.11.0" --index-url https://download.pytorch.org/whl/cpu
pip install -c backend/requirements.lock -r backend/requirements.txt
cp .env.example .env
python backend/scripts/ingest.py
python backend/scripts/check_setup.py
./startup.sh
```

### The local setup that was measured

For the results in [training/README.md](training/README.md), `.env` needs:

```
LLM_BASE_URL=http://localhost:11434/v1
QUERY_EXPANSION=false
ANSWER_MODE=choose
CHOOSE_MODEL=qwen2.5:7b-instruct
```

```powershell
ollama pull qwen2.5:7b-instruct
```

The search models trained for this project (about 500 MB) are not in git. To make
them (needs an NVIDIA card, about 15 to 20 minutes):

```powershell
.venv\Scripts\python.exe training\train_search.py --plain
```

Then add these lines to `.env` and run `backend\scripts\ingest.py` again:

```
EMBEDDING_MODEL=training/outputs/search_embedder_plain
RERANKER_MODEL=training/outputs/search_reranker_plain
COLLECTION_NAME=legali_corpus_v3
MIN_RELEVANCE=-3.0
```

Training again gives slightly different models, so the measured numbers will not
repeat exactly. `MIN_RELEVANCE` was chosen for one reranker; check it again with
`training\test_threshold.py`.

### Docker

```powershell
docker compose up --build
```

See the notes at the top of `docker-compose.yml`. The image has not been built or
run yet.

### Checking that it works

- `http://localhost:8000/health` returns 200 only if the index is there and the
  language model answers; otherwise it says which part is wrong.
- Restart the app after building the index again.

### Tests

```powershell
.venv\Scripts\python.exe -m pytest -rs
```

Tests that need the index, the search models or the language model are skipped
when those are missing.

## The API

| Request | Use |
|---|---|
| `POST /chat` | answer as a stream of events, ending with `{"done": true}` |
| `POST /query` | the same answer as one JSON reply |
| `GET /api/sessions/{id}/messages` | a saved chat |
| `DELETE /api/sessions/{id}` | delete a saved chat |
| `GET /health` | whether questions can be answered |

The reply also says how the question ended, in `status`: `answered`, `partial`,
`no_match`, `out_of_corpus`, `needs_clarification`, `system_error` or
`model_unavailable`. In the stream it comes with the citations, or just before
`{"error": ...}`.

The body of the two `POST` requests is `{"query": "...", "session_id": "..."}`.
A question may have up to 2000 characters and an address may ask 20 a minute.

**Follow-up questions** work only when they are short and plainly point back, such
as "is it bailable?". The earlier question is put in front, and the answer says
so. Anything else is answered on its own.

## Privacy

- Chats are saved **unencrypted** in `backend/data/legali.db`. The web page keeps
  one chat per browser tab. Set `SAVE_CHATS=false` to save nothing.
- Whoever has a session id can read and delete that chat. There are no user
  accounts, so do not put the app on a public network as it is.
- The log (`backend/logs/audit.log`) records section numbers and timings, not
  question text, unless `LOG_QUESTIONS=true`. Lines written by older versions
  still contain questions.
- With OpenRouter, questions are sent to that service.

## Fine-tuning

See [training/README.md](training/README.md).

## Known issues

- The law text is as published on 25 December 2023. Later changes are not
  included. See [backend/data/README.md](backend/data/README.md).
- POCSO and the IT Act are not in the corpus, although some evaluation
  questions expect them.
- The chosen section is sometimes wrong. No answer, and no part of the corpus,
  has been checked by a lawyer. There is no human-written evaluation set yet
  ([training/eval_data](training/eval_data/README.md)).
- The chosen section can depend on the question asked just before. For example,
  "What is the punishment for theft?" can give snatching (BNS 304) after a
  question about murder. One fix was tried and not kept. See
  [reports](reports/IMPLEMENTATION_REPORT.md).
- The `direct` and `staged` answer modes show model-written text, under a warning.
  `direct` is still the default when `ANSWER_MODE` is not set.
- After many questions, Ollama can use so much memory that answers become very
  slow or fail. `ollama stop qwen2.5:7b-instruct` frees it.

## Contributing

We welcome contributions! Please see our [Contributing Guidelines](CONTRIBUTING.md) for more details.

## Code of Conduct

Please note that this project is released with a [Code of Conduct](CODE_OF_CONDUCT.md). By participating in this project you agree to abide by its terms.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
