# M6 measurements

## Search only (no model)

Right section among the candidates. MRR over ten candidates.

### dev (102 answerable)

| Variant | @1 | @5 | @10 | MRR |
|---|---|---|---|---|
| app | 81 | 101 | 102 | 0.8761 |
| app_in_law_order | 63 | 95 | 102 | 0.7566 |
| dense | 64 | 92 | 102 | 0.7497 |
| dense_rerank | 70 | 95 | 102 | 0.7903 |
| examples_0.1 | 69 | 97 | 102 | 0.7861 |
| examples_0.3 | 74 | 100 | 102 | 0.8277 |
| examples_0.5 | 77 | 100 | 102 | 0.8489 |
| hybrid_0.0 | 64 | 92 | 102 | 0.7497 |
| hybrid_0.1 | 57 | 91 | 102 | 0.6971 |
| hybrid_0.2 | 49 | 91 | 102 | 0.6474 |
| law8_ex2 | 63 | 95 | 101 | 0.756 |
| law9_ex1 | 63 | 95 | 102 | 0.7566 |
| law_only | 63 | 95 | 101 | 0.7557 |
| law_shuffled_1 | 20 | 72 | 101 | 0.4103 |
| law_shuffled_2 | 16 | 62 | 101 | 0.3629 |
| law_shuffled_3 | 18 | 75 | 101 | 0.4016 |

### dev unseen (102 answerable)

| Variant | @1 | @5 | @10 | MRR |
|---|---|---|---|---|
| app | 4 | 78 | 98 | 0.2784 |
| app_in_law_order | 63 | 95 | 98 | 0.7527 |
| dense | 64 | 92 | 102 | 0.7497 |
| dense_rerank | 70 | 95 | 102 | 0.7903 |
| examples_0.1 | 57 | 95 | 101 | 0.7155 |
| examples_0.3 | 15 | 90 | 98 | 0.4373 |
| examples_0.5 | 5 | 82 | 98 | 0.3141 |
| hybrid_0.0 | 64 | 92 | 102 | 0.7497 |
| hybrid_0.1 | 57 | 91 | 102 | 0.6971 |
| hybrid_0.2 | 49 | 91 | 102 | 0.6474 |
| law8_ex2 | 63 | 95 | 97 | 0.7516 |
| law9_ex1 | 63 | 95 | 98 | 0.7527 |
| law_only | 63 | 95 | 101 | 0.7557 |
| law_shuffled_1 | 20 | 72 | 101 | 0.4103 |
| law_shuffled_2 | 16 | 62 | 101 | 0.3629 |
| law_shuffled_3 | 18 | 75 | 101 | 0.4016 |

### random (52 answerable)

| Variant | @1 | @5 | @10 | MRR |
|---|---|---|---|---|
| app | 37 | 48 | 50 | 0.7928 |
| app_in_law_order | 36 | 48 | 50 | 0.7989 |
| dense | 37 | 49 | 49 | 0.8109 |
| dense_rerank | 41 | 48 | 49 | 0.8558 |
| examples_0.1 | 36 | 48 | 49 | 0.7992 |
| examples_0.3 | 38 | 49 | 49 | 0.8115 |
| examples_0.5 | 37 | 48 | 49 | 0.7955 |
| hybrid_0.0 | 37 | 49 | 49 | 0.8109 |
| hybrid_0.1 | 33 | 49 | 49 | 0.766 |
| hybrid_0.2 | 29 | 48 | 49 | 0.7138 |
| law8_ex2 | 36 | 48 | 51 | 0.8009 |
| law9_ex1 | 36 | 48 | 50 | 0.7989 |
| law_only | 36 | 48 | 49 | 0.797 |
| law_shuffled_1 | 8 | 29 | 49 | 0.3361 |
| law_shuffled_2 | 7 | 29 | 49 | 0.3242 |
| law_shuffled_3 | 10 | 31 | 49 | 0.3795 |

### generated (96 answerable)

| Variant | @1 | @5 | @10 | MRR |
|---|---|---|---|---|
| app | 5 | 61 | 89 | 0.2632 |
| app_in_law_order | 70 | 88 | 89 | 0.7966 |
| dense | 71 | 85 | 89 | 0.8033 |
| dense_rerank | 70 | 86 | 89 | 0.8024 |
| examples_0.1 | 67 | 87 | 89 | 0.7722 |
| examples_0.3 | 18 | 83 | 89 | 0.4598 |
| examples_0.5 | 6 | 75 | 89 | 0.3184 |
| hybrid_0.0 | 71 | 85 | 89 | 0.8033 |
| hybrid_0.1 | 66 | 86 | 89 | 0.7699 |
| hybrid_0.2 | 63 | 84 | 89 | 0.7507 |
| law8_ex2 | 70 | 88 | 89 | 0.7966 |
| law9_ex1 | 70 | 88 | 89 | 0.7966 |
| law_only | 70 | 88 | 89 | 0.7966 |
| law_shuffled_1 | 12 | 45 | 89 | 0.2989 |
| law_shuffled_2 | 9 | 40 | 89 | 0.2676 |
| law_shuffled_3 | 11 | 46 | 89 | 0.2852 |

## The model's choice

Finished runs: 11 of 11. A failed call counts as wrong and is also listed.

### dev

102 answerable. 'Shown' means a right section was among the candidates.

| Variant | run | first right | shown | right when shown | refused | failed | only this / only app right | p |
|---|---|---|---|---|---|---|---|---|
| dense_rerank | 1 | 80 | 102 | 80 | 6 | 0 | 5 / 7 | 0.774 |
| law_only | 1 | 78 | 101 | 78 | 7 | 0 | 4 / 8 | 0.388 |
| app | 1 | 82 | 102 | 82 | 6 | 0 | 0 / 0 | 1.000 |
| law9_ex1 | 1 | 81 | 102 | 81 | 6 | 0 | 6 / 7 | 1.000 |
| law8_ex2 | 1 | 81 | 101 | 81 | 7 | 0 | 8 / 9 | 1.000 |
| app_in_law_order | 1 | 80 | 102 | 80 | 5 | 0 | 5 / 7 | 0.774 |
| law_shuffled_1 | 1 | 65 | 101 | 65 | 11 | 0 | 5 / 22 | 0.002 |
| law_shuffled_2 | 1 | 62 | 101 | 62 | 6 | 0 | 5 / 25 | 0.000 |
| law_shuffled_3 | 1 | 66 | 101 | 66 | 11 | 0 | 9 / 25 | 0.009 |
| law_only | 2 | 78 | 101 | 78 | 7 | 0 | 4 / 8 | 0.388 |
| app | 2 | 82 | 102 | 82 | 6 | 0 | 0 / 0 | 1.000 |

### dev unseen

102 answerable. 'Shown' means a right section was among the candidates.

| Variant | run | first right | shown | right when shown | refused | failed | only this / only app right | p |
|---|---|---|---|---|---|---|---|---|
| dense_rerank | 1 | 80 | 102 | 80 | 6 | 0 | 26 / 5 | 0.000 |
| law_only | 1 | 78 | 101 | 78 | 7 | 0 | 26 / 7 | 0.001 |
| app | 1 | 59 | 98 | 59 | 6 | 0 | 0 / 0 | 1.000 |
| law9_ex1 | 1 | 78 | 98 | 78 | 8 | 0 | 24 / 5 | 0.001 |
| law8_ex2 | 1 | 76 | 97 | 76 | 8 | 0 | 25 / 8 | 0.005 |
| app_in_law_order | 1 | 77 | 98 | 77 | 7 | 0 | 23 / 5 | 0.001 |
| law_shuffled_1 | 1 | 65 | 101 | 65 | 11 | 0 | 19 / 13 | 0.377 |
| law_shuffled_2 | 1 | 62 | 101 | 62 | 6 | 0 | 16 / 13 | 0.711 |
| law_shuffled_3 | 1 | 66 | 101 | 66 | 11 | 0 | 23 / 16 | 0.337 |
| law_only | 2 | 78 | 101 | 78 | 7 | 0 | 26 / 7 | 0.001 |
| app | 2 | 59 | 98 | 59 | 6 | 0 | 0 / 0 | 1.000 |

### oos dev

30 questions that should be refused.

| Variant | run | accepted | failed |
|---|---|---|---|
| dense_rerank | 1 | 1 | 0 |
| law_only | 1 | 0 | 0 |
| app | 1 | 0 | 0 |
| law9_ex1 | 1 | 0 | 0 |
| law8_ex2 | 1 | 0 | 0 |
| app_in_law_order | 1 | 0 | 0 |
| law_shuffled_1 | 1 | 1 | 0 |
| law_shuffled_2 | 1 | 1 | 0 |
| law_shuffled_3 | 1 | 1 | 0 |
| law_only | 2 | 0 | 0 |
| app | 2 | 0 | 0 |

### random

52 answerable. 'Shown' means a right section was among the candidates.

| Variant | run | first right | shown | right when shown | refused | failed | only this / only app right | p |
|---|---|---|---|---|---|---|---|---|
| dense_rerank | 1 | 47 | 49 | 47 | 0 | 0 | 4 / 2 | 0.688 |
| law_only | 1 | 45 | 49 | 45 | 1 | 0 | 3 / 3 | 1.000 |
| app | 1 | 45 | 50 | 45 | 1 | 0 | 0 / 0 | 1.000 |
| law9_ex1 | 1 | 47 | 50 | 47 | 0 | 0 | 3 / 1 | 0.625 |
| law8_ex2 | 1 | 48 | 51 | 48 | 0 | 0 | 4 / 1 | 0.375 |
| app_in_law_order | 1 | 47 | 50 | 47 | 0 | 0 | 3 / 1 | 0.625 |
| law_shuffled_1 | 1 | 39 | 49 | 39 | 2 | 0 | 3 / 9 | 0.146 |
| law_shuffled_2 | 1 | 41 | 49 | 41 | 0 | 0 | 4 / 8 | 0.388 |
| law_shuffled_3 | 1 | 39 | 49 | 39 | 1 | 0 | 2 / 8 | 0.109 |
| law_only | 2 | 45 | 49 | 45 | 1 | 0 | 3 / 3 | 1.000 |
| app | 2 | 45 | 50 | 45 | 1 | 0 | 0 / 0 | 1.000 |

### generated

96 answerable. 'Shown' means a right section was among the candidates.

| Variant | run | first right | shown | right when shown | refused | failed | only this / only app right | p |
|---|---|---|---|---|---|---|---|---|
| dense_rerank | 1 | 82 | 89 | 82 | 1 | 0 | 13 / 5 | 0.096 |
| law_only | 1 | 84 | 89 | 84 | 1 | 0 | 12 / 2 | 0.013 |
| app | 1 | 74 | 89 | 74 | 2 | 0 | 0 / 0 | 1.000 |
| law9_ex1 | 1 | 84 | 89 | 84 | 1 | 0 | 12 / 2 | 0.013 |
| law8_ex2 | 1 | 82 | 89 | 82 | 2 | 0 | 12 / 4 | 0.077 |
| app_in_law_order | 1 | 84 | 89 | 84 | 1 | 0 | 12 / 2 | 0.013 |
| law_shuffled_1 | 1 | 74 | 89 | 74 | 2 | 0 | 9 / 9 | 1.000 |
| law_shuffled_2 | 1 | 77 | 89 | 77 | 3 | 0 | 6 / 3 | 0.508 |
| law_shuffled_3 | 1 | 75 | 89 | 75 | 2 | 0 | 8 / 7 | 1.000 |
| law_only | 2 | 84 | 89 | 84 | 1 | 0 | 12 / 2 | 0.013 |
| app | 2 | 74 | 89 | 74 | 2 | 0 | 0 / 0 | 1.000 |

## Dev and dev unseen together, against `app`

| Variant | first right | only this / only app | p |
|---|---|---|---|
| dense_rerank (run 1) | 160 | 31 / 12 | 0.0054 |
| law_only (run 1) | 156 | 30 / 15 | 0.0357 |
| app (run 1) | 141 | 0 / 0 | 1.0000 |
| law9_ex1 (run 1) | 159 | 30 / 12 | 0.0079 |
| law8_ex2 (run 1) | 157 | 33 / 17 | 0.0328 |
| app_in_law_order (run 1) | 157 | 28 / 12 | 0.0166 |
| law_shuffled_1 (run 1) | 130 | 24 / 35 | 0.1925 |
| law_shuffled_2 (run 1) | 124 | 21 / 38 | 0.0363 |
| law_shuffled_3 (run 1) | 132 | 32 / 41 | 0.3492 |
| law_only (run 2) | 156 | 30 / 15 | 0.0357 |
| app (run 2) | 141 | 0 / 0 | 1.0000 |

## Same question, same candidates, second run

- law_only: 0 of 391 choices differed
- app: 0 of 391 choices differed
