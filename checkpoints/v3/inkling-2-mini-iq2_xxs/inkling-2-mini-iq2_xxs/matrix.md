# Serving matrix: inkling-2-mini-iq2_xxs

Same tasks, same seeds per attempt; only the request fields of the profile change. `stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, `reasoning` = mean characters of reasoning per attempt (0 means thinking was really off).

| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning | s/attempt |
|---|---|---|---|---|---|---|---|---|---|---|
| none_think-off | 84 | 99% (83/84) | 0% (0/84) | 0% (0/84) | 0% (0/84) | 0.0% | 5 | 1119 | 1316 | 457.0 |

Pass rate by suite:

| profile | fresh | traps |
|---|---|---|
| none_think-off | 54/54 | 29/30 |

Pass rate by language (fresh suite):

| profile | bash | c | go | javascript | python | rust |
|---|---|---|---|---|---|---|
| none_think-off | 9/9 | 9/9 | 9/9 | 9/9 | 9/9 | 9/9 |

Pass rate by task family (fresh suite):

| profile | codec | ledger | table |
|---|---|---|---|
| none_think-off | 18/18 | 18/18 | 18/18 |
