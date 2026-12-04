# Changelog

The package version follows semantic versioning. The *edition* (`results/edition.json`) is
separate: it changes only when scores stop being comparable.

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
