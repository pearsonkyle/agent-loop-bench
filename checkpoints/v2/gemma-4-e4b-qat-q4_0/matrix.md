# Serving matrix: gemma-4-e4b-qat-q4_0

Same tasks, same seeds per attempt; only the request fields of the profile change. `stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, `reasoning` = mean characters of reasoning per attempt (0 means thinking was really off).

| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning | s/attempt |
|---|---|---|---|---|---|---|---|---|---|---|
| none_think-off | 84 | 65% (55/84) | 0% (0/84) | 8% (7/84) | 1% (1/84) | 0.0% | 6 | 2921 | 3854 | 488.0 |
| repeat1.1_think-off | 28 | 57% (16/28) | 0% (0/28) | 4% (1/28) | 4% (1/28) | 0.0% | 6 | 2822 | 2142 | 688.8 |
| presence1.5_think-off | 28 | 61% (17/28) | 0% (0/28) | 4% (1/28) | 0% (0/28) | 0.0% | 5.5 | 3365 | 1927 | 515.4 |
| none_think-on | 28 | 71% (20/28) | 0% (0/28) | 4% (1/28) | 0% (0/28) | 0.0% | 6.5 | 3653 | 7927 | 520.2 |
| repeat1.1_think-on | 28 | 64% (18/28) | 0% (0/28) | 11% (3/28) | 4% (1/28) | 0.5% | 6.5 | 3647 | 8298 | 538.6 |
| presence1.5_think-on | 28 | 57% (16/28) | 0% (0/28) | 4% (1/28) | 0% (0/28) | 0.0% | 7 | 3813 | 8750 | 549.5 |

Pass rate by suite:

| profile | fresh | traps |
|---|---|---|
| none_think-off | 31/54 | 24/30 |
| repeat1.1_think-off | 8/18 | 8/10 |
| presence1.5_think-off | 10/18 | 7/10 |
| none_think-on | 11/18 | 9/10 |
| repeat1.1_think-on | 10/18 | 8/10 |
| presence1.5_think-on | 8/18 | 8/10 |

Pass rate by language (fresh suite):

| profile | bash | c | go | javascript | python | rust |
|---|---|---|---|---|---|---|
| none_think-off | 5/9 | 3/9 | 6/9 | 6/9 | 5/9 | 6/9 |
| repeat1.1_think-off | 1/3 | 0/3 | 2/3 | 1/3 | 3/3 | 1/3 |
| presence1.5_think-off | 1/3 | 1/3 | 2/3 | 2/3 | 2/3 | 2/3 |
| none_think-on | 2/3 | 1/3 | 2/3 | 2/3 | 2/3 | 2/3 |
| repeat1.1_think-on | 2/3 | 1/3 | 1/3 | 2/3 | 2/3 | 2/3 |
| presence1.5_think-on | 1/3 | 1/3 | 2/3 | 1/3 | 2/3 | 1/3 |

Pass rate by task family (fresh suite):

| profile | codec | ledger | table |
|---|---|---|---|
| none_think-off | 14/18 | 0/18 | 17/18 |
| repeat1.1_think-off | 2/6 | 1/6 | 5/6 |
| presence1.5_think-off | 5/6 | 0/6 | 5/6 |
| none_think-on | 5/6 | 0/6 | 6/6 |
| repeat1.1_think-on | 4/6 | 0/6 | 6/6 |
| presence1.5_think-on | 2/6 | 0/6 | 6/6 |
