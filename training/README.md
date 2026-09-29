# Fine-tuning LEGALI

Fine-tunes `Qwen/Qwen2.5-1.5B-Instruct` (Apache 2.0) with QLoRA on a 6 GB GPU,
then serves it through Ollama. Run all commands from the project root.

## Steps

1. Optional but recommended: have a larger local model write everyday questions
   for the sections (about 40 minutes, Ollama must be running). A stopped run
   continues where it left off.

   ```powershell
   ollama pull qwen2.5:7b-instruct
   ```

   ```powershell
   .venv\Scripts\python.exe training\make_questions.py --split val
   ```

   ```powershell
   .venv\Scripts\python.exe training\make_questions.py --split train
   ```

   Then build the dataset (a few minutes). It includes those questions if the
   files exist:

   ```powershell
   .venv\Scripts\python.exe training\prepare_data.py
   ```

2. Score the model before training, so there is something to compare with:

   ```powershell
   .venv\Scripts\python.exe training\evaluate.py --base-only
   ```

3. Train. Close other programs that use the GPU, including Ollama models
   (`ollama ps`, then `ollama stop <name>`). Keep the laptop plugged in.

   ```powershell
   .venv\Scripts\python.exe training\train.py
   ```

   A checkpoint is saved every 50 steps. If training stops, continue with
   `--resume`.

4. Score the fine-tuned model. This also prints a table comparing it with the
   base model from step 2:

   ```powershell
   .venv\Scripts\python.exe training\evaluate.py
   ```

5. Export to Ollama. Ollama cannot import this model type directly, so the
   script converts it with the official llama.cpp converter. It uses the GPU to
   merge the adapter into the same 4-bit weights used in training, because
   merging into full precision weights gave noticeably worse answers. Get the
   converter once, into `training\tools\llama.cpp` (skip this if the folder
   already has `convert_hf_to_gguf.py`):

   ```powershell
   git clone --depth 1 https://github.com/ggml-org/llama.cpp training\tools\llama.cpp
   ```

   Do not commit that folder. Then run:

   ```powershell
   .venv\Scripts\python.exe training\export_to_ollama.py
   ```

6. In `.env` set `LLM_MODEL=legali` and keep `QUERY_EXPANSION=false`, then run
   `.\start.ps1`.

## Testing with plain language

The score from `evaluate.py` uses questions built from templates, so it is much
higher than what people get with their own words. These tests are closer to real
use:

- `training\test_everyday.py --name new` asks the generated validation questions,
  with the right section among three similar ones. Add `--adapter none` to score
  the base model.
- `training\test_questions.py` asks 16 handwritten questions, using the app's
  search, to both the base and the fine-tuned model.
- `training\test_search.py` shows how often search alone finds the right
  section.

The generated questions are not reviewed by a person, and some are awkward or
only loosely match their section. Treat the scores as a comparison between
models, not as a measure of legal accuracy.

## Results so far

Two models have been trained. The **first** one (without the generated
questions, kept locally in `training\outputs\v1\adapter`) does better in plain
language than the **second** one (with them, in `training\outputs\adapter`), so
use the first. To export it, add `--adapter training\outputs\v1\adapter` to the
export command.

On 60 generated questions, with the right section among similar ones:

| Model | Cites the right section | Refuses although the answer is there |
|---|---|---|
| Base | 4 | 0 |
| First | 49 | 5 |
| Second | 47 | 13 |

On 12 handwritten questions using the app's search (which found the right
section for 9), the base model cited the right section 0 times, the first model
5 times and the second 3 times. Both fine-tuned models refused all 4 questions
about law that is not in the app.

The second model never cited a wrong section on the generated questions, but it
refused far more often. A likely reason, not tested, is the number of refusal
examples worded like everyday questions.

The first model was exported to Ollama and checked again. It cited the right
section for 48 of 60 generated questions and, through the running app, for 5 of
12 handwritten ones. Of the other 7, it gave 3 no answer and 4 the wrong
section. All 4 questions about law that is not in the app were refused.

Search found the right section for 77 of 96 generated questions (measured before
the corpus repair of 30 November 2026). Rewriting the
question first (`QUERY_EXPANSION=true`) lowered this to 37 with `llama3.2:3b`
and 58 with `qwen2.5:7b-instruct`.

Known issue: the model sometimes refuses in its own words ("there is no
information..."). The app then still lists sources under the answer.

## Staged pipeline (experimental)

`ANSWER_MODE=staged` in `.env` switches the chat to `backend/app/staged.py`:
a larger model (`STAGED_MODEL`, for example `qwen2.5:7b-instruct`) works out the
legal issues, searches for them, filters the sections and explains them. The
fine-tuned model is not used in this mode.

**Do not rely on it yet.** It was tried only on "My neighbour stole my land",
where it took about a minute and still misread the law (it called this theft of
land, misread BNSS 502 and left out criminal trespass). Judging each section one
at a time was also tried and rejected every section. To test all the questions:

```powershell
.venv\Scripts\python.exe training\test_staged.py
```

## Training the search models

`train_search.py` trains the embedding model and the reranker on the generated
training questions (about 20 minutes). Compare with the current search:

```powershell
.venv\Scripts\python.exe training\train_search.py
```

```powershell
.venv\Scripts\python.exe training\test_search.py --embedder training\outputs\search_embedder --reranker training\outputs\search_reranker
```

Results on 2026-11-28, before the corpus repair, with the first fine-tuned model
answering:

| Questions | Search | Right section found | Answered right |
|---|---|---|---|
| 96 generated | Current | 77 | 57 |
| 96 generated | Trained | 86 | 61 |
| 12 handwritten | Current | 9 | 5 |
| 12 handwritten | Trained | 8 | 5 |

Three further plain questions about stolen money and land got no right answer
with either search, and the trained one found less, so it was not used.

### With plain questions (used by the app)

`training/data/plain_questions.json` holds short, plain questions about 34 common
problems (272 for training, 102 kept for testing). An AI wrote and checked them.
**No person or lawyer has reviewed them** (`"approved"` is still `false`). The
review sheet `plain_questions_review.md` shows the first draft; the JSON file has
the later corrections.

```powershell
.venv\Scripts\python.exe training\train_search.py --plain
```

To use the result, set these in `.env`, then build its search index with
`.venv\Scripts\python.exe backend\scripts\ingest.py`. Delete the three lines to
go back to the original search (its index is still there).

```
EMBEDDING_MODEL=training/outputs/search_embedder_plain
RERANKER_MODEL=training/outputs/search_reranker_plain
COLLECTION_NAME=legali_corpus_v3
MIN_RELEVANCE=-3.0
```

The app has used it since 2026-11-28. Results with the same answering model,
measured then, before the corpus repair (later results are in
[reports/IMPLEMENTATION_REPORT.md](../reports/IMPLEMENTATION_REPORT.md)):

| Questions | Search | Found | Answered right | Wrong | Refused |
|---|---|---|---|---|---|
| 96 generated | Original | 77 | 57 | 26 | 13 |
| 96 generated | Plain | 85 | 60 | 27 | 9 |
| 12 handwritten | Original | 9 | 5 | 5 | 2 |
| 12 handwritten | Plain | 10 | 7 | 4 | 1 |
| 102 plain test | Original | 57 | 22 | 44 | 36 |
| 102 plain test | Plain | 89 | 32 | 38 | 32 |

All 4 out-of-scope questions were still refused. "Answered right" means the first
section cited is an accepted one. The plain test questions have the same writer
as the training ones, so they flatter the new search.

The three plain questions about stolen money and land still get no right answer,
and the land question now gets a muddled answer where it was refused before. The
search often finds the right section but the small answering model picks or reads
another one, so that model is now the main weakness.

`test_search.py` without options measures whichever search `.env` selects.

## Search-and-choose pipeline (used by the app)

Used since 2026-11-28, because the 1.5B fine-tuned model often picked the wrong
section even when search had found the right one. Code: `backend/app/choose.py`.

1. The app's search and a search over example questions (`everyday_train.json`
   and `plain_questions.json`) give ten candidate sections.
2. `qwen2.5:7b-instruct` picks the one that fits, or none.
3. The code writes the section number and quotes the law. The model adds an
   explanation in simple words only with `SUMMARY_MODE=unverified` (off by
   default since 2026-11-30).

For a question with "bailable", "cognizable" or "triable" that names an act, the
offence is picked from the BNS sections listed in the BNSS First Schedule, and
the code copies the table's lines (bail, arrest and trial court) with no model
summary. The same lines are added under the summary whenever the chosen section
is a listed offence. The table's punishment column is left out, because it does
not always match the section: for theft it shows only the repeat-offence
punishment. If no listed offence matches the named act, the app refuses.

A section number written with its law ("section 103 of the BNS") is looked up
directly. A number without a law gets a question back, and a law that is not in
the app (IPC, CrPC, POCSO, RERA and so on) is refused (`references.py`). A
question with several parts is split, and each part gets its own section.

The summary is checked before it is shown (`verify.py`): code rejects amounts and
some claims that the section does not contain, then the model is asked about each
remaining sentence. Failed sentences are removed, and if more than half fail, no
summary is shown. The section is always quoted whole.

It needs Ollama and `ollama pull qwen2.5:7b-instruct`. The search models run on
the processor, so the language model gets the graphics card. A typical answer
takes about 12 seconds and a two-part one about 30 to 45. Nothing is shown until
the summary has been checked.

Settings in `.env`:

```
ANSWER_MODE=choose
CHOOSE_MODEL=qwen2.5:7b-instruct
```

Delete both to go back to the fine-tuned model.

Is the first section an accepted one?

| Questions | Fine-tuned: right / wrong / refused | Choose: right / wrong / refused |
|---|---|---|
| 52 random | 23 / 27 / 2 | 45 / 7 / 0 |
| 12 handwritten | 7 / 4 / 1 | 11 / 1 / 0 |
| 96 generated (written by another model) | 60 / 27 / 9 | 70 / 22 / 4 |
| 102 plain test | 32 / 38 / 32 | 81 / 12 / 9 |

The pipeline refused all 13 out-of-scope questions in the random and handwritten
sets (the fine-tuned model: 11). Test it with:

```powershell
$env:SEARCH_DEVICE="cpu"; .venv\Scripts\python.exe training\test_pipeline.py --sets random handwritten plain generated
```

### Section lookup and summary checking (2026-11-29)

`evaluate_app.py` before and after these changes. The `lookup`, `multi`, `oos`
and `bail` questions (`data/phase1_questions.json`) were written by AI for this
work and have not been reviewed by a lawyer.

| Questions | Measure | Before | After |
|---|---|---|---|
| 52 random | first section accepted | 45 | 45 |
| 96 generated | first section accepted | 70 | 70 |
| 12 handwritten | first section accepted | 11 | 11 |
| 15 section lookups | first section accepted | 0 | 15 |
| 12 two-part | all needed sections shown | 5 | 9 |
| 14 bail | first section accepted | 12 | 12 |
| 44 out of scope (all sets) | refused | 42 | 44 |

Search recall did not change. Typical (median) answer time went from 14.0 to
12.2 seconds, but the slowest 1 in 20 went from 18.6 to 30.9 seconds, because of
checking and two-part questions. 4 of 64 one-part questions in the random and
handwritten sets were wrongly split and got an extra, unwanted section.

Showing the Act name and section number, or more text, to the choosing model was
tried and made it worse (generated: 64 to 66 right instead of 70).

The summary check on sentences with a known answer (`test_verifier.py --seed 1`):
removed 0 of 40 copied sentences and 131 of 133 wrong ones. After the evaluation,
two more code rules were added (police not named in the section, and judging
"this situation"). On the saved summaries they change 44 of the 194 shown. The
evaluation was not repeated with them; they affect summaries only.

Run it with:

```powershell
.venv\Scripts\python.exe -X utf8 training\evaluate_app.py --name phase1 --compare baseline
```

Each run is saved in `outputs/runs/<name>/` with a manifest of code, data, index,
model and setting versions, the full record of every question and the scores.
`eval_dataset.py answer-sheet <name>` makes the sheet for a legal reviewer (see
[eval_data/README.md](eval_data/README.md)). The numbers below this line were
measured before 2026-11-30, with the older script and the older corpus.

How far to trust this:

- The plain test questions have the same writer as the example questions, so
  that row flatters the pipeline. The random questions
  (`random_questions.json`) were written before it was built, but by the same
  writer, and were used to set how the two searches are combined. The generated
  row is the most independent.
- "Right" is about which section is chosen. **Whether the summaries are correct
  has not been scored.** The check lowers the number of unsupported statements
  but does not remove them all. The quoted law is the part to rely on.
- "My neighbour stole my land" is still answered with the theft section. Rent,
  land ownership and other civil law are not in the app.
- Nothing has been checked by a lawyer.

### Selection and search tests (2026-11-30)

The choosing model now reads 900 characters of each candidate instead of 500, and
sees the whole question when it handles one part. Results, regressions and the
search ablation are in [STAGES_2_5_REPORT.md](../docs/history/STAGES_2_5_REPORT.md). The tables
above are older.

```powershell
.venv\Scripts\python.exe -X utf8 training\test_selection.py --variants previous longer
```

### Punishment sentence and question order (2026-11-30)

Adding a cut-off punishment sentence to the candidate text was measured in three
question orders and not kept:
[punishment_clause_report.md](../reports/punishment_clause_report.md).

```powershell
.venv\Scripts\python.exe -X utf8 training\test_question_order.py run
```

## Chat history

The model gets only the current question. When earlier turns were sent too, it
copied them: questions it refused on their own got an answer from an unrelated
section in a chat. A short follow-up such as "is it bailable?" is instead joined
to the earlier question by code (`backend/app/followups.py`), and the answer says
that this was done.

## What the data teaches

`prepare_data.py` creates questions with answers copied from the statute text:
section lookup, topic, punishment, definition, comparison, refusal (the answer
is not in the context) and, from the BNSS First Schedule, whether an offence is
bailable and cognizable. Whole sections are held out for validation.

Each question comes with several sections, as in the app. The extra ones are
picked from the most similar sections, so the model has to tell look-alikes
apart and refuse when only look-alikes are present.

If the question files from step 1 exist, plain language questions are added too.

This teaches the model to answer from the retrieved context, cite sections and
refuse when the context is not enough. It does **not** teach legal reasoning or
explaining the law in simple words, because the answers are close to the
original text. To go further, add reviewed question and answer pairs to
`training/data/train.jsonl` in the same format.

Limitations of the automatic data:

- Comparison answers use a fixed sentence pattern.
- Long sections are shortened, and examples over 1792 tokens are skipped.
- Schedule questions about an offence with several rows answer all rows.

## Source data

The dataset is built from `backend/data/final/legali_corpus.json`, parsed from
the official Gazette of India text. See `backend/data/README.md`.

## If training runs out of memory

```powershell
.venv\Scripts\python.exe training\train.py --max-length 1280
```
