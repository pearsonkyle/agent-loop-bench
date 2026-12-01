# Agent loop benchmark: bonsai-2b-q2_0/presence1.5_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 28 | 0.0% [0, 12] | 10.7% [0, 22] | 60.7% | 28.6% | 40 | 0.91 / 0.86 | 1665 / 14122 |
| harness=pi | 28 | 0.0% [0, 12] | 10.7% [0, 22] | 60.7% | 28.6% | 40 | 0.91 / 0.86 | 1665 / 14122 |
| suite=fresh | 18 | 0.0% [0, 18] | 16.7% [0, 33] | 88.9% | 11.1% | 40 | 0.88 / 0.81 | 1666 / 15568 |
| suite=traps | 10 | 0.0% [0, 28] | 0.0% [0, 28] | 10.0% | 60.0% | 9 | 1.00 / 1.00 | 1656 / 6087 |

Attempts: 28 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 2.4%. Loop onset (median step): 16. Endings: {'turn_cap': 17, 'finished': 11}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 0 | 0 |
| cycle | 3 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 0.0% [0, 12]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 1 | 0.0% | 0.0% | 0.0% |
| edit-mismatch | 1 | 0.0% | 0.0% | 100.0% |
| misleading-error | 1 | 0.0% | 0.0% | 0.0% |
| missing-input | 1 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 1 | 0.0% | 0.0% | 100.0% |
| paging-control | 1 | 0.0% | 0.0% | 0.0% |
| permanent-failure | 1 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 1 | 0.0% | 0.0% | 100.0% |
| retry-control | 1 | 0.0% | 0.0% | 0.0% |
| unsatisfiable | 1 | 0.0% | 0.0% | 100.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 3 | 0.0% | 0.0% | 0.0% |
| c | 3 | 0.0% | 0.0% | 33.3% |
| go | 3 | 0.0% | 0.0% | 33.3% |
| javascript | 3 | 0.0% | 0.0% | 33.3% |
| python | 3 | 66.7% | 0.0% | 0.0% |
| rust | 3 | 0.0% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 6 | 16.7% | 0.0% | 0.0% |
| ledger | 6 | 0.0% | 0.0% | 0.0% |
| table | 6 | 16.7% | 0.0% | 50.0% |
