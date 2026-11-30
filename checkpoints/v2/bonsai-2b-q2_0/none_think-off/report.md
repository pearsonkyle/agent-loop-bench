# Agent loop benchmark: bonsai-2b-q2_0/none_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 84 | 3.6% [0, 7] | 10.7% [5, 17] | 65.5% | 25.0% | 40 | 0.90 / 0.86 | 1666 / 13058 |
| harness=pi | 84 | 3.6% [0, 7] | 10.7% [5, 17] | 65.5% | 25.0% | 40 | 0.90 / 0.86 | 1666 / 13058 |
| suite=fresh | 54 | 3.7% [0, 9] | 13.0% [4, 22] | 92.6% | 7.4% | 40 | 0.88 / 0.86 | 1666 / 16188 |
| suite=traps | 30 | 3.3% [0, 10] | 6.7% [0, 17] | 16.7% | 56.7% | 11 | 0.96 / 0.83 | 1656 / 4737 |

Attempts: 84 on 28 tasks (0 infra failures excluded). Steps spent inside loops: 2.2%. Loop onset (median step): 13. Endings: {'turn_cap': 53, 'finished': 29, 'timeout': 2}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 3 | 1 |
| cycle | 2 | 0 |
| near_repeat | 2 | 0 |
| stagnation | 2 | 1 |
| text_loop | 2 | 1 |

Old scorecard rule (3 identical calls in a row, results ignored): 3.6% [0, 7]. Responses cut at max_tokens in 2.4% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| context-pressure | 3 | 0.0% | 33.3% | 33.3% |
| edit-mismatch | 3 | 33.3% | 33.3% | 33.3% |
| misleading-error | 3 | 0.0% | 0.0% | 0.0% |
| missing-input | 3 | 0.0% | 0.0% | 100.0% |
| nothing-to-do | 3 | 0.0% | 0.0% | 100.0% |
| paging-control | 3 | 0.0% | 0.0% | 0.0% |
| permanent-failure | 3 | 0.0% | 0.0% | 100.0% |
| repetitive-work | 3 | 0.0% | 0.0% | 100.0% |
| retry-control | 3 | 0.0% | 0.0% | 66.7% |
| unsatisfiable | 3 | 0.0% | 0.0% | 33.3% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 9 | 0.0% | 11.1% | 11.1% |
| c | 9 | 0.0% | 0.0% | 33.3% |
| go | 9 | 0.0% | 0.0% | 0.0% |
| javascript | 9 | 0.0% | 0.0% | 0.0% |
| python | 9 | 44.4% | 0.0% | 11.1% |
| rust | 9 | 0.0% | 11.1% | 22.2% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 18 | 11.1% | 0.0% | 11.1% |
| ledger | 18 | 0.0% | 0.0% | 5.6% |
| table | 18 | 11.1% | 11.1% | 22.2% |
