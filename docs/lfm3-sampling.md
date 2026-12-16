# Does sampling stop LFM3-1.7B looping? What we measured

LFM3-1.7B loops more than any other model on the board: with Liquid's recommended sampling
(temperature 0.1, top_k 50) and reasoning off, 36% of its attempts loop and 26% stay stuck in
the loop. Before trying anything heavier, we checked whether a different sampling setting fixes
that.

**Short answer.** Raising the temperature to 0.7–1.0 roughly halves looping and keeps the pass
rate. Repetition, presence, frequency and DRY penalties at temperature 0.1 do not help. Even at
its best setting LFM3-1.7B still loops about twice as often as Gemma 4 E2B or E4B.

The ranked board entry stays at Liquid's temperature 0.1: every model is ranked at its vendor's
recommended sampling. The settings below are a side study and are not leaderboard rows.

## Setup

- Model: `LiquidAI/LFM3-1.7B-GGUF`, file `LFM3-1.7B-QAD-Q4_0.gguf`.
- Same tasks and limits as the ranked run: edition 0.1, the 28 `fresh` and `trap` tasks, pi
  0.73.1, 40 turns, 16384 tokens per reply, 131072-token context, 2-hour limit per attempt.
- Reasoning off, top_k 50 throughout. llama.cpp 9c003a9 on 4 CPU cores.
- One sample per task (28 attempts) for each setting except the baseline, which is the ranked
  run's three samples (84 attempts). Each single sample of the baseline lands at 39–43% pass and
  29–43% loop, so the 84-attempt figures are a fair reference.

## Results

| Setting | Attempts | Pass | Any loop | Stuck in a loop | Hit the turn cap |
|---|---|---|---|---|---|
| temperature 0.1 (ranked, Liquid's card) | 84 | 42% | 36% | 26% | 55% |
| temperature 0.1 + repetition penalty 1.1 | 28 | 39% | 21% | 18% | 57% |
| temperature 0.1 + presence penalty 1.5 | 28 | 39% | 21% | 14% | 57% |
| temperature 0.1 + DRY 0.8 | 28 | 32% | 21% | 18% | 57% |
| temperature 0.1 + frequency penalty 0.5 | 28 | 29% | 43% | 29% | 64% |
| temperature 0.7 | 28 | 39% | 18% | 4% | 46% |
| temperature 0.7 + repetition penalty 1.1 | 28 | 46% | 18% | 7% | 43% |
| temperature 0.7 + top_p 0.95 + min_p 0.05 | 28 | 46% | 18% | 0% | 32% |
| temperature 1.0 | 28 | 46% | 14% | 4% | 39% |

For comparison, Gemma 4 E2B and E4B QAT loop in 7% and 8% of their ranked attempts.

## Reading it

- **Temperature is what matters.** Near-greedy decoding at 0.1 keeps the model on the path it
  already took; once it repeats a call it tends to stay there until the turn cap. At 0.7–1.0 it
  more often breaks out, so fewer attempts end stuck and more finish.
- **Penalties at 0.1 trade looping for failure.** They cut the share that loops a little but do
  not raise the pass rate, and a frequency penalty makes things worse.
- **Reasoning helps more than sampling.** On the board, turning reasoning on at temperature 0.1
  raises the pass rate to 64–71%, though 29–39% of those attempts still loop.

## Limits

- 28 attempts per setting: a difference under about 20 points is within noise. Treat the order
  among the temperature 0.7–1.0 rows as unresolved.
- Reasoning off only, and one model. The sweep does not say how the same settings behave with
  reasoning on, or for LFM3-Omni-2B.

## Raw results

[`studies/lfm3-sampling/`](../studies/lfm3-sampling/) holds one folder per setting, each with
`attempts.jsonl` (same fields as `results/`) and `config.json` (the sampling sent to the server
and the limits). `summary.json` holds the table above.
