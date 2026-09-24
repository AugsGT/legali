# LEGALI: answer safety, retrieval evaluation and legal validation

Design report for approval. Date: 2026-11-30.

**Nothing was changed.** This file is the only addition to the project. All checks
were read-only: saved evaluation files, the corpus, the three official PDFs, and
an offline re-ranking with the example-question model. No language model was run,
the search index was not opened, and the tests were not rerun.

Labels used below:

| Label | Meaning |
|---|---|
| **[E]** | Evidence from the code, a saved result, or a check made for this report |
| **[I]** | My technical inference |
| **[P]** | Proposed change |
| **[T]** | Still needs testing or human validation |

Nobody with legal training has reviewed any of this, including my reading of the
statute text. "Correct" means "matches an AI-written answer key" unless stated.

---

## 1. Executive assessment

| # | Finding | Severity |
|---|---|---|
| 1 | **The quoted law is not complete.** The PDF parser deletes some statutory lines. At least 8 lines are missing from 5 sections, including BNSS 35 (arrest without warrant) and BNS 113 (terrorist act). It also appends stray headings to BNS 356 and BNS 44. | Critical, new |
| 2 | Summaries change the law in ways the checker cannot detect by design: it tests sentences one at a time and never tests for omissions. | Critical |
| 3 | An unreadable reply from the model is shown to the user as "the legal material does not contain information". | High, new |
| 4 | Example-question ordering collapses search top-1 for sections without examples. This is a fixed property of the score formula. Which sections appear and what order they appear in can be controlled separately. | High |
| 5 | The evaluation cannot support a legal accuracy claim: AI-written keys, test sets reused during tuning, a review sheet without the answer key or the refusals, and a recall figure measured on a different candidate list from the one the model saw. | High |

Recommended direction, in order:

1. Repair the corpus and add a completeness test.
2. Show the statute first and complete. Turn generated summaries **off** by default.
3. Separate "no section found" from "the system failed".
4. Fix the evaluation harness, then build a question set written by people.
5. Decide the example-question ordering on that set.
6. Obtain legal review before making any claim.

The first three need no new model, database, API or hardware.

---

## 2. Verified current architecture

### 2.1 Answer path (`ANSWER_MODE=choose`)

| Step | What the code does | Where |
|---|---|---|
| 1 | Section numbers named in the question are looked up; other laws are refused | `references.py:79` |
| 2 | Dense search (15 chunks) and BM25 (15 chunks), weighted rank fusion 0.8 / 0.2 | `retrieval.py:86-97` |
| 3 | Reranker. Final order = rank fusion of reranker position and search position, equal weight | `retrieval.py:54-66` |
| 4 | At most 2 offence-table chunks kept; best score below `MIN_RELEVANCE` (-3.0) refuses | `rag.py:273`, `choose.py:240` |
| 5 | Chunks reduced to unique sections; table entries dropped | `choose.py:234-249` |
| 6 | Example search (base BGE, CPU, 1,155 questions for 891 sections), top 30 sections | `choose.py:199-231` |
| 7 | `combine`: law `1/(10+rank)` plus examples `0.7/(10+rank)`; 10 candidates, law's first 9 always kept | `choose.py:252-278` |
| 8 | Qwen2.5 7B picks one plus up to 2 others, reading the first 900 characters of each | `choose.py:349-375` |
| 9 | Multi-part questions are split and picked per part (up to 3) | `choose.py:432-474` |
| 10 | Per section: heading, **summary**, table lines, **then** the whole statute text | `choose.py:514-552` |
| 11 | Summary: up to 250 tokens, "at most 120 words"; checked by regex rules, then one model call per sentence | `choose.py:498`, `verify.py` |

The statute shown comes from `legali_corpus.json` (whole section). Chunks are used
only for search.

### 2.2 Where the reports differ from the code

- `ARCHITECTURE_AUDIT.md` predates summary checking and several fixes. Its own
  header says so. Do not use its line numbers.
- Stage reports say "the quoted law is the part to rely on". Finding 1 shows this
  needs a repair first.
- Stage 1's "word runs in the PDF 98-100%" checks that quoted words exist in the
  PDF. It cannot detect words that are **missing** from the quote.

---

## 3. Root causes

### 3.1 Missing statute text (new)

**[E]** `parse_gazette.py:156-158` skips every centred line, assuming it is an
italic sub-heading, unless it starts with "Illustration" or "Explanation". It does
not check for italics. Short or indented statutory lines are also centred.

**[E]** Lines in the PDF body that are absent from the stored section:

| Section | PDF page | Missing line |
|---|---|---|
| BNS 2 | 5 | `clause (45) of section 2 of the Companies Act, 2013.` |
| BNS 113 | 37 | `(i) death of, or injury to, any person or persons; or` |
| BNS 113 | 37 | `(ii) loss of, or damage to, or destruction of, property; or` |
| BNSS 2 | 2 | `(i) in relation to any State, the High Court for that State;` |
| BNSS 35 | 13 | `(b) for proper investigation of the offence; or` |
| BNSS 129 | 38 | `(a) the Drugs and Cosmetics Act, 1940;` |
| BNSS 129 | 38 | `(d) the Essential Commodities Act, 1955;` |
| BNSS 129 | 38 | `(e) the Protection of Civil Rights Act, 1955;` |

The stored BNSS 35 text goes from clause (a) straight to clause (c).

**[E]** The heading "Of breach of contract to attend on and supply wants of
helpless person" is at the end of BNS 356. BNS 44 ends with "of abetment".

**[I]** The same text is in the chunks, so search, selection, summaries and
training data all used it.

**[T]** "At least 8" is a floor. The check compared whole lines, so it misses a
dropped line whose words occur elsewhere, text outside the body column, and text
smaller than 9 point. The First Schedule table was not checked.

### 3.2 Summary failures

| Case | Observed | Mechanism | Evidence |
|---|---|---|---|
| BNS 331 | Night + theft shown as up to **ten** years; sub-section (4) says fourteen | Model joined the base sentence of sub-section (2) with the theft extension of sub-section (3). Each sentence is close to some part of the law; together they are false | Saved Stage 1 output |
| BNS 101 | Exceptions reduced to one loose sentence each; no provisos | 6,420 characters into 120 words | Saved Stage 1 output |
| BNS 356 | "two years, fine, or both"; community service missing | Omission. Nothing checks completeness | Saved Stage 1 output |
| BNS 304 | "may also be fined"; law says "shall also be liable to fine" | Modal change. No rule compares modal words | Saved Stage 1 output |
| BNSS 396 | Opens "Yes, the victim's family can get compensation" | Applies the law to the reader. The prompt forbids it; no rule catches it | Saved Stage 1 output |
| BSA 63 | "may submit"; law says "shall be submitted" | Modal change | Stage 1 report. The saved Stage 2 outputs say "must", so it varies with the question |

**[E]** I ran the code rules (`verify.rule_problem`) on short statements modelled
on these errors: "ten years" for BNS 331, "may submit" for BSA 63, "Yes, the
family can get compensation", the BNS 356 punishment without community service,
and "may also be fined". **All pass.**

Why:

- `verify.py:98-104` accepts a number found **anywhere** in the section. "10 years"
  is in BNS 331, in other sub-sections.
- Every check removes bad sentences. None asks what is missing.
- Removing a sentence can itself remove a condition. **[E]** 22 of 196 Stage 2
  summaries were shown with at least one sentence removed. The user is not told.
- `verify.py:156` drops a cut-off last sentence without recording it.
- The second check asks the same model that wrote the sentence. Its errors are
  likely to be correlated **[I]**. It removed 131 of 133 synthetic errors but
  passes the real ones, so the synthetic figure does not predict real behaviour.

**[E]** A crude keyword screen of shown Stage 2 summaries: of 62 whose section has
a proviso, 39 contain no word such as "provided", "unless", "except", "however" or
"but"; of 17 whose section mentions "except", 14 contain no "except" or "unless".
This is **not** an error count. It shows where a reviewer should look first.

### 3.3 Failure handling

- **[E]** `ask_json` returns `{}` for invalid JSON (`choose.py:333-336`). `pick`
  then treats a missing `best` as "nothing fits" (`choose.py:361-363`). An
  out-of-range number does the same. The user gets the out-of-corpus refusal.
  **[T]** How often this happens is not recorded.
- **[E]** With the model down, a searched question gets an error and no law; a
  section lookup quotes the law but says the summary "could not be checked".
- **[E]** `shorten` limits the summary and check to 9,000 characters. Only BNS 2
  (12,594) is longer. 365 of 1,059 sections exceed the 900 characters the
  choosing model reads; in 34 the first proviso starts after that point.
- **[E]** "Also look at" lists related sections by title only. Citation cards show
  no text.
- **[E]** 325 of 1,059 sections refer to another "section N". Nothing follows or
  flags these. The BSA Schedule (the certificate for BSA 63) is not in the corpus.

### 3.4 Where ranking deteriorates

Saved ablation, top-1 / top-5 / top-10 / MRR. Recomputed from `ablation.json`.

| Method | 102 dev | 52 random | 96 generated |
|---|---|---|---|
| Dense | 64/92/102/.751 | 37/49/49/.811 | 71/85/89/.805 |
| BM25 | 9/21/26/.136 | 10/20/26/.287 | 41/62/67/.522 |
| Hybrid | 48/91/102/.644 | 29/48/49/.713 | 63/84/89/.754 |
| Dense + reranker | 71/95/102/.794 | 42/48/49/.865 | 70/86/89/.805 |
| Hybrid + reranker | 64/95/99/.760 | 38/48/49/.816 | 70/88/89/.800 |
| App with examples | 81/101/102/.876 | 37/48/50/.795 | 5/61/89/.266 |

**Stage A, hybrid fusion.** **[E]** With weights 0.8 / 0.2 and constant 60, the
dense first result that BM25 misses scores 0.01311. A chunk at dense rank 10 and
BM25 rank 1 scores 0.01471. **[I]** Almost any chunk found by both searches beats
the dense winner, and BM25 is weak on everyday wording. This explains dev top-1
falling from 64 to 48. The reranker recovers most of it. BM25 still helps recall
on bail questions (top-10: 11 against 8), so removing it is not justified yet.

**Stage B, example fusion.** **[E]** The law search's first result scores at most
0.100 if it has no examples. A section at law rank 5 and example rank 5 (counting
from 0) scores 0.113. So a covered section in the middle of both lists outranks an
uncovered section that law search put first. **[E]** On the generated set, 94 of
96 first-place results are sections with examples.

Important context:

- **[E]** 93 of the 96 generated questions were **built** to have no examples for
  their section (held-out split). This set measures the worst case.
- **[E]** 891 of 1,059 sections have examples. The 168 without include those 93.
  Eleven accepted sections in the random set have none.
- **[I]** Real behaviour depends on how often real questions resemble the
  examples. That is unknown.

**Stage C, final selection** (Stage 2 run, 186 questions that need a model):

| Set | Answerable | Accepted section among candidates | Accepted section first |
|---|---|---|---|
| Random | 52 | 50 | 45 |
| Generated | 96 | 89 | 74 |
| Handwritten | 12 | 12 | 12 |
| Two-part | 12 | 12 | 12 |
| Bail | 14 | 13 | 13 |
| Total | 186 | 176 | 156 |

**[I]** On the generated set, 15 of 22 errors are selection errors and 7 are
retrieval errors. **[E]** These candidate figures are approximate:
`evaluate_app.py:85-87` runs the search a second time, without `MIN_RELEVANCE`,
without the table path and without question parts. One bail question is counted
correct although its accepted section is not in the recorded list.

**[E]** Several generated "errors" look like weak keys or vague questions, for
example "What should the police do if they arrest someone?" (key BNSS 46, chosen
BNSS 36) and "Can the police seize or attach my property during an
investigation?" (key BNSS 117, chosen BNSS 107). **[T]** A legal reviewer must
decide.

### 3.5 New offline experiment: membership against order

I re-ranked the saved law results with the example model. The rebuilt app ranking
matched the saved one for every question except one. Search only, no language
model. Top-1 / top-10 of the candidate list:

| Candidate rule | Dev | Dev unseen | Random | Generated | Bail |
|---|---|---|---|---|---|
| Law only | 64/99 | 64/99 | 38/49 | 70/89 | 9/11 |
| App (weight 0.7) | 81/102 | 3/98 | 37/50 | 5/89 | 6/13 |
| Weight 0.3 | 74/102 | 15/98 | 37/49 | 18/89 | 6/13 |
| Weight 0.1 | 69/102 | 58/99 | 38/49 | 67/89 | 9/13 |
| App's candidates, law order | 64/102 | 64/98 | 38/50 | 70/89 | 9/13 |
| Law 8 + 2 from examples | 64/101 | 64/97 | 38/51 | 70/89 | 9/13 |

**[E]** Lowering the weight trades one column for another until about 0.1, where
examples matter very little. Keeping law order and using examples only to **add**
candidates keeps law top-1 and most of the extra top-10 hits.

**But search top-1 is not the final result.** **[E]** The language model is
sensitive to order. Saved selection runs on 102 dev questions (rejected prompt,
compare only with each other):

| Candidates | Examples cover the section | Examples removed |
|---|---|---|
| App (combined) | 87 | 61 |
| Law first | 81 | 77 |
| Law only | 79 | 79 |

**[I]** If a share *p* of real questions behaves like the covered column, combined
beats law first only when `87p + 61(1-p) > 81p + 77(1-p)`, that is *p* above about
0.73. The covered questions were written by the same author as the examples, so
that column is flattering. Differences of one or two questions are noise.

**[T]** "Law 8 + 2" has not been run through the language model.

---

## 4. Proposed safety architecture

### 4.1 Principle

The **code** supplies everything that states the law. The **model** only chooses
which stored text to show. Generated prose is optional, separate and off by
default.

### 4.2 Options compared

| Option | Prevents wrong statements of law? | Cost | Verdict |
|---|---|---|---|
| A. Statute only, no summary | Yes for wording. Wrong **selection** remains | Less code, fewer model calls | **Recommended default** |
| B. Statute plus "key parts": model returns unit ids, code quotes them | Yes for wording; can highlight the wrong unit. Full text still shown | One model call, a unit splitter | Optional, after A |
| C. Explanations written once per section, approved by a reviewer, stored in SQLite | As good as the review | Reviewer time | Best route to plain language |
| D. Live summary, labelled "unverified", shown on request | **No** | Current cost | Only if you require it |
| E. Live summary with claim-to-source mapping | **No.** Catches some wrong numbers; misses combinations and omissions | Moderate | Not recommended |
| F. Another model verification call | **No** | More latency and memory | Not recommended |

Why E fails on BNS 331: the faulty draft's sentence "If the offence intended to be
committed is theft, the term may be extended to ten years" is literally in
sub-section (3). It is wrong only because the sentence before it set a night-time
context. A sentence-level source map would pass it.

**Complete text or extracts as model input?** Neither guarantees correctness.
Complete text risks combining parts (BNS 331). Extracts risk losing the
exception or definition that controls the extract. This is why the full section
must always be what the user reads.

### 4.3 What can and cannot be enforced

| Safeguard | Reliable? |
|---|---|
| Section number and Act written by code | Yes (already done) |
| Statute text copied byte for byte from the corpus | Yes, once the corpus passes the completeness test |
| Full section always shown, never shortened | Yes |
| Splitting at `(1)`, `(a)`, "Provided", "Explanation", "Exception" for layout, with a test that the joined units equal the original | Yes for text preservation; the labels may be imperfect |
| List cross-references found in the text | Mostly; wording such as "the preceding section" is missed |
| Distinct status for system failure | Yes |
| Reject summaries that start "Yes", "No" or address the reader | Yes for those forms only |
| Require the same numbers and penalty words | Partly. Not meaning |
| Detect a dropped condition or exception in free prose | **No** |
| Detect that the chosen section is wrong | **No** |
| Detect that the law needed is outside the corpus | **No.** Named other laws are caught; unnamed ones depend on the model |

### 4.4 **[P]** Changes

1. Order per section: heading, notice, statute, offence table, then any
   explanation. Send the statute **before** calling the model again.
2. Setting `SUMMARY_MODE` = `off` (default) or `unverified`. Under `unverified`,
   the heading reads "Computer-written explanation. Not checked by a lawyer. It
   can be wrong or leave things out." and it is placed after the law. Do not call
   it "checked".
3. Lay out the statute with line breaks at unit boundaries. Change no characters
   other than whitespace. When the question says "303(2)", mark that part and show
   the whole section.
4. Show the text of related sections in a collapsed block, labelled "May also be
   relevant. The system did not decide that it applies."
5. Under each section list "This section refers to: ...". Link those in the corpus
   and name those outside it. Do not add them to the answer automatically.
6. Show corpus information: Gazette of 25 December 2023, later changes not
   included.
7. Do not use the word "answer" for a quoted section where a claim of
   applicability would be implied. Say "Section found".

Dependency to check **[T]**: from general knowledge, not from this repository, the
commencement notification for BNS left sub-section (2) of section 106 out of
force. A reviewer should confirm the current position of that and any other
provision, and whether amendments or corrigenda apply.

### 4.5 **[P]** Failure handling

| Situation | Detection | Behaviour | Status |
|---|---|---|---|
| Section cannot be identified | Model picks 0 with a **valid** reply | Say no section was selected. Offer the top 3 search results, clearly labelled as unselected (decision D3) | `no_match` |
| Score below `MIN_RELEVANCE` | Existing gate | Refusal | `no_match` |
| Reply unreadable or number out of range | `ask_json` / `pick` | Retry once, then "The system could not complete this. This does not mean the law has nothing on it." | `system_error` |
| Number without an Act | Existing | Ask which Act | `needs_clarification` |
| Several provisions may apply | More than one pick, or split parts | Each in its own block with the part of the question it was chosen for; list unanswered parts | `answered` / `partial` |
| Only part retrieved | Search sees chunks | Always display the whole section from the corpus. If the choosing step saw a shortened text, nothing changes for display | `answered` |
| Unsupported explanation | Cannot be detected reliably | Off by default; when on, labelled | - |
| Model unavailable | `OpenAIError` | Section lookup: quote the law, say "No explanation: the model is not running." Search: error, or top results labelled unselected (D3) | `model_unavailable` |
| Named law outside corpus | Existing | Refusal naming the law | `out_of_corpus` |
| Unnamed civil or other law | Model only | Standing notice of the three Acts covered; measure false acceptance | - |

Ambiguous questions: there is no reliable detector today. Do not add one yet.
Measure how often the system answers them (section 5), then decide.

### 4.6 Response format with an example

Add structured events beside the existing `chunk` text, so the page can render the
statute as a quotation and saved chats keep working.

```json
{"status": "answered",
 "corpus": {"source": "Gazette of India, 25 December 2023", "hash": "<sha256>"},
 "provisions": [
   {"id": "BNS-331", "act": "Bharatiya Nyaya Sanhita, 2023", "section": "331",
    "title": "Punishment for house-trespass or house-breaking",
    "chosen_for": "What is the punishment for house breaking at night to commit theft?",
    "text": "<whole section>",
    "refers_to": []}
 ],
 "related": [], "unanswered": [], "explanation": null}
```

Shown to the user:

> **Section found: BNS 331, Punishment for house-trespass or house-breaking**
> Chosen by a computer. It may not be the one that applies.
>
> **Text of the law** (Gazette of India, 25 December 2023; later changes not included)
>
> (1) ... (2) ... (3) ...
>
> (4) Whoever commits lurking house-trespass or house-breaking after sunset and
> before sunrise, in order to the committing of any offence punishable with
> imprisonment, shall be punished with imprisonment of either description for a
> term which may extend to five years, and shall also be liable to fine; and, if
> the offence intended to be committed is theft, the term of the imprisonment may
> be extended to fourteen years.
>
> (5) ... (8) ...
>
> *(In the app every sub-section is shown in full; "..." only shortens this report.)*
>
> **Bail and arrest (BNSS First Schedule):** the table lines, copied as today.
>
> Check with a lawyer or your District Legal Services Authority before acting.

---

## 5. Retrieval evaluation

### 5.1 Fix the harness first **[P]**

1. Record the candidates **actually passed** to the model for each call: whole
   question, each part, and the offence-table path. Do not search twice.
2. Record per stage: dense, BM25, hybrid, reranked, examples, final candidates,
   raw model reply, parsed picks, status.
3. Save a manifest with every run: corpus and chunk hashes, model folders and
   Ollama digest, prompts hash, constants, dataset hash, date.
4. Score parse failures separately from refusals.

### 5.2 Experiments

Held constant in all: corpus (after repair), embedder, reranker, 15 chunks per
search, question set, metric code, machine. For end-to-end runs also: Qwen2.5 7B,
prompt, 900 characters, 10 candidates, temperature 0.

| ID | Configuration (what changes) | Level |
|---|---|---|
| E1 | Dense only | Search |
| E2 | Dense + reranker | Search + model |
| E3 | Hybrid, no reranker (also keyword weight 0 / 0.1 / 0.2) | Search |
| E4 | Hybrid + reranker = **law search only** | Search + model |
| E5 | Current app (examples, weight 0.7) = baseline | Search + model |
| E6 | Weight 0.5 / 0.3 / 0.1 | Search; model only for the best |
| E7 | Law first 9, examples fill 1 | Search + model |
| E8 | Law first 8, examples fill 2 | Search + model |
| E9 | E5's candidate set, shown in law order | Search + model |
| E10 | E4's candidates in 3 fixed random orders | Model: measures position bias |

E10 is the one addition I consider justified: the saved runs suggest order matters,
and nothing measures it directly.

Not proposed: query expansion from examples (it needs a new mechanism, and
rewriting questions with a model lowered recall in an older setup), and two
labelled lists inside the prompt (extra prompt rules have already caused
regressions). Pure removal of examples is E4.

For all configurations, run search metrics. Run the model on E2, E4, E5, E7, E8,
E9 and E10, twice each.

**Fair comparison:** same questions in every arm; report counts; for each pair give
"A right, B wrong" and "B right, A wrong", with an exact McNemar test; choose on
the development split only; run the test split once for the chosen arm and the
baseline.

### 5.3 New question set `heldout_v1`

**[P]** Written by people who have **not** read the example questions, training
data or earlier test sets. No AI drafting or rewording. Writers work from short
situation briefs or from their own words; the accepted sections are assigned
afterwards by the legal reviewer.

| Category | Target |
|---|---|
| Single section, spread over the three Acts, with and without examples | 120 |
| Paraphrase groups: 20 situations x 3 wordings | 60 |
| Easily confused pairs (theft / snatching, BNSS 107 / 117) | 30 |
| Two or more sections needed | 30 |
| Exceptions and conditions decide the answer | 30 |
| Outside the corpus, mostly near ones (rent, inheritance, family, old IPC) | 50 |
| Ambiguous, should clarify or abstain | 20 |
| **Total** | **340** |

A smaller first release of about 150, keeping the proportions, is acceptable if
writers are scarce. **[I]** At about 100 questions and 75% accuracy, the 95% range
is roughly 8 or 9 points either way, so small differences will not be resolvable.

Leakage controls:

- Split about 40% development and 60% sealed test, by situation and by section
  pair. All paraphrases of a situation stay in one split.
- Never add these questions to examples, training or prompts. Add a test that
  fails on an exact or near-identical match with any training or example question,
  and review the nearest neighbour of each by hand.
- Record for each question whether its section has examples. Report both groups.
- Store the file with a hash and a log of every test-split run. Once questions are
  used to change the system, move them to regression and write new ones.

**[E]** Existing sets should now be called **regression** sets. The 201 "held-out"
questions were also run on a rejected variant; the combining weight was chosen
using the random set; 2 of 20 "basic" questions are exact copies of example
questions; the plain test questions share a writer with the examples.

### 5.4 Metrics

Report separately. Never one overall score.

| Layer | Metric | Definition |
|---|---|---|
| Search | Top-1, recall@5, recall@10 | Any accepted section, answerable single-section questions |
| Search | MRR | Mean of 1/rank of first accepted section, 0 beyond 10 |
| Search | Multi completeness@k | All required sections within k |
| Selection | Conditional first-pick accuracy | Among questions whose accepted section reached the model |
| Selection | End-to-end first-pick, listed, all required listed | All answerable questions |
| Abstention | Correct refusal rate | Should refuse and did, by `no_match` or `out_of_corpus` |
| Abstention | False acceptance rate | Out-of-scope given a section |
| Abstention | Wrong refusal rate | Answerable but refused |
| Abstention | Clarification rate | Ambiguous questions that clarified or abstained |
| Reliability | Parse failures, model errors | Counts, never counted as correct refusals |

Current baselines **[E]**: false acceptance 2 of 44, wrong refusal 3 of 201 (AI
keys). Two-part search, all required sections: 9 of 12 in the top 5 and 10 of 12
in the top 10 for the app and for hybrid + reranker.

---

## 6. Independent legal review

### 6.1 Problems with `stage2_review.csv` **[E]**

- 200 rows; the run has 245 questions. All 45 with no section, including every
  refusal and wrong refusal, are **left out** (`evaluate_app.py:151-156`).
- No accepted-section column, so a reviewer cannot tell a wrong key from a wrong
  system.
- One cell holds heading, summary, table and statute (up to 12,233 characters).
- No unreviewed draft, removed sentences, candidates, versions, reviewer or date.
- One yes/no column cannot separate selection, completeness and explanation.
- It was produced from the corpus with the defects in 3.1.

**[P]** Do not send it out. Regenerate after the corpus repair.

### 6.2 Two sheets, two passes

**Pass 1, key review. The reviewer does not see the system's answer or the AI key.**

`key_review.csv`

| Column | Values |
|---|---|
| question_id, question, category | filled by script |
| answerable | yes / no / partly / unclear |
| required_sections | e.g. `BNS 303; BNSS 173` |
| acceptable_alternatives | sections also acceptable as first answer |
| should | answer / refuse / clarify |
| conditions_that_matter | free text |
| confidence | sure / unsure / disputed |
| comment, reviewer, reviewer_qualification, date, corpus_hash | |

**Pass 2, answer review**, one row per shown section, plus one row for each refusal.

`answer_review.csv`

| Column | Values |
|---|---|
| question_id, run_id, status_shown, section, role (main / part / related) | script |
| statute_text, explanation_text (separate columns; blank if none) | script |
| section_verdict | correct / acceptable / wrong / unsure |
| missing_sections | text |
| statute_text_matches_official | yes / no / not checked |
| explanation_verdict | accurate / incomplete / wrong / unsure / none |
| conditions_preserved, exceptions_preserved, penalties_preserved, modality_preserved | yes / no / not applicable |
| error_quote, correct_reading | text |
| refusal_verdict | correct / should have answered / unsure |
| harm_if_relied_on | none / minor / serious |
| reviewer, date | |

Open in a spreadsheet; keep one file per reviewer. Long statutes can be given as a
reference to the official PDF page plus the stored text in a separate sheet.

### 6.3 Wrong key or wrong system?

Compare after both passes. The reviewed key replaces the AI key.

| AI key against reviewer | System against reviewer | Record as |
|---|---|---|
| agrees | agrees | correct |
| agrees | disagrees | system error |
| disagrees | agrees | key error |
| disagrees | disagrees | both wrong |
| reviewer unsure or reviewers differ | - | disputed: excluded from accuracy, **count reported** |
| question unclear | - | bad question: fix wording in a new version |

Never edit a key silently. Keep the old value, new value, reason and reviewer.

### 6.4 Workflow

1. Calibrate: reviewer and you work through 15 rows and agree the meanings.
2. Pass 1 on `heldout_v1`.
3. A second qualified reviewer independently does at least 20% of rows, chosen at
   random, plus every row marked disputed or serious harm. Report raw agreement.
4. Run the frozen system; pass 2.
5. Resolve disagreements by discussion; unresolved ones stay disputed.
6. Separately verify the corpus: the 8 repaired lines, a random sample of
   sections against the Gazette, the offence table sample, and commencement and
   amendment status.

Record each reviewer's qualification. A law student's review is useful and must be
reported as such.

---

## 7. Evaluation protocol

| Category | Answers | May claim | Must not claim |
|---|---|---|---|
| 1. Automated retrieval | Does search surface the keyed section? | Agreement with a named key | Legal correctness |
| 2. Automated behaviour tests | Does the code do what it should? | Statuses, quoting, refusals of named laws | Anything about law |
| 3. AI-assisted summary review | Where might summaries be wrong? | A list of suspects | Error rates or accuracy |
| 4. Human legal review | Is it right in law? | Results for the reviewed set, version and reviewer | Anything beyond them |

Report them in separate sections, each with its question set, key author, system
version and date.

Evidence needed before saying anything about legal accuracy:

- Corpus completeness test passes and a human has checked a sample against the
  Gazette; amendment status stated.
- Sealed test questions written by people, keys from a qualified reviewer, a
  second reviewer on a sample.
- System frozen before the run; one run reported.
- Counts and 95% ranges per category, disputed rows shown, serious errors listed
  one by one.
- Claim limited to what was measured, for example: "On N questions reviewed by
  [qualification] on [date], the first section shown was acceptable in X."
- With **zero** errors observed, the 95% upper bound on the error rate is about
  3/N: about 5% needs 60 error-free items; 1% needs about 300. Observed errors
  raise the bound.

I propose no pass mark for public use. That is a decision for you and the
reviewer.

---

## 8. Recommended changes, ranked

| Rank | Change | Basis | Expected benefit | Limitation | Test or validation needed |
|---|---|---|---|---|---|
| R1 | Repair parser; completeness test; rebuild corpus, chunks and index | **[E]** 3.1 | Restores known missing law; catches this class of defect | Cannot prove the whole corpus right | Diff of old and new corpus read by a person |
| R2 | Statute first; summaries off by default | **[E]** 3.2 | Removes the observed summary errors from the default view; fewer model calls | Harder reading for ordinary users | Browser check; user feedback |
| R3 | Separate system failure from refusal | **[E]** 3.3 | Honest messages; measurable failures | Does not improve selection | Unit tests with bad replies |
| R4 | Statute layout, related text, cross-reference list | **[E]** 3.3 | Conditions easier to see | Longer pages | Text equality test |
| R5 | Harness fixes and manifest | **[E]** 3.4 | Trustworthy stage-by-stage numbers | None to users | Rerun baseline |
| R6 | New review sheets and protocol | **[E]** 6.1 | Makes review possible | Needs a reviewer | Calibration round |
| R7 | `heldout_v1` | **[E]** 5.3 | Independent measurement | Human effort; small sample | Leakage test |
| R8 | Candidate ordering change, chosen from E1-E10. Provisional favourite: law first, examples add 1 or 2 | **[E]** 3.5, **[I]** | Removes the severe penalty on uncovered sections | Likely lowers results on questions resembling examples (87 to 81 in the saved run) | Decide on `heldout_v1` development split |
| R9 | Approved per-section explanations (option C) | **[I]** | Plain language with accountability | Reviewer time; goes stale if text changes (key by text hash) | Legal approval |
| R10 | "Key parts" highlighting (option B) | **[I]** | Easier reading without paraphrase | May highlight the wrong unit | Evaluate before enabling |

**What if you want a retrieval change before new questions exist?** Choose law
first (E7). **[I]** Its saved results are balanced (81 / 77) and it avoids the
worst case. This is a risk judgement, not a proven improvement.

---

## 9. Files to change

| Rank | Source | Tests and scripts | Data |
|---|---|---|---|
| R1 | `parse_gazette.py` (skip only italic headings; handle the off-centre heading) | new `backend/tests/test_corpus_complete.py` | `legali_corpus.json`, `legali_chunks.json`, `legali_ready.json`, hashes, new index collection |
| R2 | `choose.py` (`stream_section`, notices), `rag.py` (setting), `.env.example`, `frontend/app.js` | `test_phase1.py`, `test_phase3.py`, `test_bail_table.py`, `test_end_to_end.py`, `training/test_stage1.py` (splits on "What the law says") | - |
| R3 | `choose.py` (`ask_json`, `pick`, `Selection`), `rag.py`, `api.py` (status field) | `test_phase2.py`, `test_phase3.py`, `test_api.py` | - |
| R4 | `choose.py`, small helper for units and references, `frontend/app.js`, `api.py` | new text-equality test | - |
| R5 | `choose.py` (optional trace), `evaluate_app.py` | harness test | `outputs/eval/*` (new names only) |
| R6 | - | new `training/make_review_sheets.py` | new review CSVs |
| R7 | - | new `training/test_leakage.py`; `evaluate_app.py` | `training/data/heldout_v1_*.json` |
| R8 | `choose.py` (`combine`, `find_candidates`, constants) | `test_ablation.py`, `test_selection.py`, `test_phase2.py` | - |

No new database, dependency or external service. R9 would add one SQLite table.

---

## 10. Milestones and acceptance criteria

| M | Work | Accept when |
|---|---|---|
| M0 | Commit the current state (many files, including `choose.py`, are untracked); back up corpus and index; record hashes | You can restore today's state; all tests run and the result is recorded |
| M1 (R1) | Corpus repair, new chunk files, new collection name | The 8 lines are present in the right sections; stray headings gone; completeness test reports no unexplained body line; section counts 358 / 531 / 170; every changed section listed in a diff and read by a person; old index kept |
| M2 (R3) | Failure statuses | Invalid JSON, wrong index, model down and true refusal give distinct statuses in tests; none shows the refusal text except true refusals |
| M3 (R2, R4) | Statute-first display | Statute appears before any explanation; with `SUMMARY_MODE=off` no summary call is made; displayed text equals corpus text ignoring whitespace for all sections; browser check on BNS 101, 331, 356, BNSS 35, 396, BSA 63 |
| M4 (R5) | Harness and new baseline | Recorded candidates equal those sent to the model; baseline rerun on regression sets after M1, with differences listed |
| M5 (R6, R7) | Questions and review pack | Questions human-written; leakage test passes; reviewer completes calibration; test split sealed with a hash |
| M6 (R8) | E1-E10 on the development split | Table with paired counts and repeat runs; decision rule written **before** the run; test split run once for baseline and chosen arm |
| M7 | Legal review | Passes 1 and 2 done; second-reviewer sample done; report in the four categories |
| M8 (R9, R10) | Optional plain language | Separate approval |

Suggested decision rule for M6: among arms whose false acceptance is no worse than
the baseline, choose the highest end-to-end first-pick on the development split,
provided it is not clearly worse for sections without examples. If arms are within
noise, choose the simpler one.

M2 and M3 can start while M1 is in progress. M5 can start now because it does not
depend on code.

---

## 11. Risks, open questions and decisions

### Risks

- The corpus may hold further defects that the line check cannot find.
- Trained embedder and reranker learned from the old text. **[I]** The effect of 8
  lines is probably small. Measure after M1 before deciding to retrain.
- Statute-only pages are hard to read, and users may misread them.
- A wrong section shown with its exact text can look authoritative. M3 makes this
  the main remaining danger.
- Without a reviewer, M5 to M7 stall, and no accuracy claim is possible.
- Stage 2 reported Ollama memory growing to about 13.8 GB. Long evaluation runs on
  16 GB may need restarts; `LLAMA_ARG_CACHE_RAM=0` is untested.

### Unresolved

- How often real questions resemble the example questions.
- Whether the 900-character view causes some selection errors on long sections.
- How often model replies fail to parse.
- Whether the offence table has parsing defects.
- Current legal status of individual provisions.

### Your decisions

| ID | Decision | My recommendation |
|---|---|---|
| D1 | Approve M0 to M1 (changes corpus data and builds a new index) | Yes, first |
| D2 | Summaries: off, or shown on request as unverified | Off |
| D3 | When no section is selected or the model is down, show unselected search results? | Only when the model is down, clearly labelled. Showing them after a refusal would undo the refusal |
| D4 | Change candidate ordering now or after M6 | After M6 |
| D5 | Who writes questions and who reviews | Needed before M5 |
| D6 | First release size, about 150 or 340 | 150, then grow |
| D7 | Retrain search models after the repair | Decide from M4 numbers |

### Approval checklist

- [ ] M0 baseline and backup
- [ ] M1 corpus repair
- [ ] M2 failure statuses
- [ ] M3 statute-first answers, summaries off
- [ ] M4 harness and new baseline
- [ ] M5 human-written questions and review pack
- [ ] M6 retrieval experiments
- [ ] M7 legal review
- [ ] M8 optional plain language

Reply with the milestones you approve. No code will change before that.
