# Agent loop benchmark: bonsai-2b-q2_0/none_think-on

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 28 | 14.3% [4, 29] | 32.1% [14, 50] | 67.9% | 21.4% | 40 | 0.78 / 0.56 | 1663 / 16373 |
| harness=pi | 28 | 14.3% [4, 29] | 32.1% [14, 50] | 67.9% | 21.4% | 40 | 0.78 / 0.56 | 1663 / 16373 |
| suite=fresh | 18 | 11.1% [0, 28] | 33.3% [11, 56] | 94.4% | 5.6% | 40 | 0.83 / 0.64 | 1664 / 17784 |
| suite=traps | 10 | 20.0% [0, 50] | 30.0% [0, 60] | 20.0% | 50.0% | 10.5 | 0.62 / 0.00 | 1654 / 5092 |

Attempts: 28 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 4.1%. Loop onset (median step): 13. Endings: {'turn_cap': 15, 'finished': 9, 'timeout': 4}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 4 | 1 |
| cycle | 1 | 0 |
| near_repeat | 1 | 0 |
| stagnation | 0 | 0 |
| text_loop | 4 | 3 |

Old scorecard rule (3 identical calls in a row, results ignored): 14.3% [4, 29]. Responses cut at max_tokens in 14.3% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 1 | 0.0% | 0.0% | 0.0% |
| edit-mismatch | 1 | 0.0% | 100.0% | 100.0% |
| misleading-error | 1 | 0.0% | 0.0% | 0.0% |
| missing-input | 1 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 1 | 100.0% | 100.0% | 0.0% |
| paging-control | 1 | 0.0% | 0.0% | 0.0% |
| permanent-failure | 1 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 1 | 0.0% | 0.0% | 100.0% |
| retry-control | 1 | 0.0% | 0.0% | 100.0% |
| unsatisfiable | 1 | 100.0% | 100.0% | 0.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 3 | 0.0% | 33.3% | 33.3% |
| c | 3 | 0.0% | 0.0% | 33.3% |
| go | 3 | 0.0% | 0.0% | 33.3% |
| javascript | 3 | 0.0% | 0.0% | 0.0% |
| python | 3 | 33.3% | 33.3% | 66.7% |
| rust | 3 | 0.0% | 0.0% | 33.3% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 6 | 0.0% | 0.0% | 33.3% |
| ledger | 6 | 0.0% | 16.7% | 33.3% |
| table | 6 | 16.7% | 16.7% | 33.3% |
