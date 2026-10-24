# M6: retrieval experiments

Run on 30 November 2026 on the repaired corpus (`legali_corpus_v3`). The rule in
[M6_decision_rule.md](M6_decision_rule.md) was written before the comparisons
were run. All tables are in [M6_measurements.md](M6_measurements.md).

**The production strategy was not changed.** The rule says so for any result,
until there is a human-written development set answered by a lawyer.

## Run

| Item | Value |
|---|---|
| Model choices | 4301 (11 runs of 391 questions), 0 failed |
| Second run of `law_only` and `app` | 0 of 391 choices differed, for both |
| Raw results | `training/outputs/runs/m6/` |

## The decision rule applied

"First right" is summed over dev and dev unseen (204 paired questions). `app` is
production.

| Variant | first right | p | dev (app 82) | dev unseen (app 59) | should-refuse accepted (app 0 of 30) | all three rules |
|---|---|---|---|---|---|---|
| `app` | 141 | | 82 | 59 | 0 | |
| `dense_rerank` | 160 | 0.0054 | 80 | 80 | 1 | no (rule 3) |
| `law_only` | 156 | 0.036 | 78 | 78 | 0 | no (rule 2) |
| `law9_ex1` | 159 | 0.0079 | 81 | 78 | 0 | **yes** |
| `law8_ex2` | 157 | 0.033 | 81 | 76 | 0 | **yes** |
| `app_in_law_order` | 157 | 0.017 | 80 | 77 | 0 | **yes** |
| `law_shuffled_1` to `_3` | 124 to 132 | | 62 to 66 | 62 to 66 | 1 each | no |

## What the numbers show

- **The order of the candidates matters to the model.** The same law search
  candidates in random order gave 62 to 66 first-right on dev, against 78 in
  search order. A model that read all ten equally would not show this.
- **Production's gain from example questions depends on having them.** On dev,
  `app` is highest (82). With the right section's examples hidden it falls to 59,
  while the three candidates stay at 76 to 78.
- **The three candidates win only in that hidden condition.** On dev they are 1
  or 2 questions below `app`. How often real users ask about a section without
  example questions is not known.
- On `generated` (96, reported only), `app` had 74 first right, `law9_ex1` and
  `app_in_law_order` 84, `law8_ex2` 82. On `random` (52, reported only): `app`
  45, `law9_ex1` and `app_in_law_order` 47, `law8_ex2` 48; none of those
  differences is distinguishable from chance.

## How far to trust this

- Nearly all questions were written by an AI and none was reviewed by a lawyer.
  "Right" means it matches that answer key.
- Dev and dev unseen are the same 102 questions twice, so the p values overstate
  the evidence.
- Eight variants were compared with `app`. With a correction for that
  (0.05 / 8 = 0.006), none of the three candidates passes.
- The ideas for several variants came from the old corpus's numbers on these same
  questions.
- The model chose with one call for the whole question. The app also splits some
  questions and has an offence-table path, so these counts differ a little from
  the `m4_app` run (`random`: 45 here, 44 there).
- The search step ran on the GPU; production searches on the CPU. The script
  checked that the `app` candidate lists equal what the app's own function gives
  in the same process, not on the CPU.
- Speed per variant was not measured.
- Found afterwards: the model's choice can depend on the requests before it (see
  "Open problem" in [IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md)). The
  two identical runs above used the same order, so they do not show that the
  counts hold in another order. Variants ran one after another with different
  prompts in between, so differences of a few questions may come from this.

## Next test, when the human set exists

`law9_ex1` first: highest of the three and one question below `app` on dev. Use
the same three rules on the human-written development set. Do not use the sealed
test set to choose.
