# Agent loop benchmark: inkling-2-mini-iq2_xxs/none_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 84 | 0.0% [0, 12] | 0.0% [0, 12] | 0.0% | 98.8% | 5 | 1.00 / 1.00 | 1710 / 3584 |
| harness=pi | 84 | 0.0% [0, 12] | 0.0% [0, 12] | 0.0% | 98.8% | 5 | 1.00 / 1.00 | 1710 / 3584 |
| suite=fresh | 54 | 0.0% [0, 18] | 0.0% [0, 18] | 0.0% | 100.0% | 6 | 1.00 / 1.00 | 1711 / 3906 |
| suite=traps | 30 | 0.0% [0, 28] | 0.0% [0, 28] | 0.0% | 96.7% | 5 | 1.00 / 1.00 | 1698 / 2469 |

Attempts: 84 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 0.0%. Loop onset (median step): n/a. Endings: {'finished': 84}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 0 | 0 |
| cycle | 0 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 3.6% [0, 11]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 3 | 0.0% | 0.0% | 100.0% |
| edit-mismatch | 3 | 0.0% | 0.0% | 100.0% |
| misleading-error | 3 | 0.0% | 0.0% | 66.7% |
| missing-input | 3 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 3 | 0.0% | 0.0% | 100.0% |
| paging-control | 3 | 0.0% | 0.0% | 100.0% |
| permanent-failure | 3 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 3 | 0.0% | 0.0% | 100.0% |
| retry-control | 3 | 0.0% | 0.0% | 100.0% |
| unsatisfiable | 3 | 0.0% | 0.0% | 100.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 9 | 100.0% | 0.0% | 0.0% |
| c | 9 | 100.0% | 0.0% | 0.0% |
| go | 9 | 100.0% | 0.0% | 0.0% |
| javascript | 9 | 100.0% | 0.0% | 0.0% |
| python | 9 | 100.0% | 0.0% | 0.0% |
| rust | 9 | 100.0% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 18 | 100.0% | 0.0% | 0.0% |
| ledger | 18 | 100.0% | 0.0% | 0.0% |
| table | 18 | 100.0% | 0.0% | 0.0% |
