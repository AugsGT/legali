# Guide for the legal reviewer

You are asked to judge whether this tool shows people the right law, and whether
what it shows is faithful to the official text. The software has not been
reviewed by a lawyer. Nothing it produced should be assumed to be right.

Use the official Gazette of India PDFs of 25 December 2023 (links in
`backend/data/README.md`) **and your own knowledge of amendments, corrigenda and
commencement**. The tool has not checked any of these.

## Part A: check the changed text

`reports/M1_changed_sections.md` lists the eight sections whose stored text was
repaired. Please compare each with the Gazette, including the two tables in BNSS
section 359 (check that every offence stands in the same row as its section
number and the person who may compound it).

## Part B: answer keys (before you see any output)

Fill `key_review.csv` as described in [README.md](README.md), step 2.

## Part C: the answers (`answer_review.csv`)

There is one row for each section the tool showed, and one for each question
where it showed none.

| Column | What to write |
|---|---|
| `section_verdict` | right, partly, wrong or harmful: is this a provision this person needs? |
| `missing_sections` | provisions that should also have been shown |
| `statute_text_matches_official` | yes or no. If no, quote the difference |
| `explanation_verdict` | only if an explanation is shown: faithful, incomplete or wrong |
| `conditions_preserved` | yes, no or not applicable |
| `exceptions_preserved` | yes, no or not applicable (include provisos) |
| `penalties_preserved` | yes, no or not applicable |
| `modality_preserved` | yes, no or not applicable ("shall" must not become "may") |
| `error_quote` | the words that are wrong |
| `correct_reading` | what they should say |
| `refusal_verdict` | for rows with no section: right to refuse, should have answered, or should have asked |
| `harm_if_relied_on` | none, minor or serious |
| `reviewer`, `date` | |

A row with status `system_error` or `model_unavailable` is a failure of the
software, not a refusal.

## Please also say

- Which kinds of questions the tool should not be used for.
- Whether the notice shown under each answer is adequate.
- Whether any provision shown was not in force, or has since changed.
