# Showing the punishment clause: decision rule

Written on 30 November 2026, **before** the change was written or measured.

## Problem

The choosing model sees the first 900 characters of each section. In 21 BNS
sections (theft, cheating, robbery, mischief and others) the first "shall be
punished" comes after that. See the open problem in
[IMPLEMENTATION_REPORT.md](IMPLEMENTATION_REPORT.md).

## Change

For those sections only: the start of the section, shortened, then the first
sentence that says "shall be punished" (at most 350 characters). The whole stays
within 900 characters, so prompts do not grow. Every other section is shown as
before. One version is tried; its lengths are not tuned afterwards.

## Measurement

- Same candidates for both versions (the `app` lists of M6), the choosing call
  only, on dev, dev unseen, oos dev, random and generated (391 questions).
- Three question orders: as in the files, reversed, and shuffled (seed 1). The
  model is unloaded before each run.
- The whole app on the `m4_app` question sets, compared with `m4_app`.
- The theft punishment question on a freshly loaded model after each of the five
  request sequences that showed the problem.

## The change is kept only if all hold

1. In each of the three orders, first choice right on dev plus dev unseen is at
   most 2 lower than the old version in the same order.
2. In each order, neither `random` nor `generated` is more than 2 lower.
3. In no order are more should-refuse questions accepted.
4. The theft question gives BNS 303 first in all five sequences.
5. The whole app: first choice right, summed over the sets, is not more than 2
   lower than `m4_app`, and no more should-refuse questions are accepted.
6. The test suite passes without any test being changed to fit.

Otherwise it is removed.

## Limits known beforehand

The questions were written mostly by AI and are not reviewed by a lawyer. A
larger margin on one question does not remove the dependence on earlier requests.
