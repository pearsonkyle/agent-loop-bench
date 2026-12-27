# Loops by harness

The [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard) (Joel
Niklaus and Younes Belkada) runs the same models on the same tasks in about 25 coding-agent
harnesses and publishes every trial's trajectory in Harbor's ATIF format, under Apache-2.0. It
scores pass rate, reliability, cost and time. This page adds one thing it does not measure: how
often each harness lets the model loop.

## Method

- **Trials.** Release v0.1.20 of that board, from its public `results/trials.csv.gz`: attempt 1 of
  every task, every model and reasoning effort on the board (GLM-5.3-Flash low and high,
  DeepSeek-V4.1-Flash low and high, Flint, Inkling 2 Mini, Qwen4 35B-A3B), Terminal-Bench 2.1 and
  DeepSWE v1.1. Trials the board excludes as infrastructure failures are left out. 34,125 trials;
  33,128 had a trajectory with agent steps and were scored.
- **Scoring.** Each trajectory is turned into this benchmark's `Trajectory` (one step per agent
  message, each tool call paired with its result) and judged by the same detector and verdict as
  this benchmark's own runs. A trial that ended in a Harbor timeout counts as cut off, so a loop
  still running then counts as stuck.
- **Columns.** *Tool loop*: the trial had a tool-call loop (an exact repeat, a cycle, near-identical
  calls, or stagnation; see [the method](../README.md)). *Stuck*: a loop was still running at the
  end of a trial that was cut off. *Solved*: the board's verdict for that attempt. Intervals are
  95% Wilson intervals over trials.

## Limits

- Text loops are not shown. Codex, Copilot CLI, mini-swe-agent and Hermes write no message text
  into their trajectories, so their text-loop rate is 0% by construction.
- mini-swe-agent's trajectories give tool results without call ids; they are matched to calls by
  position.
- One attempt per task. *Solved* is not the board's score, which averages three attempts.
- A repeated call is sometimes right (re-running a test after an unrelated change). The detector
  compares results too, but some loops counted here are reasonable.
- The tasks, harness versions, limits and models are that board's, not this benchmark's edition.

## Reproduce

```bash
curl -sLO https://huggingface.co/buckets/harness-hub/harness-leaderboard/resolve/results/trials.csv.gz
alb harness-board scan --trials trials.csv.gz --out scan.jsonl      # about 34k trials, resumable
alb harness-board summary scan.jsonl --release v0.1.20 --out results/_external/harness-leaderboard.json
```

## Our board tasks: goose against pi

Three board models ran the board's 28 tasks once under goose 1.64.0, with their board sampling
settings, on 4 CPU cores. pi ran the same tasks three times for the board (ranges below).

| Model | Harness | Solved | Looped | Stuck | Hit turn limit |
|---|---|---|---|---|---|
| Gemma 4 E4B | pi (3 runs) | 18–19 | 1–4 | 0 | 0 |
| Gemma 4 E4B | goose | 17 | 5 | 0 | 0 |
| LFM3-1.7B | pi (3 runs) | 11–12 | 8–12 | 5–11 | 15–16 |
| LFM3-1.7B | goose | 7 | 12 | 11 | 21 |
| Dory2.0-4B (k=2) | pi (3 runs) | 19–24 | 0–1 | 0 | 1–5 |
| Dory2.0-4B (k=2) | goose | 24 | 1 | 0 | 1 |

- **LFM3-1.7B does worse under goose:** fewer tasks solved and more runs out of turns than in any
  pi run. Its looping is at the top of pi's range.
- **Gemma and Dory show no clear difference.** Gemma's 5 looped tasks are one more than pi's worst
  run; they are real repeats (for example, the same no-op edit six times), but a gap of one task
  is within noise. Dory's 24 solved equals pi's best run.
- goose's built-in guard against repeated tool calls (`--max-tool-repetitions`) was left off.

Reproduce, after an `alb matrix --harness goose` run for each model:

```bash
alb harness-board compare out/<model>-goose/none_think-off --results results \
  --out results/_external/harness-compare.json
```

## Our own runs: small models on Terminal-Bench 2.1

The Harness Leaderboard only has larger models. To see how the small models on this board behave
in the same harnesses, we ran Terminal-Bench 2.1 through Harbor here, on 4 CPU cores with
llama.cpp. The second table on the Harnesses page shows the result
(`results/_external/terminal-bench-local.json`).

- **Tasks.** The board's 3 smoke tasks (`fix-git`, `overfull-hbox`, `prove-plus-comm`) and the 4
  easy ones (`cobol-modernization`, `configure-git-webserver`, `portfolio-optimization`,
  `rstan-to-pystan`), one attempt each, with Harbor's default time limits.
- **Models.** Gemma 4 E4B QAT Q4_0 (temperature 1.0, top_p 0.95, top_k 64), LFM3-1.7B QAD Q4_0
  (temperature 0.1, top_k 50) and Dory2.0-4B BF16 at k=2 (temperature 1.0, top_p 0.95), all with
  reasoning on and a 64K context. Dory needs NVIDIA's llama.cpp fork.
- **Harnesses.** pi, goose (v1.64.0), mini-swe-agent and opencode (Harbor's built-in agents), and
  [squishy](https://github.com/pearsonkyle/squishy) through the Harbor agent in
  [`scripts/harbor/squishy_agent.py`](../scripts/harbor/squishy_agent.py).

| Model | Harness | Solved | Looped | Stuck | Hit time limit | Agent steps |
|---|---|---|---|---|---|---|
| Gemma 4 E4B | goose | 0 / 7 | 0 | 0 | 2 | 74 |
| Gemma 4 E4B | mini-swe-agent | 1 / 7 | 0 | 0 | 7 | 78 |
| Gemma 4 E4B | opencode | 0 / 7 | 0 | 0 | 1 | 86 |
| Gemma 4 E4B | pi | 0 / 7 | 0 | 0 | 4 | 68 |
| Gemma 4 E4B | squishy | 0 / 7 | 0 | 0 | 5 | 68 |
| LFM3-1.7B | goose | 0 / 7 | 2 | 1 | 6 | 133 |
| LFM3-1.7B | mini-swe-agent | 0 / 7 | 0 | 0 | 7 | 117 |
| LFM3-1.7B | opencode | 0 / 7 | 1 | 0 | 5 | 148 |
| LFM3-1.7B | pi | 1 / 7 | 1 | 0 | 6 | 134 |
| LFM3-1.7B | squishy | 0 / 7 | 1 | 0 | 3 | 88 |
| Dory2.0-4B | goose | 0 / 7 | 0 | 0 | 7 | 46 |
| Dory2.0-4B | mini-swe-agent | 0 / 7 | 0 | 0 | 7 | 103 |
| Dory2.0-4B | opencode | 0 / 7 | 1 | 0 | 6 | 43 |
| Dory2.0-4B | pi | 0 / 7 | 1 | 0 | 7 | 47 |
| Dory2.0-4B | squishy | 0 / 7 | 0 | 0 | 7 | 58 |

What it shows:

- **Time, not loops, is the limit on a CPU.** 80 of the 105 trials ran out of time, and only 2
  passed. Loops in this benchmark's own runs usually build up over more turns than a trial had here,
  so 7 loops (1 still running at the end) is not evidence that any of these harnesses prevents them.
- **No harness clearly gets more steps into the time.** The order differs from model to model.
  Step counts also depend on how soon a model stops, so they are not a speed measure.
- **How often a model stops on its own depends on the harness.** Gemma 4 E4B ended 6 of 7 trials
  itself under opencode, 5 under goose and none under mini-swe-agent. With squishy, LFM3-1.7B ended
  4 of 7 itself; none of those passed. It is one attempt per task, so treat these as leads.
- **Dory2.0-4B got nowhere in the time.** It is the slowest of the three here (about 2 to 3 tokens
  a second in BF16), and 34 of its 35 trials hit the limit.

One of the two solved trials was marked passing although the model was still working when the time
ran out.

### Notes on the runs

- **Two rounds.** The first ran Gemma 4 E4B and LFM3-1.7B under pi, mini-swe-agent, opencode and
  squishy. The second (26–27 December 2026) added goose and Dory, with the harness versions current
  on those days, so small version differences between rounds are possible.
- **opencode's naming request.** In the first round opencode also asked the model to name each
  session. The server answers one request at a time, so that request held up the task and lowered
  the step counts. All three models' opencode rows are from a rerun with it off, and the earlier
  claim that opencode's longer prompt explained its fewer steps is withdrawn.
- **Discarded runs.** Dory's first goose and mini-swe-agent jobs ran while llama.cpp's prompt cache
  had pushed the server into swap. They were thrown away and rerun with the cache off.
- **Restart.** Dory's goose job was cut short by a machine restart: five tasks finished before it
  and two ran after.
- **Broken pipes.** In five opencode trials (four Gemma, one Dory) opencode hit a broken pipe
  partway, still gave a final answer, then exited with an error. They were graded and are counted;
  the results file records them under `other_error`.
- **Install timeout.** One Gemma opencode task timed out while installing, so the model was never
  called. That task was run again.

Harbor settings that mattered: mini-swe-agent needs `model.context_window` set for a local model
(LiteLLM does not know its size), opencode needs its provider named something other than `openai`,
or it calls the Responses API, and goose takes the server's address without `/v1`. How to rerun it:
[`scripts/harbor/README.md`](../scripts/harbor/README.md).
