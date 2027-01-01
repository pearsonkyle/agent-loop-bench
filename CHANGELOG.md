# Changelog

The package version follows semantic versioning. The *edition* (`results/edition.json`) is
separate: it changes only when scores stop being comparable.

## 0.13.1

Edition 0.1: scores and ranks are unchanged.

- `scripts/harbor/run_matrix.sh` runs one served model through all five harnesses with several
  attempts, and `docs/gpu-handoff.md` describes how to repeat the Terminal-Bench comparison on a GPU.

## 0.13.0

Edition 0.1: board scores and ranks are unchanged.

- **Terminal-Bench, second round:** our own runs now cover Gemma 4 E4B, LFM3-1.7B and Dory2.0-4B
  (k=2) under pi, goose, mini-swe-agent, opencode and squishy, 105 trials in all.
- **opencode rerun:** its session-naming request is now off, because on a one-request-at-a-time
  server it held up the task. The new opencode rows replace the first round's, and they withdraw
  the earlier reading that opencode gets fewer steps than the other harnesses.
- Fix: `alb harness-board local` counted a harness that timed out while installing as a trial that
  hit its time limit. It now counts it as an error.

## 0.12.0

- **Harness comparison:** `alb harness-board compare` pairs another harness's run of the board's
  tasks with the same models' pi attempts. The Harnesses page has a new section for it, showing the
  spread of pi's three runs next to the other harness.
- **First comparison:** goose against pi for Gemma 4 E4B, LFM3-1.7B and Dory2.0-4B (k=2). Only
  LFM3-1.7B differs clearly: it solved 7 of 28 under goose and 11–12 under pi.
- No change to tasks, limits, detectors or scores (edition 0.1).

## 0.11.1

Edition 0.1: scores and ranks are unchanged.

- Fix: the `goose`, `opencode` and `squishy` harnesses failed every attempt when installed under
  `/tmp`, which the attempt sandbox hides. Their install (the program, its virtualenv or
  `node_modules`, and a symlink to it) now stays readable, as pi's already did.
- Docs: removed two statements that were no longer true (the proxy passes streamed replies on as
  they arrive; the `mcp` and `repo` suites have published results).
- Results: Dory2.0-4B at k=2 now has three samples per task.

## 0.11.0

Edition 0.1: scores and ranks are unchanged.

- New harness `goose`: the goose CLI (`goose run`, developer extension: shell, edit, write, tree,
  read_image, load_skill) against the local endpoint, through its OpenAI provider. Each attempt
  gets its own HOME; session naming is off, so its tool-less naming request does not count as a
  turn. goose's own loop guard (`--max-tool-repetitions`) stays off, because loops are what the
  benchmark measures. Point `GOOSE_CLI` at the binary if it is not on PATH.

## 0.10.0

Edition 0.1: scores and ranks are unchanged.

- `alb harness-board local <job folders>` scores your own Harbor run (new module `harbor_jobs`):
  one row per model and harness with solved, looped, stuck, timed-out and step counts, and each
  trial's outcome.
- The Harnesses page has a second table for our Terminal-Bench 2.1 run: Gemma 4 E4B and
  LFM3-1.7B in pi, mini-swe-agent, opencode and squishy, 7 tasks, one attempt each
  (`results/_external/terminal-bench-local.json`).
- `scripts/harbor/`: a Harbor agent for squishy and the commands used for the run.

## 0.9.0

Edition 0.1: scores and ranks are unchanged.

- New harness `opencode`: the OpenCode CLI (`opencode run`) against the local endpoint. Offline,
  OpenCode hangs at startup fetching its model catalogue, so the adapter turns that and its other
  startup downloads off, and disables the title agent so its naming request is not counted as a turn.
- `mini-swe` works with mini-swe-agent 3.x, which refuses to start without `model.context_window`
  for a model LiteLLM does not know.

- `alb harness-board scan` and `alb harness-board summary` score the trajectories that the
  [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard) publishes
  (Harbor's ATIF format, new module `atif`) with this benchmark's loop detector, and reduce them to
  one row per harness and benchmark: tool-call loop rate, stuck rate and pass rate of one attempt,
  with 95% intervals.
- The Space has a new **Harnesses** page built from `results/_external/harness-leaderboard.json`:
  33,128 trials of 25 harnesses on Terminal-Bench 2.1 and DeepSWE v1.1 (that board's release
  v0.1.20, attempt 1). Method and limits: [docs/harness-loops.md](docs/harness-loops.md).
- The page switch wraps on narrow screens instead of overflowing.
- New harness `squishy`: the [squishy](https://github.com/pearsonkyle/squishy) CLI, run as
  `squishy --yolo --no-sessions -m <prompt>` with the attempt's turn cap, context window and reply
  cap. Found with `python -m squishy`, or set `SQUISHY_CLI` to a command line. Each attempt gets its
  own `HOME`, and proxy and CA-bundle variables are dropped because the endpoint is the local
  logging proxy and the attempt's sandbox can hide the bundle file. No MCP support.

## 0.8.0

Edition 0.1: scores and ranks are unchanged.

- Weight-edited models can be submitted: `model.json` takes an optional `edit` block (method,
  why, which layers and modules changed and how, the data used, links to a write-up and code) and
  must then name the unedited model in `base_model`. `alb validate` checks it.
- The Space has a new **Edits** page listing each edited model's changes next to the unedited
  model's results; edited models carry a "weight-edited" tag on the board. The dataset's
  leaderboard table gains `edited`, `edit_method`, `edit_layers`, `edit_summary` and `edit_report`.

## 0.7.0

Edition 0.1: scores and ranks are unchanged.

- Runs of the opt-in suites can be published: submit one under the profile name `suite-<name>`
  (`suite-mcp`, `suite-repo`). The Space lists them in an "Other suites" table, the dataset in
  `suites.parquet`. They are left out of the ranking, the main table and the sampling-profile
  comparison, and `alb validate` refuses one as a model's ranked profile.

## 0.6.0

Edition 0.1: scores are unchanged and existing results stay valid. The default run
(`--suite fresh,traps`) executes the same 28 tasks as before; the two suites below run only when
asked for and are not part of the edition or the board.

- `--suite mcp`: 12 tasks done through the tools of a mock MCP server (an issue tracker, a
  read-only SQL database, a documentation site). The server is part of the package
  (`python -m agent_loop_bench.mcp_server`, standard library only) and gives the same answers every
  time. Five tasks are loop traps in tool form: a permission error that never goes away, a search
  that has no result, a cursor that never advances, an update refused for a stated reason, and a
  rate limit where retrying is correct.
- The `bare` harness offers the server's tools as `mcp__<server>__<tool>` next to its four
  workspace tools; `openai-agents` connects through the SDK's stdio MCP client. Harnesses without
  MCP support are reported as unsupported for these tasks (in the run log, `config.json`,
  `summary.json` and `report.md`) and get no attempts for them.
- `--suite repo`: 8 small multi-file repositories in Python and JavaScript where the fix needs
  two to four files read. They need only `python3` and `node`.
- `alb suite {traps,mcp,repo} --out DIR --check` writes a suite and verifies it: every task fails
  as shipped and passes with its reference solution. `alb harnesses` says which harnesses can run
  the `mcp` suite.

## 0.5.0

Edition 0.1: scores are unchanged and existing results stay valid.

- The README tables and the dataset card show the 95% interval of every rate
  (`65% [50–80] (55/84)`), the same task-resampled interval the dataset and the board already
  carried, so a run of 28 attempts is not read as more precise than it is.
- `LICENSE` (MIT), matching the package metadata.

## 0.4.0

Edition 0.1: scores are unchanged and existing results stay valid.

- Reasoning is measured: tokens of reasoning per reply (the server's own count when it gives one,
  else the reply's output tokens split by characters), the longest single reply, the share of all
  output tokens, and how often a reply ran out of thinking budget (cut at `max_tokens` before any
  answer or tool call). In the run report, the serving matrix, the dataset and the board.
- All published results carry the new fields, recomputed from their saved trajectories.

## 0.3.0

Edition 0.1: scores are unchanged and existing results stay valid.

- `alb monitor fit` / `alb monitor eval`: a classifier fitted on finished runs that says, during a
  session, how likely the next step is to repeat a call for nothing (`churn`) or the session to
  run out of turns or time (`lost`). It uses only what a harness can count, so it works for any
  model, and a monitor fitted on one model can be scored on another.

## 0.2.0

Edition 0.1: scores are unchanged and existing results stay valid.

- Runs can record their memory use (`alb submit --weights-gb --working-gb`); the board, the
  dataset and the README table show it.
- New figure `docs/memory.svg`: solved, stuck in a loop and did not finish against memory.
- The edition is now set on its own (`EDITION` in `version.py`) instead of being derived from the
  package version; `alb submit` takes `--bench-edition` for runs stamped by hand.
- Results: Inkling 2 Mini IQ2_XXS (full run), memory figures for all three models.

## 0.1.0

First edition: 18 generated coding tasks and 10 loop traps, the pi harness, the loop detectors,
`alb run / submit / validate / publish`, and the Agent Loop Index board.
