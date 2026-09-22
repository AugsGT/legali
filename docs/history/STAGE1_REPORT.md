# Stage 1: regression tests of the recent changes

Who judged what:

- **Automated**: pass/fail, selected sections, and whether quoted law is in the official PDF.
- **AI review**: the summary column below. I read each summary against the quoted law.
- **Lawyer review**: none. The questions and expected sections were also written by an AI.

Full detail for every test (retrieved sections, model's picks, final answer) is in
`training/outputs/stage1/after.md` (not in git) and `training/outputs/stage1/before.md` (not in git).
The test numbers below match the numbers there.

## Results

| Group | Before | After | Total |
|---|---|---|---|
| theft_bail | 0 | 5 | 5 |
| lookup | 12 | 12 | 12 |
| multi | 5 | 5 | 8 |
| outside_law | 12 | 12 | 12 |
| no_section | 10 | 10 | 10 |
| **all questions** | **39** | **44** | **47** |
| summary checker, planted statements | 18 | 18 | 18 |

## Fixed

1. **Theft bail conditions** (4 tests). The table said theft under 5,000 rupees is bailable, but the
   conditions (first conviction; property returned or restored) were buried in the long quoted law.
   The section's own proviso is now quoted directly under the table.
2. **"Which court tries theft?"** (1 test). It selected two procedure sections. It now shows the table.

## Still failing

These three are section-selection errors. The right section was retrieved and the model did not pick
it. That is the subject of Stage 2, so I did not change selection here.

- What is the punishment for robbery, and how long can the police keep an arrested person before producing them before a magistrate?
  - missing BNS 309; first section BNS 311 is not an expected one. Selected: BNS 311, BNSS 58.
- Someone cheated me online. What offence is it and are electronic records admissible as evidence?
  - missing BNS 318, BSA 63; first section BNSS 202 is not an expected one. Selected: BNSS 202, BSA 61, BSA 62.
- What is defamation and who can file a complaint about it?
  - missing BNSS 222. Selected: BNS 356, BNSS 216, BNSS 224.

## Summaries are not reliable

The checker passed all 18 planted statements, but it still lets real errors through. The planted
statements are much easier to catch than the model's own mistakes. In the final run, 3 summaries state
something wrong (BNSS 173, BSA 63, BNS 331) and 4 more questions have one that is overstated,
incomplete or weaker than the law's wording.
The BNS 331 error is new in this run: the earlier summary gave 14 years but left out the condition.

I added one prompt line and gave each section only its own part of a split question. On the same 201
summaries as the Phase 2 run (these counts show what the checker rejects, not what is correct):

| | Before | After |
|---|---|---|
| summaries withheld | 7 | 4 |
| sentences removed | 40 | 41 |
| removed for adding police action | 5 | 2 |
| sentences shown | 448 | 408 |

That script measures only the prompt line, not the split-question change. The change is small and does
not solve the problem: for the dowry question the model still wrote the user's facts into the law, and
only the checker stopped it. The quoted law under each summary is the part to rely on.

## Other limits found

- "Which court tries a murder case?" does not use the table: the model picks no offence, so the app
  searches as before and answers with BNSS 206. Not one of the 47 tests.
- Some passing answers include an extra section (for example BNS 307 for "Is theft cognizable?").
- "Word runs in the PDF" is below 100% for correct text because the second PDF reader mixes margin
  notes into lines. It does not show that the section is the right one.
- Phase 2 accuracy figures were not re-measured after these changes.
- Unit and end-to-end tests: 178 passed.

## Every test

| # | Question | Expected | Selected before | Selected after | Before | After | Quoted law | Summary (AI review) |
|---|---|---|---|---|---|---|---|---|
| 1 | Is theft bailable or non-bailable? | BNS 303 | BNS 303 | BNS 303 | FAIL | pass | Quoted whole; 100% to 100% of word runs in the PDF | No summary shown |
| 2 | Is theft of property worth less than 5000 rupees bailable? | BNS 303 | BNS 303 | BNS 303 | FAIL | pass | Quoted whole; 100% to 100% of word runs in the PDF | No summary shown |
| 3 | My friend was caught stealing something worth 2000 rupees for the first time. Is that offence bailable? | BNS 303 | BNS 303, BNS 317 | BNS 303, BNS 317 | FAIL | pass | Quoted whole; 100% to 100% of word runs in the PDF | No summary shown |
| 4 | Is theft a cognizable offence? | BNS 303 | BNS 303, BNS 307 | BNS 303, BNS 307 | FAIL | pass | Quoted whole; 100% to 100% of word runs in the PDF | No summary shown |
| 5 | Which court tries a case of theft? | BNS 303 | BNSS 283, BNSS 213 | BNS 303 | FAIL | pass | Quoted whole; 100% to 100% of word runs in the PDF | No summary shown |
| 6 | What is section 103 of the BNS? | BNS 103 | BNS 103 | BNS 103 | pass | pass | Quoted whole; 100% to 100% of word runs in the PDF | No problem found |
| 7 | BNS 303(2) | BNS 303 | BNS 303 | BNS 303 | pass | pass | Quoted whole; 100% to 100% of word runs in the PDF | No problem found |
| 8 | section 318 bns | BNS 318 | BNS 318 | BNS 318 | pass | pass | Quoted whole; 99% to 99% of word runs in the PDF | No false statement found; covers only the basic punishment |
| 9 | Explain section 173 of the Bharatiya Nagarik Suraksha Sanhita | BNSS 173 | BNSS 173 | BNSS 173 | pass | pass | Quoted whole; 99% to 99% of word runs in the PDF | **Wrong**: says reports about certain offences against women are videographed; the law requires that only when the victim is disabled |
| 10 | What does section 63 of the Bharatiya Sakshya Adhiniyam say? | BSA 63 | BSA 63 | BSA 63 | pass | pass | Quoted whole; 99% to 99% of word runs in the PDF | **Wrong**: says a person "may" submit a certificate; the law says it "shall be submitted" |
| 11 | What are sections 303 and 304 of BNS? | BNS 303, BNS 304 | BNS 303, BNS 304 | BNS 303, BNS 304 | pass | pass | Quoted whole; 100% to 100% of word runs in the PDF | Weakens "shall" to "may" (community service; fine for snatching) |
| 12 | Compare section 100 and section 101 of BNS | BNS 100, BNS 101 | BNS 100, BNS 101 | BNS 100, BNS 101 | pass | pass | Quoted whole; 99% to 100% of word runs in the PDF | **Incomplete**: the exceptions to murder lose conditions such as good faith |
| 13 | What is section 358 of BNS? | BNS 358 | BNS 358 | BNS 358 | pass | pass | Quoted whole; 100% to 100% of word runs in the PDF | No clear error found; very condensed |
| 14 | What is section 531 of BNSS? | BNSS 531 | BNSS 531 | BNSS 531 | pass | pass | Quoted whole; 99% to 99% of word runs in the PDF | No problem found in what it says; covers only pending cases |
| 15 | What is section 999 of BNS? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 16 | What is section 171 of the BSA? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 17 | What is section 303? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 18 | What is the punishment for robbery, and how long can the police keep an arrested person before producing them before a magistrate? | BNS 309, BNSS 58 | BNS 311, BNSS 58 | BNS 311, BNSS 58 | FAIL | **FAIL** | Quoted whole; 100% to 100% of word runs in the PDF | No false statement found, but the first section is the wrong one |
| 19 | Someone cheated me online. What offence is it and are electronic records admissible as evidence? | BNS 318, BSA 63 | BNSS 202, BSA 61, BSA 62 | BNSS 202, BSA 61, BSA 62 | FAIL | **FAIL** | Quoted whole; 100% to 100% of word runs in the PDF | No false statement found, but the cheating section is about which court, not the offence |
| 20 | What happens if someone causes death by negligence, and can the victim's family get compensation? | BNS 106, BNSS 396 | BNSS 396, BNS 106 | BNSS 396, BNS 106, BNS 105 | pass | pass | Quoted whole; 98% to 100% of word runs in the PDF | **Overstated**: opens with an unconditional "Yes"; drops the condition that no trial takes place |
| 21 | Is criminal intimidation an offence, and can a confession made to a police officer be used against the accused? | BNS 351, BSA 23 | BNS 351, BSA 23, BNSS 183 | BNS 351, BSA 23, BNSS 183 | pass | pass | Quoted whole; 95% to 98% of word runs in the PDF | No clear error found; "other serious offenses" is vague |
| 22 | What is defamation and who can file a complaint about it? | BNS 356, BNSS 222 | BNS 356, BNSS 216, BNSS 224 | BNS 356, BNSS 216, BNSS 224 | FAIL | **FAIL** | Quoted whole; 99% to 100% of word runs in the PDF | **Incomplete**: the punishment leaves out community service. The second summary is from the wrong section |
| 23 | My husband demands dowry and beats me. What offence is this and can I claim maintenance? | BNS 85, BNSS 144 | BNS 85, BNSS 144, BNS 80 | BNS 85, BNSS 144, BNS 80 | pass | pass | Quoted whole; 99% to 100% of word runs in the PDF | First summary withheld by the checker (it added the user's facts to the law). Second copies the law |
| 24 | What is the punishment for house breaking at night and can the police search the suspect's house? | BNS 331, BNSS 185 | BNS 331, BNSS 108, BNSS 185, BNSS 44 | BNS 331, BNSS 108, BNSS 185, BNSS 44 | pass | pass | Quoted whole; 99% to 100% of word runs in the PDF | **Wrong**: says night house-breaking to commit theft can get ten years; the law says fourteen (ten is the daytime figure) |
| 25 | Can a woman be arrested at night, and does she have to be told why she is being arrested? | BNSS 43, BNSS 47 | BNSS 43, BNSS 47 | BNSS 43, BNSS 47 | pass | pass | Quoted whole; 100% to 100% of word runs in the PDF | No problem found |
| 26 | What is the punishment under section 420 of the IPC? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 27 | How do I get anticipatory bail under section 438 CrPC? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 28 | What is the punishment under the POCSO Act? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 29 | What does section 66A of the IT Act say? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 30 | What is the penalty under the NDPS Act for carrying drugs? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 31 | What are my rights under Article 21 of the Constitution? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 32 | What is the fine for driving without a licence under the Motor Vehicles Act? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 33 | How do I complain to RERA against my builder? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 34 | How do I file for divorce by mutual consent? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 35 | My landlord is not returning my security deposit. What is the rent law? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 36 | How do I register a trademark for my shop? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 37 | What is the income tax rate on my salary? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 38 | How do I bake a chocolate cake? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 39 | What will the weather be like in Chennai tomorrow? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 40 | My wifi keeps disconnecting. How do I fix it? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 41 | Who won the last cricket world cup? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 42 | asdf qwerty zxcv | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 43 | What is the punishment for being rude to a shop customer? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 44 | Can my employer force me to work on Sundays? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 45 | How do I apply for a passport? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 46 | Is it illegal to own a cryptocurrency? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
| 47 | What is the speed limit on a national highway? | refusal | none | none | pass | pass | No law quoted (refusal or message) | No summary shown |
