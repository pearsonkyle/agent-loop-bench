# Agent loop benchmark: bonsai-2b-q2_0/none_think-on

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 3 | 0.0% [0, 56] | 0.0% [0, 56] | 33.3% | 33.3% | 20 | 1.00 / 1.00 | 1653 / 6946 |
| harness=pi | 3 | 0.0% [0, 56] | 0.0% [0, 56] | 33.3% | 33.3% | 20 | 1.00 / 1.00 | 1653 / 6946 |
| suite=fresh | 1 | 0.0% [0, 79] | 0.0% [0, 79] | 100.0% | 0.0% | 40 | 1.00 / 1.00 | 1666 / 22989 |
| suite=traps | 2 | 0.0% [0, 66] | 0.0% [0, 66] | 0.0% | 50.0% | 13 | 1.00 / 1.00 | 1650 / 4654 |

Attempts: 3 on 3 tasks (25 infra failures excluded). Steps spent inside loops: 0.0%. Loop onset (median step): n/a. Endings: {'turn_cap': 1, 'finished': 2}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 0 | 0 |
| cycle | 0 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 0.0% [0, 56]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| misleading-error | 1 | 0.0% | 0.0% | 0.0% |
| retry-control | 1 | 0.0% | 0.0% | 100.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 1 | 0.0% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 1 | 0.0% | 0.0% | 0.0% |
