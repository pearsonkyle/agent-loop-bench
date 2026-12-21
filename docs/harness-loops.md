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
