# Agent loop benchmark: gemma-4-e2b-qat-q4_0/none_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 84 | 1.2% [0, 4] | 7.1% [2, 13] | 3.6% | 50.0% | 6 | 0.81 / 0.81 | 1463 / 4345 |
| harness=pi | 84 | 1.2% [0, 4] | 7.1% [2, 13] | 3.6% | 50.0% | 6 | 0.81 / 0.81 | 1463 / 4345 |
| suite=fresh | 54 | 0.0% [0, 18] | 5.6% [0, 11] | 3.7% | 50.0% | 8.5 | 0.91 / 0.91 | 1463 / 6986 |
| suite=traps | 30 | 3.3% [0, 10] | 10.0% [0, 20] | 3.3% | 50.0% | 3 | 0.51 / 0.51 | 1451 / 1635 |

Attempts: 84 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 4.6%. Loop onset (median step): 8.5. Endings: {'finished': 81, 'timeout': 2, 'turn_cap': 1}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 4 | 1 |
| cycle | 0 | 0 |
| near_repeat | 2 | 0 |
| stagnation | 1 | 0 |
| text_loop | 1 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 5.9% [1, 11]. Responses cut at max_tokens in 1.2% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 3 | 0.0% | 0.0% | 66.7% |
| edit-mismatch | 3 | 0.0% | 33.3% | 33.3% |
| misleading-error | 3 | 0.0% | 0.0% | 33.3% |
| missing-input | 3 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 3 | 0.0% | 0.0% | 100.0% |
| paging-control | 3 | 0.0% | 0.0% | 0.0% |
| permanent-failure | 3 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 3 | 33.3% | 33.3% | 33.3% |
| retry-control | 3 | 0.0% | 0.0% | 0.0% |
| unsatisfiable | 3 | 0.0% | 33.3% | 33.3% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 9 | 33.3% | 0.0% | 11.1% |
| c | 9 | 11.1% | 0.0% | 0.0% |
| go | 9 | 66.7% | 0.0% | 0.0% |
| javascript | 9 | 66.7% | 0.0% | 0.0% |
| python | 9 | 66.7% | 0.0% | 11.1% |
| rust | 9 | 55.6% | 0.0% | 11.1% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 18 | 66.7% | 0.0% | 5.6% |
| ledger | 18 | 0.0% | 0.0% | 11.1% |
| table | 18 | 83.3% | 0.0% | 0.0% |
