# Results

The public record behind the Agent Loop Index. Write these files with `alb submit`; do not edit
them by hand. `alb validate` checks the directory and runs on every pull request.

```
results/
  edition.json                         limits, harness and task list a ranked run must match
  <model-id>/model.json                the model and which of its profiles is ranked
  <model-id>/<profile>/run.json        how the run was made
  <model-id>/<profile>/attempts.jsonl  one line per attempt: outcome and loop verdict, no transcripts
```

- **`<model-id>`** names one set of weights. Each quantization is its own id, for example
  `gemma-4-e2b-qat-q4_0`; `base_model` in `model.json` links the quants of one model.
- **`<profile>`** names one set of serving settings, for example `none_think-off` or
  `repeat1.1_think-on`. A sweep over sampling parameters is several profiles of one model.
  A profile named `suite-<name>` (`suite-mcp`, `suite-repo`) holds a run of an opt-in suite: it is
  shown in the board's "Other suites" table, never ranked, and cannot be the ranked profile.

## model.json

| Field | |
|---|---|
| `id`, `name`, `organization` | required; `id` equals the directory name |
| `profile` | required; the profile that ranks on the board |
| `weights_repo`, `weights_file`, `revision`, `sha256` | where the exact weights are |
| `quant`, `format`, `params_b`, `base_model`, `kind`, `notes` | optional description |
| `loopsbench` | optional, unranked result on Microsoft's LoopsBench (`status`: `not_run`, `partial`, `complete`) |

## run.json

| Field | |
|---|---|
| `bench` | `version`, `edition` and git `commit` of this repository that produced the run |
| `server`, `harness`, `harness_version`, `hardware` | what served the model and what drove it |
| `sampling` | every request field forced during the run (temperature, penalties, reasoning switch, ...) |
| `limits` | `max_turns`, `max_tokens`, `context_window`, `attempt_timeout` |
| `memory` | optional: `weights_gb` (size of the weights) and `working_gb` (the server's memory beyond the weights at the run's context window), both in GB. Their sum is the memory shown on the board |
| `samples`, `seed`, `concurrency`, `tasks` | the shape of the run |
| `submitter`, `submitted`, `notes` | who added it and when |
