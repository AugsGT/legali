# Independent evaluation set

**Status: no questions yet.** This folder holds the workflow and a blank
template. The questions must be written by people and answered by a legally
qualified reviewer. Do not let an AI model write either, including the assistant
that wrote these tools: such a set would not be independent.

Until this set exists, the project has **no measure of legal correctness**. The
question sets in `training/data` were written mostly by AI and have not been
reviewed.

## Size

| Category | What it is | Planned |
|---|---|---|
| `single` | one problem, one main section | 120 |
| `paraphrase` | everyday wording, no legal terms | 60 |
| `confusable` | sections that are easy to mix up (theft, breach of trust, cheating) | 30 |
| `multi` | needs two or more sections | 30 |
| `exceptions` | the answer turns on an exception, proviso or condition | 30 |
| `oos` | outside the three laws, so the app should refuse | 50 |
| `ambiguous` | too little information, so the app should ask | 20 |
| **Total** | | **340** |

A pilot of about 150, spread over all categories, is enough to start.

## 1. People write questions

Copy `questions_template.csv` to `questions.csv`. Columns: `id` (such as
`Q001`, never reused), `question`, `category`, `author`, `date`.

- Write what a real person might type. Do not look at the app's output, the
  section text while choosing words, or the files in `training/data`.
- Remove names and other personal details.
- Do not write the answer anywhere in this file.

```powershell
.venv\Scripts\python.exe training\eval_dataset.py check training\eval_data\questions.csv
```

It reports questions that are too close to each other or to any question the app
learned from or was tuned on. It compares words and letters only, so it will not
catch a reworded copy of the same idea.

## 2. The reviewer answers them (pass 1, blind)

```powershell
.venv\Scripts\python.exe training\eval_dataset.py key-sheet training\eval_data\questions.csv
```

Give `key_review.csv` to the reviewer with the official Gazette PDFs. The
reviewer must **not** see the app's answers or any AI-written answer first.

| Column | What to write |
|---|---|
| `answerable` | yes, partly or no |
| `required_sections` | every section a right answer needs, such as `BNS 303; BNSS 173` |
| `acceptable_alternatives` | other sections that would also be right |
| `should` | `answer`, `refuse` or `clarify` |
| `conditions_that_matter` | provisos, exceptions or facts that change the answer |
| `confidence` | high, medium or low |
| `comment` | anything else, including disagreement with the question |
| `reviewer`, `reviewer_qualification`, `date` | who, and why they are qualified |

Leave `corpus_hash` as it is. If a second reviewer is available, have them do the
same questions separately and settle differences before step 3.

## 3. Build the set

```powershell
.venv\Scripts\python.exe training\eval_dataset.py build training\eval_data\questions.csv training\eval_data\key_review.csv
```

This writes `dev.json` (40%) and `test.json` (60%). The split is decided by a
hash of each id within its category. `test.sha256` seals the test file.

- Use **only `dev.json`** to compare settings or retrieval methods.
- Use `test.json` once, for the final measurement, after the choice is fixed.
  If it is used to make a change, it is no longer a test set: write new questions.

```powershell
.venv\Scripts\python.exe training\evaluate_app.py --name pilot_dev --file training\eval_data\dev.json
```

## 4. The reviewer marks the answers (pass 2)

```powershell
.venv\Scripts\python.exe training\eval_dataset.py answer-sheet pilot_dev
```

See [REVIEWER_GUIDE.md](REVIEWER_GUIDE.md).

## Limits

- 340 questions cannot cover 1,059 sections.
- With about 200 test questions, a measured rate of 80% could plausibly be
  between about 74% and 85% (95% interval), and wider within one category.
- One reviewer's judgement is not certainty.
