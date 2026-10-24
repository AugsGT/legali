# M6: comparisons and decision rule

Written on 30 November 2026, **before** any M6 comparison was run on the repaired
corpus. The ideas for E6 to E10 come from numbers measured on the old corpus
(`docs/history/SAFETY_EVAL_DESIGN.md`), so those questions are already partly "seen".

## What is compared

Same index, models and search results for every variant. Only the list of ten
candidates differs. One choosing call for the whole question
(`choose.pick`); no splitting into parts and no offence-table path.

| Name | Candidates |
|---|---|
| E1 `dense` | embedding search order |
| E2 `dense_rerank` | embedding search, reranker |
| E3 `hybrid_0.0`, `hybrid_0.1`, `hybrid_0.2` | keyword weight, no reranker |
| E4 `law_only` | the app's law search (keywords 0.2, reranker) |
| E5 `app` | production: law search and example questions |
| E6 `examples_0.5`, `_0.3`, `_0.1` | production with a smaller example weight |
| E7 `law9_ex1` | law search order, 9 places, then 1 example place |
| E8 `law8_ex2` | law search order, 8 places, then 2 example places |
| E9 `app_in_law_order` | production's candidates, ordered by law search |
| E10 `law_shuffled_1..3` | law search's ten in three random orders |

The model chooses for E2, E4, E5, E7, E8, E9 and E10. E4 and E5 are run twice.

The minimum-relevance gate (`MIN_RELEVANCE`) applies to every variant alike.

## Data

- Development: the 102 `plain_questions.json` test questions, as they are
  ("dev") and with the right section's example questions hidden ("dev unseen");
  `oos_dev_questions.json` for questions that should be refused.
- Reported only: `random` (61) and `generated` (96). They do not decide anything.

Nearly all of these questions were written by an AI, and no lawyer has reviewed
any of them.

## Decision rule

A variant is put forward as a **candidate** to replace `app` only if all hold:

1. First choice right, summed over dev and dev unseen, is higher than `app`, with
   an exact McNemar p below 0.05 on the paired questions.
2. Neither dev nor dev unseen alone is more than 2 questions worse.
3. It does not accept more of the should-refuse development questions.

**The production strategy is not changed on this evidence, whatever the result.**
A change needs the same rule on the human-written, lawyer-answered development
set (`training/eval_data`), which does not exist yet.

Summing dev and dev unseen counts each question twice, so the p value overstates
the evidence. It is a screen for what to test next, not proof.
