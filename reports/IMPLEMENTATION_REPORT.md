# LEGALI: report on milestones M0 to M7

30 November 2026. Plan: the approved M0 to M7 of `docs/history/SAFETY_EVAL_DESIGN.md`.

## Where things stand

| Milestone | State |
|---|---|
| M0 baseline and backup | done |
| M1 corpus repair | done, with the limits listed below |
| M2 failure handling | done |
| M3 statute-first answers | done |
| M4 evaluation harness | done |
| M5 evaluation dataset | **tools and workflow only: no questions exist** |
| M6 retrieval experiments | done, on AI-written questions; production not changed |
| M7 legal review | **not done: review sheets are blank** |
| M8 and optional features | deferred |

**Legal correctness has not been measured.** No lawyer has reviewed the corpus,
a question, an answer key or an answer. Every "right" below means "matches an
answer key written mostly by an AI".

Nothing is committed or pushed. No external model service was called.

## Final tests

**259 passed, 1 failed, 0 skipped** (260 tests, 462 s), run again after the
removal of the fix described below. **The suite does not pass.** M0 had 183 passed; M1 had 198 passed.

The failure is `test_plain_punishment_question_gives_the_basic_offence` for
"What is the punishment for theft?": the app answered with BNS 304 (snatching)
instead of BNS 303 (theft). I did not change the test and did not fix the cause.

### Open problem: the chosen section depends on earlier questions

The same question, candidates, prompt, model and temperature 0 give different
choices according to what the model server answered before. Each row starts with
the model freshly loaded:

| Asked first | Theft question, explanations off | explanations on |
|---|---|---|
| nothing | 303 | 303 |
| "What is section 303 of BNS?" | 303 | 303 |
| "What is theft?" | 303 | 303 |
| "What is the punishment for murder?" | **304** | 303 |
| section 303, then murder | **304** | 303 |

- Seen with Ollama 0.40.19. The likely mechanism is that the server reuses its
  cache from the previous prompt, which changes the arithmetic slightly. That
  mechanism was not proven.
- The test passed at M1. M3 turned explanations off, which changed what the
  server answers between two choices, and in this order the choice flips. A user
  asking these two questions in a row can get snatching for theft.
- A probable reason the choice is so close: the model sees only the first 900
  characters of each section. For theft that is the definition; the punishment in
  303(2) is cut off, while the snatching text shows its punishment.
- How often this happens across questions was not measured.

**A fix was tried and not kept** ([punishment_clause_report.md](punishment_clause_report.md)).
With your approval, the punishment sentence was added to the text the model sees
for the 21 sections where it is cut off. The theft question then gave 303 in all
five sequences, and dev plus dev unseen improved by 3 to 4 of 204 in three
question orders; the whole app run on other question sets was unchanged at 169
of 201. But in every order one more should-refuse question was accepted
(a civil claim for damage by tree roots), which the rule written beforehand does
not allow. The change was removed. Turning explanations back on would hide the theft case, not fix it, and
would undo M3.

`flake8`, which the CI workflow runs, is not installed here and was not run.

## M0: baseline and backup

See [M0_baseline.md](M0_baseline.md). Backup in
a local folder outside the project (not published) (975 files verified). Tests before
any change: 183 passed, 119 s.

## M1: corpus repair

**Why:** the parser dropped statutory lines, appended headings of the next group
to sections, and mixed the columns of the tables in BNSS section 359.

**Files:** `backend/app/parse_gazette.py` (sub-heading rule, a file of every
skipped line, table handling); new `parse_table.py`, `check_corpus.py`,
`tests/test_corpus_complete.py`, `tests/approved_skipped_lines.json`; rebuilt
`backend/data/final/`; `backend/data/README.md`.

**Result:** 8 of 1347 entries changed: BNS 2, 44, 113, 356 and BNSS 2, 35, 129,
359 ([M1_changed_sections.md](M1_changed_sections.md)). The two tables in
section 359 have 37 and 13 data rows. New index `legali_corpus_v3`, 1568 chunks
equal to the chunk file, none over 384 tokens. Old collections are kept. The only
change to `.env` is `COLLECTION_NAME`.

**Tests:** the 15 corpus tests passed; full suite then 198 passed, 0 failed, 0
skipped, 438 s.

**A correction made on the way:** my first table test expected 49 rows, a figure
I had not checked. The Gazette pages show 50, and the test was corrected to that.

**Not checked:** punctuation; whether every word sits in the right section or
table column; a full human reading. Legal status (commencement, amendments,
corrigenda) is **not verified**. Part II of the First Schedule, the Second
Schedule and the BSA schedule are not in the corpus. The trained search models
learned from the old text.

### Search before and after the repair

Right section at top 1 / 5 / 10. "Same" counts can hide changed order.

| Set | Search | before | after |
|---|---|---|---|
| dev (102) | meaning + rerank | 71 / 95 / 102 | 70 / 95 / 102 |
| dev | law search (hybrid + rerank) | 64 / 95 / 99 | 63 / 95 / 101 |
| dev | with example questions | 81 / 101 / 102 | same |
| dev, examples hidden | with example questions | 3 / 80 / 98 | 4 / 78 / 98 |
| random (52) | law search | 38 / 48 / 49 | 36 / 48 / 49 |
| random | with example questions | 37 / 48 / 50 | same |
| generated (96) | with example questions | 5 / 61 / 89 | same |
| multi (12) | with example questions | 9 / 12 / 12 | 10 / 12 / 12 |
| bail (14) | meaning | 6 / 8 / 8 | 5 / 7 / 7 |

Many rankings changed order. In the meaning search 100 of 104 changed rankings
are explained by the repaired sections alone, and in the law search 61 of 147.
For the rest, my explanation is that keyword statistics shifted with the text;
that was not proven. Chunks whose text did not change have the same embeddings
(largest difference 0.0000003).

## M2: failure handling

**Why:** a model or parsing failure could appear to the user as "no law found".

**Files:** new `status.py`; `references.py`, `choose.py`, `staged.py`, `rag.py`,
`api.py`, `training/test_selection.py`; new `tests/test_failures.py`.

**Behaviour:** each question ends as `answered`, `partial`, `no_match`,
`out_of_corpus`, `needs_clarification`, `system_error` or `model_unavailable`.
An unusable model reply is asked for once more and then reported as an error.
Parts that could not be checked are listed.

**Not done:** when the model is unavailable, the found sections are not shown.
When the model says nothing fits, the app cannot tell "outside the law" from "no
match"; `out_of_corpus` comes only from rules in the code.

## M3: statute-first answers

**Why:** a generated explanation could weaken or omit a condition.

**Files:** `choose.py`, `rag.py`, `streamlit_app.py`, `frontend/pages/index.html`,
`.env.example`; `tests/test_phase1.py` and `test_phase3.py` now ask for
explanations explicitly (their assertions are unchanged); new
`tests/test_statute_first.py`.

**Behaviour:** heading, table lines, then the whole section text. Explanations
are off unless `SUMMARY_MODE=unverified`. The notice states the coverage and the
check date. The new test quotes all 1,059 sections whole without a model.

**Browser check:** a theft question showed the table, the whole section and the
notice; section 359's rows displayed; an IPC question returned `out_of_corpus`.
The results heading was renamed to "Law found by search" after that check. The
served page contains the new heading and not the old one, with no console errors;
it was not looked at with results on screen.

**Limits:** `direct` is still the default when `ANSWER_MODE` is unset, and
`direct` and `staged` show model text under a warning. The text keeps its stored
layout (no added line breaks). Related sections are listed by name only.

## M4: evaluation harness

**Why:** the old script searched a second time to guess what the app had seen.

**Files:** new `training/tracer.py`, `training/manifest.py`,
`tests/test_evaluation.py`; rewritten `training/evaluate_app.py`.

**Behaviour:** runs the app's own answer function and records each search, score,
candidate list, prompt and reply. Each run has a manifest of versions, is never
overwritten, and the sealed test set needs `--final`.

### Run `m4_app` (245 questions, current app)

| Measure | Result |
|---|---|
| Law search, right section at top 1 / 5 / 10 (172) | 123 / 159 / 162, MRR 0.80 |
| Candidate list, top 1 / 5 / 10 (186) | 73 / 147 / 177, MRR 0.54 |
| First choice right when a right section was shown | 154 of 177 |
| End to end, first choice right | 169 of 201 answerable |
| A right section listed | 184 of 201 |
| Wrongly refused | 3 |
| Should refuse: refused / accepted | 42 / 2 of 44 |
| Several sections needed: all shown / all chosen | 12 / 10 of 12 |
| Model calls: raised / not JSON / system errors | 0 / 0 / 0 of 318 |
| Time per question, mean / 95th percentile | 7.1 s / 19.5 s (machine partly busy) |

**Reproducibility, only in the same order:** the `random`, `handwritten`,
`multi` and `bail` sets were run again in the same order: 0 questions differed.
A different order can change choices (see the open problem above), so these
counts are exact only for this order.

### Against the saved run on the old corpus

That run also generated summaries.

| | before | after |
|---|---|---|
| First choice right (201) | 171 | 169 |
| A right section listed | 185 | 184 |
| Wrongly refused | 3 | 3 |
| Should-refuse questions refused (44) | 42 | 42 |

Two questions became worse: "a man grabbed a woman's clothes in public to
humiliate her" and "What happens to a person who kills someone on purpose?".

30 questions changed their chosen sections:

| Candidate list compared with the old run | questions | involving a repaired section |
|---|---|---|
| other sections | 11 | 9 |
| same sections, other order | 4 | 3 |
| question split into parts (not compared) | 4 | 2 |
| same sections, same order | 11 | 1 |

10 questions had the same candidates in the same order, none of them repaired,
and still chose differently. In all 10 the first choice was the same and only
later choices differed. The likely cause is the dependence on earlier requests
described above (the old run made summary calls in between), though these 10 were
not tested one by one. So this before and after comparison mixes the repair with
that effect.

## M5: evaluation dataset

**Files:** `training/eval_dataset.py`, `training/eval_data/` (workflow, blank
template, reviewer guide), `tests/test_eval_dataset.py`.

**No question was written.** They must come from people and be answered by a
qualified reviewer; anything I wrote would not be independent. Plan: 340
questions, pilot of about 150.

## M6: retrieval experiments

See [M6_report.md](M6_report.md). Three variants pass the rule written
beforehand (`law9_ex1`, `law8_ex2`, `app_in_law_order`), all because they do
better when the right section has no example questions. With those examples
present, production is 1 to 2 questions ahead. None passes after correcting for
the number of variants. Production is unchanged.

## M7: legal review

[M7_review_pack](M7_review_pack/README.md) holds a key sheet for 102 questions
and an answer sheet with 455 rows for 245 questions. **All verdict columns are
blank.**

## What needs a person

0. The theft problem under "Final tests" stays a documented known issue (your
   decision, 30 November 2026). Its test is unchanged and still fails. Another
   attempt needs a new rule written first.
1. A qualified reviewer: the eight repaired sections, then the review pack.
2. People to write the pilot questions
   ([eval_data/README.md](../training/eval_data/README.md)).
3. Someone to check commencement notifications, amendments and corrigenda.
4. Your decision on committing. About 55 files were already uncommitted before
   this work.

## Departures from the plan

- You told me to finish everything, so I did not pause between milestones. The
  M1 proposal was therefore not reviewed by you before the corpus changed.
- M5 and M7 stop at what can honestly be prepared without people.
- The M6 search step used the GPU.
