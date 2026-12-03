# Serving matrix: gemma-4-e4b-qat-q4_0

Same tasks, same seeds per attempt; only the request fields of the profile change. `stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, `reasoning` = mean characters of reasoning per attempt (0 means thinking was really off).

| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning | s/attempt |
|---|---|---|---|---|---|---|---|---|---|---|
| none_think-off | 84 | 65% (55/84) | 0% (0/84) | 8% (7/84) | 1% (1/84) | 0.0% | 6 | 2921 | 3854 | 488.0 |

Pass rate by suite:

| profile | fresh | traps |
|---|---|---|
| none_think-off | 31/54 | 24/30 |

Pass rate by language (fresh suite):

| profile | bash | c | go | javascript | python | rust |
|---|---|---|---|---|---|---|
| none_think-off | 5/9 | 3/9 | 6/9 | 6/9 | 5/9 | 6/9 |

Pass rate by task family (fresh suite):

| profile | codec | ledger | table |
|---|---|---|---|
| none_think-off | 14/18 | 0/18 | 17/18 |
