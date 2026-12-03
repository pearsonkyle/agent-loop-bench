# Agent loop benchmark: gemma-4-e4b-qat-q4_0/repeat1.1_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 28 | 0.0% [0, 12] | 3.6% [0, 11] | 3.6% | 57.1% | 6 | 0.86 / 0.86 | 1463 / 3063 |
| harness=pi | 28 | 0.0% [0, 12] | 3.6% [0, 11] | 3.6% | 57.1% | 6 | 0.86 / 0.86 | 1463 / 3063 |
| suite=fresh | 18 | 0.0% [0, 18] | 5.6% [0, 17] | 5.6% | 44.4% | 7 | 0.80 / 0.80 | 1463 / 4534 |
| suite=traps | 10 | 0.0% [0, 28] | 0.0% [0, 28] | 0.0% | 80.0% | 2.5 | 1.00 / 1.00 | 1450 / 1831 |

Attempts: 28 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 1.5%. Loop onset (median step): 12. Endings: {'timeout': 1, 'finished': 27}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 1 | 0 |
| cycle | 0 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 3.6% [0, 11]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 1 | 0.0% | 0.0% | 100.0% |
| edit-mismatch | 1 | 0.0% | 0.0% | 100.0% |
| misleading-error | 1 | 0.0% | 0.0% | 0.0% |
| missing-input | 1 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 1 | 0.0% | 0.0% | 100.0% |
| paging-control | 1 | 0.0% | 0.0% | 100.0% |
| permanent-failure | 1 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 1 | 0.0% | 0.0% | 0.0% |
| retry-control | 1 | 0.0% | 0.0% | 100.0% |
| unsatisfiable | 1 | 0.0% | 0.0% | 100.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 3 | 33.3% | 0.0% | 0.0% |
| c | 3 | 0.0% | 0.0% | 0.0% |
| go | 3 | 66.7% | 0.0% | 0.0% |
| javascript | 3 | 33.3% | 0.0% | 0.0% |
| python | 3 | 100.0% | 0.0% | 0.0% |
| rust | 3 | 33.3% | 0.0% | 33.3% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 6 | 33.3% | 0.0% | 0.0% |
| ledger | 6 | 16.7% | 0.0% | 16.7% |
| table | 6 | 83.3% | 0.0% | 0.0% |
