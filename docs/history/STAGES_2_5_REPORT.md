# Stages 2 to 5: results

Date: 2026-11-30. Stage 1 is in [STAGE1_REPORT.md](STAGE1_REPORT.md).

Who judged what:

- **Automated**: tests, pass/fail, which sections were chosen, timings.
- **AI review**: remarks about whether a summary states the law correctly.
- **Lawyer review**: none. The questions and the accepted sections were written by AI.
  A "correct" section below means "matches the AI-written answer key".

Nothing is committed or pushed. **Restart the app** to get the changes.

## Summary

| Stage | Outcome |
|---|---|
| 2 Section selection | Small gain: first section accepted 163 to 171 of 201. Two more questions answered that should be refused. |
| 3 Retrieval | No app change. The truncation, chunking and BM25 problems no longer show up. Ablation done. |
| 4 Reliability | Live checks 10 of 10 passed. |
| 5 Reproducibility | Fresh copy sets up, ingests and passes its tests. **Docker image not built.** |

Final checks: all 183 tests pass here with none skipped, the CI lint check reports 0
errors, and `docker compose config` is valid.

Much of the work asked for in Stages 3 to 5 was already done in the earlier
fix-plan phases. In these stages it was checked, not built again.

## Stage 2: section selection

### What changed

1. The choosing model now reads 900 characters of each candidate, not 500.
2. For a two-part question, each part is searched alone, but the model also sees the
   whole question. Each part's section is explained first.
3. If the model gets stuck repeating itself on that longer prompt, the part is asked
   again without the whole question. This happened once in testing.

The choosing prompt, the model and the search are unchanged. The longest prompt is
about 3,254 tokens, inside the 4,096 limit.

### What was investigated

- **Enough information to tell sections apart?** More text helped.
- **Act name and section number?** Helped when example questions pointed to the right
  section and hurt when they did not, so they were left out.
- **Ambiguous prompt?** Extra rules helped on some questions and caused a regression
  (below).
- **Multiple sections?** The whole-question pick used to come first and crowd out the
  parts. Fixed by change 2.

### Comparison on development questions

102 answerable and 30 to refuse. "Unseen" removes the example questions for the
right section, which is closer to a question nobody anticipated.

| Variant | First correct | Listed | Refused | First, unseen | Listed, unseen | 20 plain punishment questions |
|---|---|---|---|---|---|---|
| previous | 81 | 86 | 29 | 55 | 76 | 15 |
| Act name and number | 84 | 92 | 30 | 52 | 70 | 14 |
| **900 characters (chosen)** | 83 | 90 | 30 | 59 | 78 | **16** |
| start and end of section | 80 | 87 | 29 | | | |
| extra prompt rules | 84 | 89 | 29 | 55 | 76 | 14 |
| second look | 79 | 86 | 29 | | | |
| second look, 2 extra | 83 | 87 | 29 | | | |
| 900 characters and rules | 87 | 92 | 30 | 61 | 74 | 11 |
| name and rules | 80 | | | 52 | | |
| name and 900 characters | 81 | | | 54 | | 12 |
| all three | 79 | | | 51 | | |

### A change that was rejected

"900 characters and rules" scored best on the 102 questions and was applied first.
Trying the app in the browser showed that "What is the punishment for theft?" now
answered with snatching (BNS 304). On 20 plain punishment questions it got 11 right
against 15 before. The rules were removed and everything was measured again. An
end-to-end test now covers theft and cheating.

**How steady these numbers are:** a rerun of the 20 questions repeated 15 and 16
exactly, but gave 9 instead of 11 for the rejected variant, with the same candidates
and temperature 0. Treat differences of one or two questions as noise.

### Two-part questions (15 development questions)

| | First correct | All parts listed | All parts explained | Unwanted sections |
|---|---|---|---|---|
| before | 13 | 10 | 9 | 7 |
| after | 13 | 13 | 13 | 2 |

### Held-out evaluation (before and after)

Before is the saved Phase 2 run, which is also older than the Stage 1 changes, so the
difference covers Stages 1 and 2 together. These questions were run twice in Stage 2:
the rejected version got 168 of 201.

| Questions | Measure | Before | After |
|---|---|---|---|
| 52 random | first section accepted | 43 | 45 |
| 96 generated | first section accepted | 72 | 74 |
| 12 handwritten | first section accepted | 12 | 12 |
| 15 section lookups | first section accepted | 15 | 15 |
| 12 two-part | first section accepted | 9 | 12 |
| 12 two-part | all required sections listed | 9 | 10 |
| 14 bail | first section accepted | 12 | 13 |
| **201 answerable** | **first section accepted** | **163** | **171** |
| 201 answerable | accepted section listed | 183 | 185 |
| 201 answerable | wrongly refused | 3 | 3 |
| 44 to refuse | **refused correctly** | **44** | **42** |

Without the lookups, which need no model choice: 148 to 156 of 186.

**Got worse.** Now answered although they should be refused:

- "My landlord will not return my security deposit under our rent agreement": BNS 316
- "Who inherits property when there is no will?": BSA 103

Newly wrong first section: crowd damaging shops (BNS 324), warrant for a fine in
another state (BNSS 461), attachment and forfeiture (BNSS 107), search for a person
in a friend's house (BNSS 100), force to protect a neighbour's property (BNS 41),
medical expert's deposition (BSA 39).

Answer times are left out: the computer was short of memory during these runs.

### Stage 1 tests, run again

45 of 47 (44 after Stage 1), summary checker 18 of 18. Still failing:

- Robbery and police detention: picks BNS 311 instead of BNS 309.
- Online cheating and electronic records: picks BNSS 202 first, misses BNS 318.

### Summaries are still not reliable (AI review)

| Section | Problem |
|---|---|
| BNS 331 | says ten years for night house-breaking to commit theft; the law says fourteen |
| BSA 63 | says "may submit" where the law says "shall" |
| BNSS 396 | an unconditional "Yes" |
| BNS 101 | drops conditions |
| BNS 356 | leaves out community service |
| BNS 304 | "may also be fined" |

Not every final summary was reread. The checker removed 30 sentences against 92
before and withheld 3 summaries against 10. That shows it rejects less, **not** that
summaries are more correct. The quoted law is the part to rely on.

## Stage 3: retrieval

### The five suspected problems

| Problem | Now |
|---|---|
| Chunks too long for the search model | 0 of 1,566 (longest is 384 tokens, the limit) |
| Chunks too long for the reranker | 0 over 512 with a 24-token question (longest 407). A question over about 120 tokens could cut the end of a long chunk |
| Chunks splitting clauses or references | fixed in an earlier phase, with tests |
| BM25 case and punctuation | fixed in an earlier phase, with tests |
| Example questions hurting unseen questions | confirmed, see below |

### Ablation: right section in the top 1 / 4 / 10

| Method | 102 dev | 52 random | 96 generated | 12 handwritten | 12 two-part | 14 bail |
|---|---|---|---|---|---|---|
| meaning only (dense) | 64/88/102 | 37/49/49 | 71/85/89 | 8/10/12 | 10/11/12 | 6/8/8 |
| keywords only (BM25) | 9/19/26 | 10/20/26 | 41/61/67 | 0/2/3 | 4/8/10 | 7/9/10 |
| hybrid | 48/82/102 | 29/47/49 | 63/82/89 | 7/9/12 | 9/12/12 | 7/11/11 |
| meaning and reranker | 71/93/102 | 42/48/49 | 70/86/89 | 9/11/12 | 9/12/12 | 8/8/8 |
| meaning, reranker score only | 55/87/101 | 34/47/49 | 67/83/89 | 8/11/12 | 9/11/12 | 7/8/8 |
| hybrid and reranker | 64/95/99 | 38/48/49 | 70/84/89 | 7/10/12 | 10/12/12 | 9/11/11 |
| hybrid, reranker score only | 52/87/97 | 34/45/48 | 67/84/89 | 8/11/12 | 9/11/12 | 8/11/11 |
| with example questions (the app) | 81/100/102 | 37/46/50 | 5/47/89 | 10/12/12 | 9/12/12 | 6/12/13 |
| the same, unseen | 3/60/98 | | | | | |

- Hybrid is **not** always better: without the reranker, meaning search alone beats
  hybrid on top 1 almost everywhere.
- Example questions help where they cover the right section and hurt badly where they
  do not (generated top 1: 5, against 70 without them). Only 3 of 96 generated
  questions have examples for their section; 891 of 1,059 sections have some.

### Effect on the final pick (decision left open)

First correct on the 102 development questions. These runs used the prompt that was
later rejected, so compare them only with each other.

| How candidates are built | Examples available | Unseen |
|---|---|---|
| combined (the app) | 87 | 61 |
| law search only | 79 | 79 |
| law search first | 81 | 77 |
| without BM25 | 83 | 58 |

No option wins both columns, so the app is unchanged. Real questions fall somewhere
between the two. Choosing needs questions written by real users.

## Stage 4: application reliability

Checked against a running server, 10 of 10 passed: health, streaming, saving the
chat, `/query` matching `/chat`, follow-up questions, sessions kept apart, bad
session ids and over-long questions rejected, health answering during a question
(median 0.12 s, slowest 0.36 s), and deleting a chat.

| Item | Result |
|---|---|
| Search model loading | built once, not per request |
| Browser page | answered, and restored the chat after reload |
| Language model down | health 503, clear errors, nothing saved |
| Model timeout (1 second) | clear errors |
| Streamlit | answered a section question with citations |

Limits:

- With the model down, a section lookup still quotes the law, but says the summary
  "could not be checked", which is slightly misleading.
- The pick made on a whole question could still hit the model's repetition limit and
  return an error.
- "Which court tries a murder case?" uses ordinary search and answers with BNSS 206.

### Ollama memory growth

After many questions Ollama's model process grew to about 13.8 GB. The computer then
swapped, answers became very slow, and one request failed. This command frees it:

```powershell
ollama stop qwen2.5:7b-instruct
```

Ollama's log shows a prompt cache of up to 8 GB that can be turned off. Setting the
environment variable `LLAMA_ARG_CACHE_RAM=0` and restarting Ollama may prevent the
growth. This is **untested**, and your Ollama settings were not changed.

## Stage 5: reproducibility

On a fresh copy of the files:

| Step | Result |
|---|---|
| `setup.ps1` | finished in 187 seconds |
| Ingestion | 1,566 chunks |
| Setup check | all OK except the OpenRouter key, left empty on purpose |
| Tests | 177 passed, 6 skipped (5 no key, 1 needs another answer mode) |
| Ingestion killed halfway | old index intact; the next run succeeded |
| CI and Dockerfile | both Python 3.12 |

The fresh copy did not include the trained search models, which are not in git, so
the measured results need training first (see [README.md](../../README.md)).

### Docker: not verified

Docker Desktop crashed while starting. It could not remove a leftover socket file,
`%LOCALAPPDATA%\Docker\run\dockerInference` (dated 17 November). This is a problem
with Docker on this computer, not with LEGALI, and nothing was deleted or reset.
Restart the computer and open Docker Desktop, then:

```powershell
docker compose up --build
```

Do not choose "Reset to factory defaults" unless you accept losing your Docker images
and volumes. The CI workflow also builds the image, once the changes are pushed.

## Also fixed in this session

`training/test_selection.py` had broken line breaks inside its text and did not run,
which would have failed CI. It is repaired and was rerun.

## Decisions for you

1. **Summaries**: they are sometimes wrong. Showing only the quoted law is the safer
   choice until someone who knows the law has reviewed them.
2. **Example questions**: keep them, or build candidates from the law search only
   (see the table above).
3. **Ollama cache**: try `LLAMA_ARG_CACHE_RAM=0`.
4. **Legal review**: `training/outputs/eval/stage2_review.csv` is ready for someone
   who knows the law to mark.

## Files

- Selection runs: `training/outputs/selection/`
- Ablation: `training/outputs/search_eval/ablation.json`
- Evaluation: `training/outputs/eval/phase2.json` (before), `stage2.json` (after)
- Stage 1 tests: `training/outputs/stage1/stage2.md`
- Scripts: `training/test_selection.py`, `test_selection_multi.py`, `test_ablation.py`
