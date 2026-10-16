# Legal data

## Sources

Official Gazette of India, Extraordinary, Part II Section 1, 25 December 2023.
Put the PDFs in `backend/data/official/`:

| File | Law | Download |
|---|---|---|
| `bns.pdf` | Bharatiya Nyaya Sanhita (Act 45 of 2023) | https://egazette.gov.in/WriteReadData/2023/250883.pdf |
| `bnss.pdf` | Bharatiya Nagarik Suraksha Sanhita (Act 46 of 2023) | https://egazette.gov.in/WriteReadData/2023/250884.pdf |
| `bsa.pdf` | Bharatiya Sakshya Adhiniyam (Act 47 of 2023) | https://egazette.gov.in/WriteReadData/2023/250882.pdf |

## Rebuild

```powershell
.venv\Scripts\python.exe backend\app\parse_gazette.py
```

Then compare the result with the PDFs. It stops if a word is missing or added:

```powershell
.venv\Scripts\python.exe backend\app\check_corpus.py
```

`legali_skipped_lines.json` lists every line of the middle column that is not part
of a section (headings and ornaments). Read any new line before copying the file
to `backend/tests/approved_skipped_lines.json`; a test fails until they match.

```powershell
.venv\Scripts\python.exe backend\app\create_chunks.py
```

```powershell
.venv\Scripts\python.exe backend\app\finalize_chunks.py
```

```powershell
.venv\Scripts\python.exe backend\scripts\ingest.py
```

```powershell
.venv\Scripts\python.exe training\prepare_data.py
```

Update `legali_chunks.sha256` and `legali_ready.sha256` after a rebuild. Use a new
`COLLECTION_NAME` for a changed corpus, so that the old index stays as a backup.

## Verification status

Checked on 30 November 2026:

| File | SHA-256 |
|---|---|
| The three PDFs | listed in `official.sha256` |
| `legali_corpus.json` | `9369249070849772b9b7d88ae13b75a80d92c127fca164c0e9b435d8010d973b` |
| `legali_ready.json` | `2025424cdd53992c3792b687ec922aa8f782c45e85ded9e6ac2b91e24d194662` |

- Checked by program: every section number is present, and every word in the
  middle column of the PDFs is in the corpus or in a listed line. No word was
  added. No word of the First Schedule's Part I table is missing from its rows.
- Checked by eye, by the AI assistant that repaired the parser: only a few pages
  (some restored clauses and the tables in BNSS section 359).
- Not checked: punctuation; whether every word is in the right section or table
  column; a full reading of the text by a person.
- **Legal status is not verified.** This is the text as printed on 25 December
  2023. Commencement notifications, provisions not yet in force, amendments and
  corrigenda have not been checked. No lawyer has reviewed the corpus.

## Contents

- BNS: 358 sections
- BNSS: 531 sections
- BSA: 170 sections
- BNSS First Schedule, Part I: one entry for each BNS section listed

## Not included

- Changes made after 25 December 2023, including any corrigenda or amendments.
  Check these before relying on the text.
- BNSS First Schedule Part II (offences under other laws), the BNSS Second
  Schedule (forms) and the BSA Schedule (certificate).
- Sub-headings inside chapters.
- POCSO Act and IT Act.
