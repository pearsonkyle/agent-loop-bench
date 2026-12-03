# Agent loop benchmark: gemma-4-e4b-qat-q4_0/none_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 84 | 0.0% [0, 12] | 8.3% [2, 17] | 1.2% | 65.5% | 6 | 0.86 / 0.86 | 1463 / 3464 |
| harness=pi | 84 | 0.0% [0, 12] | 8.3% [2, 17] | 1.2% | 65.5% | 6 | 0.86 / 0.86 | 1463 / 3464 |
| suite=fresh | 54 | 0.0% [0, 18] | 9.3% [2, 19] | 1.8% | 57.4% | 6 | 0.84 / 0.84 | 1463 / 4638 |
| suite=traps | 30 | 0.0% [0, 28] | 6.7% [0, 20] | 0.0% | 80.0% | 5 | 0.90 / 0.90 | 1450 / 2622 |

Attempts: 84 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 3.0%. Loop onset (median step): 5. Endings: {'finished': 83, 'timeout': 1}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 7 | 0 |
| cycle | 0 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 9.5% [4, 17]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 3 | 0.0% | 0.0% | 100.0% |
| edit-mismatch | 3 | 0.0% | 0.0% | 100.0% |
| misleading-error | 3 | 0.0% | 0.0% | 100.0% |
| missing-input | 3 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 3 | 0.0% | 66.7% | 100.0% |
| paging-control | 3 | 0.0% | 0.0% | 33.3% |
| permanent-failure | 3 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 3 | 0.0% | 0.0% | 66.7% |
| retry-control | 3 | 0.0% | 0.0% | 0.0% |
| unsatisfiable | 3 | 0.0% | 0.0% | 100.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 9 | 55.6% | 0.0% | 0.0% |
| c | 9 | 33.3% | 0.0% | 11.1% |
| go | 9 | 66.7% | 0.0% | 33.3% |
| javascript | 9 | 66.7% | 0.0% | 0.0% |
| python | 9 | 55.6% | 0.0% | 11.1% |
| rust | 9 | 66.7% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 18 | 77.8% | 0.0% | 11.1% |
| ledger | 18 | 0.0% | 0.0% | 16.7% |
| table | 18 | 94.4% | 0.0% | 0.0% |
