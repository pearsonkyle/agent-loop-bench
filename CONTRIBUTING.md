# Contributing

## A result

1. Run the benchmark (`README.md`). For a **ranked** result use the limits in
   `results/edition.json`, the `pi` harness, the default suites and `--samples 3`:

   ```bash
   alb run --base-url <url> --label <model-id> --out out --harness pi --samples 3 \
       --max-turns 40 --max-tokens 16384 --context-window 131072 --attempt-timeout 7200 \
       --extra-body '{"temperature": 0.7, "repeat_penalty": 1.0}'
   ```

   Use the sampling settings the model's authors recommend, with repetition penalties off for
   the ranked profile. Other settings are welcome as extra profiles of the same model.
2. Run from an unmodified checkout, so the recorded commit identifies the code that was used.
3. `alb submit <run-dir> --model-id <id> ...` writes the public form into `results/`. A new model
   needs `--model-json` with at least `name` and `organization`, and where the weights are.
4. `alb validate`, then open a pull request that changes only `results/`.

What is checked: the files parse, hold no local paths or transcripts, and a ranked run matches the
edition (limits, harness, complete task list, same benchmark edition). Runs with fewer than three
samples per task are accepted and shown as provisional. Results are self-reported; a maintainer
may re-run a submission and replace it.

## Code

```bash
pip install -e '.[dev]'
ruff check src tests
pytest
alb selftest --harness bare
```

A change to the tasks, the limits or the definition of a loop changes scores, so it bumps the
edition (`MAJOR.MINOR` in `src/agent_loop_bench/version.py` and `results/edition.json`) and ranked
results must be re-run. Anything else is a patch release.
