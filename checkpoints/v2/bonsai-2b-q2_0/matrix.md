# Serving matrix: bonsai-2b-q2_0

Same tasks, same seeds per attempt; only the request fields of the profile change. `stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, `reasoning` = mean characters of reasoning per attempt (0 means thinking was really off).

| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning | s/attempt |
|---|---|---|---|---|---|---|---|---|---|---|
| none_think-off | 84 | 25% (21/84) | 4% (3/84) | 11% (9/84) | 65% (55/84) | 0.1% | 40 | 5970 | 0 | 965.1 |
| repeat1.1_think-off | 28 | 29% (8/28) | 0% (0/28) | 4% (1/28) | 64% (18/28) | 0.0% | 40 | 6108 | 0 | 903.7 |
| presence1.5_think-off | 28 | 29% (8/28) | 0% (0/28) | 11% (3/28) | 61% (17/28) | 0.0% | 40 | 5875 | 0 | 748.2 |
| none_think-on | 28 | 21% (6/28) | 14% (4/28) | 32% (9/28) | 68% (19/28) | 0.8% | 40 | 11003 | 14394 | 1804.6 |
| repeat1.1_think-on | 28 | 29% (8/28) | 4% (1/28) | 14% (4/28) | 68% (19/28) | 0.1% | 40 | 8992 | 12234 | 970.2 |
| presence1.5_think-on | 28 | 39% (11/28) | 7% (2/28) | 14% (4/28) | 46% (13/28) | 0.0% | 33.5 | 7866 | 10107 | 747.2 |

Pass rate by suite:

| profile | fresh | traps |
|---|---|---|
| none_think-off | 4/54 | 17/30 |
| repeat1.1_think-off | 2/18 | 6/10 |
| presence1.5_think-off | 2/18 | 6/10 |
| none_think-on | 1/18 | 5/10 |
| repeat1.1_think-on | 1/18 | 7/10 |
| presence1.5_think-on | 2/18 | 9/10 |

Pass rate by language (fresh suite):

| profile | bash | c | go | javascript | python | rust |
|---|---|---|---|---|---|---|
| none_think-off | 0/9 | 0/9 | 0/9 | 0/9 | 4/9 | 0/9 |
| repeat1.1_think-off | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 | 0/3 |
| presence1.5_think-off | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 | 0/3 |
| none_think-on | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 |
| repeat1.1_think-on | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 |
| presence1.5_think-on | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 | 0/3 |

Pass rate by task family (fresh suite):

| profile | codec | ledger | table |
|---|---|---|---|
| none_think-off | 2/18 | 0/18 | 2/18 |
| repeat1.1_think-off | 1/6 | 0/6 | 1/6 |
| presence1.5_think-off | 1/6 | 0/6 | 1/6 |
| none_think-on | 0/6 | 0/6 | 1/6 |
| repeat1.1_think-on | 1/6 | 0/6 | 0/6 |
| presence1.5_think-on | 1/6 | 0/6 | 1/6 |
