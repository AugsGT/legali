# M0: baseline and backup

Recorded on 30 November 2026, before any change of this plan.

## Backup

a local folder outside the project (not published) (about 2.0 GB)

| Item | Content |
|---|---|
| `LEGALI\` | copy of the project without `.venv`, including `.git`, `.env`, the search index and the models |
| `manifest.sha256` | 975 files, verified against the copy |
| `uncommitted.patch`, `git_status.txt` | the uncommitted work at that time |
| `versions.json` | hashes of PDFs, corpus, models, question files, source files and every prompt |
| `pip_freeze.txt`, `ollama_models.json` | installed packages and local models |
| `pytest_baseline.xml` | the test run below |

To restore the old state, copy `LEGALI\` back over the project (keeping `.venv`),
or only set `COLLECTION_NAME=legali_corpus_v2` and restore
`backend\data\final` to return to the old text and index.

## Versions

- Git: branch `main`, commit `de86b855366047b4831ffeadf12cd51cb4a05eee`. About 55
  files were uncommitted or untracked, so the commit alone does not describe the
  state. The backup does.
- Python 3.12.10, pytest 9.2.0, Ollama 0.40.19, RTX 4050 (6141 MiB).
- `qwen2.5:7b-instruct`, digest `845dbda0ea48...` (7.6B, Q4_K_M).
- PDF hashes match `backend/data/official.sha256`.

| File | SHA-256 |
|---|---|
| `legali_corpus.json` | `d4215e766755d23aec51fe68d48de0c820bb68ddea308e8bb12817550aae973e` |
| `legali_ready.json` | `af2d33eef052d7c594deda3482b41e526a2fd0f8248b975789ccf25709c314e1` |

Search index in use: `legali_corpus_v2`, 1566 chunks.

## Tests

Run in a separate copy of the project: **183 passed, 0 failed, 0 skipped**, 1
deprecation warning (LangChain), 119 s. The end-to-end tests used the local
Ollama. The `flake8` step of the CI workflow was not run (flake8 is not
installed).

## Reproducibility

The search-only comparison (`training/test_ablation.py`) was run again: top 1, 4
and 10 counts matched the earlier report. Per-question rankings were identical
except for one dev question in the `meaning+rerank` row.

## Deviations

- Ollama is 0.40.19; the earlier audit said 0.40.18.
- Model answers were not repeated at baseline. The saved run
  `training/outputs/eval/stage2.json` is used for comparison.
