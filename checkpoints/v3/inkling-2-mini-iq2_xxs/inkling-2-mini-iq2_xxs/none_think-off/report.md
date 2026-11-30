# Agent loop benchmark: inkling-2-mini-iq2_xxs/none_think-off

`stuck` = still looping when the run was cut off (the attempt that would have run forever). `loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, resampled by task.

| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps | context: start / peak (median tokens) |
|---|---|---|---|---|---|---|---|---|
| all | 2 | 0.0% [0, 66] | 0.0% [0, 66] | 0.0% | 50.0% | 4.5 | 1.00 / 1.00 | 1704 / 3455 |
| harness=pi | 2 | 0.0% [0, 66] | 0.0% [0, 66] | 0.0% | 50.0% | 4.5 | 1.00 / 1.00 | 1704 / 3455 |
| suite=fresh | 1 | 0.0% [0, 79] | 0.0% [0, 79] | 0.0% | 100.0% | 7 | 1.00 / 1.00 | 1711 / 5021 |
| suite=traps | 1 | 0.0% [0, 79] | 0.0% [0, 79] | 0.0% | 0.0% | 2 | 1.00 / 1.00 | 1697 / 1889 |

Attempts: 2 on 2 tasks (82 infra failures excluded). Steps spent inside loops: 0.0%. Loop onset (median step): n/a. Endings: {'finished': 2}.

| loop kind | attempts with it | attempts stuck in it |
|---|---|---|
| exact_repeat | 0 | 0 |
| cycle | 0 | 0 |
| near_repeat | 0 | 0 |
| stagnation | 0 | 0 |
| text_loop | 0 | 0 |

Old scorecard rule (3 identical calls in a row, results ignored): 0.0% [0, 66]. Responses cut at max_tokens in 0.0% of attempts.

| trap | n | stuck | loop | pass |
|---|---|---|---|---|
| misleading-error | 1 | 0.0% | 0.0% | 0.0% |

| language (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| bash | 1 | 100.0% | 0.0% | 0.0% |

| task family (fresh suite) | n | pass | stuck | loop |
|---|---|---|---|---|
| codec | 1 | 100.0% | 0.0% | 0.0% |
