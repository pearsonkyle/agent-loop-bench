# Bilingual MCP pilot · 17 December 2026

We tested the deployed LFM3 Omni 2B and Gemma 4 E2B IQ4_XS translator decoders
on the same 12 requests per language. Each model ran alone, with training suspended.
This is one greedy sample per task. Treat differences as diagnostic leads.
The measurements describe tool use, not translation or pronunciation quality.

| Model | Language | Passed | Loops | Stuck | Repeated clause | Rejected | Calls | Output tokens | Seconds | Both languages |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| lfm | en | 6/12 | 1 | 1 | 0 | 0 | 51 | 2236 | 54.6 | 3/12 |
| lfm | zh-Hans | 3/12 | 2 | 2 | 0 | 1 | 49 | 2405 | 56.0 | 3/12 |
| gemma | en | 7/12 | 0 | 0 | 0 | 0 | 31 | 1133 | 29.7 | 6/12 |
| gemma | zh-Hans | 8/12 | 0 | 0 | 0 | 0 | 31 | 1242 | 26.4 | 6/12 |

Gemma passed eight Chinese requests and seven English requests, with six in common.
It solved the two-document lookup and issue relabeling only in Chinese. The schema
lookup worked only in English. Neither language triggered a detected loop.

LFM passed three requests in both languages. It handled a temporary rate limit,
the two-document lookup and relabeling only in English. In Chinese, a database query
repeated inside a malformed tool argument. The server rejected it and omitted final
usage, so Chinese tokens and calls are lower bounds. The unsuccessful attempt counts.
An earlier exploratory run hit the same rejection. We reran both models after fixing
the accounting. Only the matched reruns are included here.

Seconds sum the recorded attempt times. English ran first, so cache and thermal effects
may affect cross-language timings. A 32K capacity does not imply a 32K prompt.
These numbers do not enter the English Agent Loop Index.

See the [protocol and commands](../../../docs/bilingual.md), [LFM outcomes](lfm.json)
and [Gemma outcomes](gemma.json). The JSON files contain per-task outcomes, seeds,
protocol and executable hashes, and weight hashes. Source revision `807a287`.
