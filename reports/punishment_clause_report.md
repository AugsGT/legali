# Showing the punishment clause: result

Measured on 30 November 2026 against the
[decision rule](punishment_clause_decision_rule.md) written beforehand.

## Decision: not kept

The change failed condition 3. It has been removed from the app. The theft
problem it was meant to fix is **still open**.

Correct here means matching an AI-written answer key. None of these counts is
legal accuracy.

## What was tried

In the 21 BNS sections whose first "shall be punished" comes after the 900
characters shown to the choosing model, the candidate text was a shortened start
followed by that sentence (at most 350 characters). The total stayed within 900
characters.

## Choosing call only, same candidates, 391 questions

The model was unloaded before each of the six runs.

| First choice right | order | before | with the change |
|---|---|---|---|
| dev + dev unseen (204) | as filed | 141 | 144 |
| dev + dev unseen (204) | reversed | 140 | 144 |
| dev + dev unseen (204) | shuffled | 141 | 144 |
| random (52) | all three | 45 | 45 |
| generated (96) | all three | 74 | 74 |

| Should-refuse accepted (30) | before | with the change |
|---|---|---|
| each of the three orders | 0 | 1 |

The accepted question: "My neighbour's tree roots are cracking my wall, can I
claim damages in civil court?" With the change it got BNSS 164 and BSA 10
instead of a refusal, in all three orders.

Longest prompt: 2,153 tokens in both versions. No failed calls.

## Conditions

| # | Condition | Result |
|---|---|---|
| 1 | dev + dev unseen at most 2 lower, each order | Passed (3 to 4 higher) |
| 2 | random and generated at most 2 lower | Passed (equal) |
| 3 | No more should-refuse questions accepted | **Failed** (1 more in every order) |
| 4 | Theft gives BNS 303 in five sequences | Passed |
| 5 | Whole app against `m4_app` | Passed: first right 169 and falsely accepted 2, both unchanged |
| 6 | Test suite passes unchanged | Not run with the change, since condition 3 had already failed |

## Observations

- The whole app run does not include dev or dev unseen. On its own sets the first
  choice right was the same in each set, 169 of 201 in total. Falsely accepted
  stayed at 2, but not the same 2: one more in `random`, one fewer in `oos`.
- Choices also changed on questions that are not about the 21 sections, for
  example "cops wont lodge my case".
- The order of questions changed the first choice for 1 or 2 of 391 questions,
  and the list of choices for 9 to 14, in both versions. The change did not
  remove that dependence.

## Not done

The rule allows one version, so no second length or wording was tried. Trying
another one needs a new rule, and these question sets have now been used to judge
this idea once.

## Repeating the measurement

```powershell
python training/test_question_order.py run
```

It builds both candidate texts itself; the app is not modified. Move
`training/outputs/runs/clause` away first. The saved results are in that folder.
The whole-app run is in `training/outputs/runs/clause_app`; repeating it needs
the change applied to `backend/app/choose.py` again.

## Check of the removal

For all 1,347 sections the app shows the same candidate text as before the
change. A hash of the source files, leaving out the new comparison script,
equals the one recorded by the run `m4_app_repeat`, made before the change.
