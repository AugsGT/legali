# Legal review pack

**No legal review has been done.** The files here are blank sheets and output for
a qualified person. Until they are filled in, nothing about LEGALI may be
described as legally checked or accurate.

| Order | File | Task |
|---|---|---|
| 1 | `../M1_changed_sections.md` | compare the eight repaired sections with the Gazette |
| 2 | `1_dev_key_review.csv` | for 102 questions, say which sections a right answer needs. Do this **before** opening file 3 |
| 3 | `2_answer_review.csv` | mark what the app showed: 245 questions, 455 rows |

[REVIEWER_GUIDE.md](REVIEWER_GUIDE.md) explains the columns.

## What these questions are

They were written mostly by an AI model, during development, and the app was
partly built and tuned on them. Use this review to find errors. Do not quote any
share of right answers from it as the app's accuracy. For that, use the
human-written set described in `training/eval_data/README.md`.

The `question_id` in file 3 is the set name and position (such as `random-7`) and
does not match the `DEV` numbers of file 2.

## Where the answers came from

Run `m4_app` (`training/outputs/runs/m4_app/`): repaired corpus, model-written
explanations off. `manifest.json` there records the versions and
`results.json` every search, prompt and reply.

## Please keep

Make a copy before editing, fill in your name and qualification on each row, and
send the filled files back unchanged in layout.
