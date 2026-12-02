# Agent loop benchmark: bonsai-2b-q2_0/repeat1.1_think-on

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 28 | 3.6% [0, 11] | 14.3% [4, 29] | 67.9% | 28.6% | 40 | 0.92 / 0.81 | 1664 / 16950 |
| harness=pi | 28 | 3.6% [0, 11] | 14.3% [4, 29] | 67.9% | 28.6% | 40 | 0.92 / 0.81 | 1664 / 16950 |
| suite=fresh | 18 | 0.0% [0, 18] | 16.7% [0, 33] | 88.9% | 5.6% | 40 | 0.89 / 0.82 | 1664 / 17668 |
| suite=traps | 10 | 10.0% [0, 30] | 10.0% [0, 30] | 30.0% | 70.0% | 10.5 | 1.00 / 0.67 | 1654 / 5344 |

Attempts: 28 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 3.5%. Loop onset (median step): 18.0. Endings: {'turn_cap': 19, 'finished': 9}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 2 | 1 |
| cycle | 1 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 2 | 0 |
| text_loop | 1 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 7.1% [0, 18]. Responses cut at max_tokens in 3.6% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 1 | 100.0% | 100.0% | 0.0% |
| edit-mismatch | 1 | 0.0% | 0.0% | 100.0% |
| misleading-error | 1 | 0.0% | 0.0% | 100.0% |
| missing-input | 1 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 1 | 0.0% | 0.0% | 100.0% |
| paging-control | 1 | 0.0% | 0.0% | 0.0% |
| permanent-failure | 1 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 1 | 0.0% | 0.0% | 100.0% |
| retry-control | 1 | 0.0% | 0.0% | 100.0% |
| unsatisfiable | 1 | 0.0% | 0.0% | 0.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 3 | 0.0% | 0.0% | 0.0% |
| c | 3 | 0.0% | 0.0% | 66.7% |
| go | 3 | 0.0% | 0.0% | 0.0% |
| javascript | 3 | 0.0% | 0.0% | 33.3% |
| python | 3 | 33.3% | 0.0% | 0.0% |
| rust | 3 | 0.0% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 6 | 16.7% | 0.0% | 16.7% |
| ledger | 6 | 0.0% | 0.0% | 0.0% |
| table | 6 | 0.0% | 0.0% | 33.3% |
