# Contributing

Everyone is welcome to add numbers and to improve the benchmark. The most useful contributions,
roughly in order:

1. [A result for a model that is not on the board](#add-a-result)
2. [Another quantization or other sampling settings for a model that is](#add-a-quantization-or-a-sampling-sweep)
3. [A new loop trap or coding task family](#add-tasks)
4. [A new agent harness](#add-a-harness)
5. [A translation of the leaderboard page](#add-a-translation)
6. Bug reports: open an issue with the command you ran and the `report.md` of the run.

Set up once:

```bash
git clone https://github.com/<you>/agent-loop-bench && cd agent-loop-bench    # your fork
pip install -e '.[dev]'
npm i -g @mariozechner/pi-coding-agent
alb selftest --harness bare,pi     # must pass before you spend hours on a run
```

## Add a result

**1. Run it.** A ranked result uses the limits in `results/edition.json`, the `pi` harness, the
default task suites and three samples per task:

```bash
alb run --base-url <url> --label <model-id> --out out --harness pi --samples 3 \
    --max-turns 40 --max-tokens 16384 --context-window 131072 --attempt-timeout 7200 \
    --extra-body '{"temperature": 0.7, "top_p": 0.8, "repeat_penalty": 1.0}'
```

- Use the sampling settings the model's authors recommend, with repetition penalties off.
- Serve the model with the context window above; a smaller one changes the result.
- Run from an unmodified checkout, so the recorded commit identifies the code that was used.
- Run on Linux as root in a throwaway container or VM so every attempt is sandboxed. The agent
  executes whatever the model writes.
- A run can take from an hour on a GPU to days on a CPU. It resumes when you repeat the command.

**2. Describe the model** in a small JSON file (only needed the first time a model id appears):

```json
{
  "name": "My Model 7B",
  "organization": "Who made it",
  "weights_repo": "org/my-model-7b-gguf",
  "weights_file": "my-model-7b-Q4_K_M.gguf",
  "sha256": "<sha256 of the file you ran>",
  "quant": "Q4_K_M",
  "format": "gguf",
  "params_b": 7.0,
  "base_model": "org/my-model-7b"
}
```

**3. Put it in `results/`:**

```bash
alb submit out/<model-id> --model-id my-model-7b-q4_k_m --profile none_think-off --model-json model.json \
    --server "llama.cpp <commit or release>" --harness-version "pi <version>" \
    --hardware "RTX 4090" --submitter <your GitHub name> \
    --weights-gb 4.4 --working-gb 2.1
alb validate
```

The two memory flags are optional and put the model on the memory figure. `--weights-gb` is the
size of the weights file. `--working-gb` is what the server holds beyond the weights with the
run's context window loaded: for llama.cpp on CPU, `RssAnon` of the `llama-server` process
(`grep RssAnon /proc/<pid>/status`); on a GPU, memory in use minus the weights.

`submit` writes only public fields (no file paths, endpoint, or transcripts) and refreshes the
figure and tables in `README.md`.

**4. Open a pull request** with the changes under `results/`, `README.md` and `docs/`.
Merging it rebuilds the leaderboard.

Naming: `<model-id>` is lower-case `name-size-quant` (`gemma-4-e2b-qat-q4_0`); `<profile>` is
`<penalty>_think-<on|off|default>` for the standard grid (`none_think-off`, `repeat1.1_think-on`)
or a short name of your own for anything else (`t0.2-topk40`).

### What is accepted

- The files pass `alb validate`, and a ranked run matches the edition: same limits, harness,
  complete task list, same benchmark edition.
- Fewer than three samples per task is accepted and shown as provisional.
- Results are self-reported. A maintainer may ask for the full run directory (the transcripts
  under `trajectories/`), re-run a submission, or replace it. Keep your run directory.
- One model id has one ranked profile. To change which profile ranks, say why in the pull request.

## Add a quantization or a sampling sweep

- **Another quantization** is a new `<model-id>` with the same `base_model`, submitted as above.
- **Other sampling settings** are extra profiles of an existing model id. `alb matrix` runs a grid
  in one go and writes one directory per profile; submit each with `--profile`:

  ```bash
  alb matrix --base-url <url> --label <model-id> --out out --harness pi --samples 3 \
      --max-turns 40 --max-tokens 16384 --max-tokens-think 16384 --context-window 131072 --attempt-timeout 7200 \
      --sampling '{"temperature": 0.7, "top_p": 0.8}' --penalties none,repeat=1.1,presence=1.5 --thinking off,on
  for p in out/<model-id>/*_think-*; do
    alb submit "$p" --model-id <model-id> --server "..." --harness-version "..." --submitter <you>
  done
  ```

  Extra profiles do not rank, so they may use fewer samples.

## Add a weight-edited model

A model whose weights were changed after release (to make it loop less, for example) is a new
`<model-id>`, run and submitted like any other and ranked the same way. Its `model.json` sets
`base_model` to the unedited model (its id on the board, or its repository) and adds an `edit`
block saying which weights changed, how and why:

```json
"base_model": "ternary-bonsai-2-2b-q2_0",
"kind": "weight edit",
"edit": {
  "method": "rank-1 weight edit",
  "summary": "Why the edit was made and what it is meant to change, in a paragraph.",
  "changes": [
    {"layers": [10, 12], "module": "mlp.down_proj", "change": "rank-1 update along a repeat-vs-new direction"}
  ],
  "data": "What the edit was computed from, e.g. 60 contrast pairs of repeated vs new tool calls",
  "report": "https://github.com/<you>/<repo>/blob/main/edit-writeup.md",
  "code": "https://github.com/<you>/<repo>/tree/main/scripts"
}
```

`method`, `summary` and at least one entry in `changes` are required; `data`, `report` and `code`
are optional, and links must be `https`. The Space lists every edited model on its **Edits** page
with these details and, when the unedited model is also on the board, the two side by side. Submit
the unedited model too where you can, under the same settings, so the comparison is like for like.

## Add tasks

New tasks change scores, so they land in the next edition and are not added to the current one.
Open an issue first to agree on the idea.

- **A loop trap** is a small workspace built around a situation where models start to loop, or a
  control where repeating a call is correct. Add a spec to `_trap_specs()` in
  `src/agent_loop_bench/tasks.py` with a start state, a hidden check and a reference solution.
  `alb traps --out /tmp/t --check` must pass: the check fails on the start state and passes on the
  reference solution.
- **A coding task family** is a generator in `src/agent_loop_bench/fresh.py` (see `_codec`,
  `_table`, `_ledger`): invented rules drawn from the seed, a Python reference implementation and
  an input generator. Tasks are graded on stdin/stdout, so one family covers every language.
- **An MCP task** is a spec in `_mcp_specs()` in `src/agent_loop_bench/mcp_tasks.py`: one of the mock
  servers, a prompt, the checks on the end state and the reference tool calls. **A repository task**
  is a spec in `_repo_specs()` in `src/agent_loop_bench/repo_tasks.py`: the files, a hidden copy of
  the tests and the reference fix. `alb suite mcp --out /tmp/m --check` and
  `alb suite repo --out /tmp/r --check` must pass. Both suites are opt-in and outside the edition, so
  they can grow between editions.
- **A private suite** needs no change here: any directory of `<id>/task.json`, `repo/`, `hidden/`,
  `solution/` runs with `--tasks-dir`. Such results cannot rank but can be submitted as profiles.

## Add a harness

A harness is a subclass of `Harness` in `src/agent_loop_bench/harnesses.py` that starts the agent
in a workspace with the model behind the proxy URL it is given, and is listed in `HARNESSES`. It
must run every tool call through `wrap_command` so the sandbox applies. Check it with
`alb selftest --harness <name>`: the scripted models in `policies.py` must get the verdicts in
`policies.EXPECTED`. A new harness does not rank until an edition adopts it.

## Add a translation

Copy the `en` block in `src/agent_loop_bench/space_template/i18n.js` under the new language code,
translate the values and set `_name` to the language's own name; the menu picks it up by itself.
A missing key falls back to English. Corrections to the existing
translations are very welcome; they were not written by native speakers.

## Code changes

```bash
ruff check src tests
pytest
alb selftest --harness bare
alb readme --check
```

Type hints and tests are expected for new code. A change to the tasks, the limits or the
definition of a loop changes scores, so it bumps the edition (`EDITION` in
`src/agent_loop_bench/version.py` and `id` in `results/edition.json`) and ranked results must be
re-run. The package version (`__version__` in the same file) follows semantic versioning
separately: a new feature that leaves scores alone is a minor release inside the same edition.
