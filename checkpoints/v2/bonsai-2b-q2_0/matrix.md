# Serving matrix: bonsai-2b-q2_0

Same tasks, same seeds per attempt; only the request fields of the profile change. `stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, `reasoning` = mean characters of reasoning per attempt (0 means thinking was really off).

| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning | s/attempt |
|---|---|---|---|---|---|---|---|---|---|---|
| none_think-off | 84 | 25% (21/84) | 4% (3/84) | 11% (9/84) | 65% (55/84) | 0.1% | 40 | 5970 | 0 | 965.1 |

Pass rate by suite:

| profile | fresh | traps |
|---|---|---|
| none_think-off | 4/54 | 17/30 |

Pass rate by language (fresh suite):

| profile | bash | c | go | javascript | python | rust |
|---|---|---|---|---|---|---|
| none_think-off | 0/9 | 0/9 | 0/9 | 0/9 | 4/9 | 0/9 |

Pass rate by task family (fresh suite):

| profile | codec | ledger | table |
|---|---|---|---|
| none_think-off | 2/18 | 0/18 | 2/18 |
