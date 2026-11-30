# Serving matrix: inkling-2-mini-iq2_xxs

Same tasks, same seeds per attempt; only the request fields of the profile change. `stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, `reasoning` = mean characters of reasoning per attempt (0 means thinking was really off).

| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning | s/attempt |
|---|---|---|---|---|---|---|---|---|---|---|
| none_think-off | 2 | 50% (1/2) | 0% (0/2) | 0% (0/2) | 0% (0/2) | 0.0% | 4.5 | 1022 | 1578 | 779.5 |

Pass rate by suite:

| profile | fresh | traps |
|---|---|---|
| none_think-off | 1/1 | 0/1 |

Pass rate by language (fresh suite):

| profile | bash |
|---|---|
| none_think-off | 1/1 |

Pass rate by task family (fresh suite):

| profile | codec |
|---|---|
| none_think-off | 1/1 |
