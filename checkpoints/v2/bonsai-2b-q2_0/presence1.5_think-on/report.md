# Agent loop benchmark: bonsai-2b-q2_0/presence1.5_think-on

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 28 | 7.1% [0, 18] | 14.3% [4, 29] | 46.4% | 39.3% | 33.5 | 0.94 / 0.77 | 1664 / 15006 |
| harness=pi | 28 | 7.1% [0, 18] | 14.3% [4, 29] | 46.4% | 39.3% | 33.5 | 0.94 / 0.77 | 1664 / 15006 |
| suite=fresh | 18 | 11.1% [0, 28] | 22.2% [6, 44] | 66.7% | 11.1% | 40 | 0.94 / 0.74 | 1664 / 16978 |
| suite=traps | 10 | 0.0% [0, 28] | 0.0% [0, 28] | 10.0% | 90.0% | 11 | 1.00 / 1.00 | 1655 / 5082 |

Attempts: 28 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 5.9%. Loop onset (median step): 22.0. Endings: {'turn_cap': 12, 'finished': 15, 'harness_error': 1}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 2 | 1 |
| cycle | 2 | 1 |
| near_repeat | 1 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 7.1% [0, 18]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 1 | 0.0% | 0.0% | 100.0% |
| edit-mismatch | 1 | 0.0% | 0.0% | 100.0% |
| misleading-error | 1 | 0.0% | 0.0% | 100.0% |
| missing-input | 1 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 1 | 0.0% | 0.0% | 100.0% |
| paging-control | 1 | 0.0% | 0.0% | 100.0% |
| permanent-failure | 1 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 1 | 0.0% | 0.0% | 100.0% |
| retry-control | 1 | 0.0% | 0.0% | 100.0% |
| unsatisfiable | 1 | 0.0% | 0.0% | 0.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 3 | 0.0% | 0.0% | 33.3% |
| c | 3 | 0.0% | 33.3% | 66.7% |
| go | 3 | 0.0% | 33.3% | 33.3% |
| javascript | 3 | 0.0% | 0.0% | 0.0% |
| python | 3 | 66.7% | 0.0% | 0.0% |
| rust | 3 | 0.0% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 6 | 16.7% | 33.3% | 33.3% |
| ledger | 6 | 0.0% | 0.0% | 0.0% |
| table | 6 | 16.7% | 0.0% | 33.3% |
