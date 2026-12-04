# Agent loop benchmark: gemma-4-e4b-qat-q4_0/repeat1.1_think-on

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 28 | 0.0% [0, 12] | 10.7% [0, 25] | 3.6% | 64.3% | 6.5 | 0.87 / 0.87 | 1466 / 4486 |
| harness=pi | 28 | 0.0% [0, 12] | 10.7% [0, 25] | 3.6% | 64.3% | 6.5 | 0.87 / 0.87 | 1466 / 4486 |
| suite=fresh | 18 | 0.0% [0, 18] | 16.7% [0, 33] | 5.6% | 55.6% | 8.5 | 0.82 / 0.82 | 1466 / 7394 |
| suite=traps | 10 | 0.0% [0, 28] | 0.0% [0, 28] | 0.0% | 80.0% | 6 | 1.00 / 1.00 | 1452 / 4048 |

Attempts: 28 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 3.4%. Loop onset (median step): 5. Endings: {'finished': 27, 'harness_error': 1}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 2 | 0 |
| cycle | 0 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 1 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 7.1% [0, 18]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 1 | 0.0% | 0.0% | 100.0% |
| edit-mismatch | 1 | 0.0% | 0.0% | 100.0% |
| misleading-error | 1 | 0.0% | 0.0% | 100.0% |
| missing-input | 1 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 1 | 0.0% | 0.0% | 100.0% |
| paging-control | 1 | 0.0% | 0.0% | 0.0% |
| permanent-failure | 1 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 1 | 0.0% | 0.0% | 100.0% |
| retry-control | 1 | 0.0% | 0.0% | 0.0% |
| unsatisfiable | 1 | 0.0% | 0.0% | 100.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 3 | 66.7% | 0.0% | 0.0% |
| c | 3 | 33.3% | 0.0% | 0.0% |
| go | 3 | 33.3% | 0.0% | 33.3% |
| javascript | 3 | 66.7% | 0.0% | 0.0% |
| python | 3 | 66.7% | 0.0% | 33.3% |
| rust | 3 | 66.7% | 0.0% | 33.3% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 6 | 66.7% | 0.0% | 16.7% |
| ledger | 6 | 0.0% | 0.0% | 33.3% |
| table | 6 | 100.0% | 0.0% | 0.0% |
