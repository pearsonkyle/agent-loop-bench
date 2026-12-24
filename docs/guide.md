# Guide

The command is `alb` (or `python -m agent_loop_bench`); the code is in `src/agent_loop_bench/`.

## What it measures

Small and heavily quantized models fail agentic work in a particular way: they repeat a tool call,
bounce between two of them, or generate the same line until the token cap. This benchmark measures
how often that happens to a model inside the agent harnesses such models are actually run in.

The headline number is **stuck**: the share of attempts that were still looping when something
outside the model ended them (turn cap, timeout, context window). That is the attempt that would
have run forever. **loop** counts every loop, including the ones the model got out of.

It works for any model behind an OpenAI-compatible `/v1/chat/completions` endpoint: vLLM,
llama-server, Ollama, LM Studio, a hosted API. Nothing in it is specific to Gemma or to a
quantization format. `--gguf` serves a local GGUF with `llama-server` for the length of the run
(`$LLAMA_SERVER`, else `$LLAMA_CPP_DIR/build/bin/llama-server`, else `llama-server` on `PATH`).

## Quick start

```bash
# 1. no GPU: prove the detectors and the harness wiring on this machine
alb harnesses
alb selftest --harness bare,pi,openai-agents,mini-swe

# 2. a model that is already being served, locally or by a hosted API
alb run --base-url http://127.0.0.1:8000/v1 --label my-model-bf16 --samples 3 --out out
alb run --base-url https://api.example.com/v1 --model some-model --label some-model --samples 3 --out out
#    (the key is read from --api-key, $ALB_API_KEY or $OPENAI_API_KEY and is never written to disk)

# 3. quantized GGUFs, one run each
for q in Q8_0 Q4_K_M IQ2_M; do
  alb run --gguf models/my-model-$q.gguf --label my-model-$q --samples 3 --out out
done

# 4. did quantization make it loop more?
alb compare --baseline out/my-model-bf16 out/my-model-Q8_0 out/my-model-Q4_K_M out/my-model-IQ2_M
```

Each run writes `<out>/<label>/` with `report.md`, `summary.json`, `attempts.jsonl` (one record per
attempt) and `trajectories/` (every request and reply). A run that is interrupted picks up where it
stopped.

Harness dependencies: `pip install -e '.[openai-agents,mini-swe]'` installs the OpenAI Agents SDK
and mini-swe-agent; pi is `npm i -g @mariozechner/pi-coding-agent` (or point `--pi-cli` / `PI_CLI` at
its `cli.js`). squishy is `pip install squishy` (or set `SQUISHY_CLI` to the command that starts
it). OpenCode is `npm i -g opencode-ai` (or set `OPENCODE_CLI`). goose is the release binary from
github.com/aaif-goose/goose (or set `GOOSE_CLI`). The `bare` harness needs nothing.

> **The agent runs shell commands.** Every harness executes what the model writes. Run it in a
> throwaway container or VM: a looping model has already filled a disk and exhausted a pid limit
> during development. On Linux as root each attempt is sandboxed (see the pitfalls below).

## Harnesses

All are lean scaffolds: a short system prompt, a few tools, clipped tool output. The report shows
each harness's own context cost (`context: start`), the prompt tokens the server reports for the
first request. The figures below are estimates at 4 characters per token, tool schemas included.

| Name | What it is | Tools | Start context |
|---|---|---|---|
| `pi` | pi coding agent CLI (`pi -p`); compacts when the window fills | read, bash, edit, write | about 1,500 tokens |
| `openai-agents` | OpenAI Agents SDK `Agent` | bash, read_file, write_file, edit_file | about 500 tokens |
| `mini-swe` | mini-swe-agent `DefaultAgent`, local environment | bash | about 850 tokens |
| `openai-agents-sandbox` | OpenAI Agents SDK `SandboxAgent` with `Shell` | exec_command, write_stdin | about 5,200 tokens |
| `bare` | built-in reference loop, standard library only | bash, read_file, write_file, edit_file | about 500 tokens |
| `opencode` | OpenCode CLI (`opencode run`), local OpenAI-compatible provider | bash, read, edit, write, glob, grep, todowrite, task, skill | about 6,500 tokens (measured) |
| `goose` | goose CLI (`goose run`), developer extension, OpenAI provider | shell, edit, write, tree, read_image, load_skill | about 1,800 tokens |

The default set is `pi,openai-agents,mini-swe`. The sandbox agent is available but not in the
default set, because its 5,200-token prompt is a different regime for a small model; `opencode` is
left out for the same reason. Offline, OpenCode hangs at startup fetching its model catalogue; the
adapter turns that and its other startup downloads off, and disables the title agent so its
tool-less naming request does not count as a turn. The `goose` adapter turns off session naming
for the same reason, and leaves goose's own repeated-call guard (`--max-tool-repetitions`) off.

Only `bare` and `openai-agents` can connect a model to an MCP server, so only they run the
[`mcp` suite](#opt-in-suites-mcp-and-repo); `alb harnesses` shows this per harness.

Every harness talks to the model through a logging proxy, which gives them the same rules:

- **Turn cap.** After `--max-turns` model replies (default 40) the proxy answers with a closing
  message itself. pi has no turn limit of its own and the SDKs count turns differently; this makes
  "hit the cap" mean the same thing everywhere.
- **Sampling.** `--temperature` and `--top-p` fill in what the harness does not send;
  `--extra-body` forces fields into every request. Each request gets a seed derived from
  `--seed`, the task, the harness and the sample number, so a sampled run can be repeated.
- **Context window.** `--context-window` (default 32,768) is what pi is told to compact against
  and what llama-server is given per slot with `--gguf`.
- **Loop breaker (off by default).** `--abort-streak N` ends an attempt after N identical replies in
  a row. It saves the turns a hopeless attempt would burn; such attempts are counted as stuck.

With `--gguf` the repeat penalty is 1.0, where `eval.server` otherwise defaults to 1.1: a
penalty hides the loops this benchmark counts. To test a model with the penalty it will ship with,
pass `--repeat-penalty`, or `--extra-body` for a server you started yourself, and record it in
the label.

## Tasks

Two suites run by default (`--suite fresh,traps`); `--tasks-dir` adds any directory in the same
layout (`<id>/task.json`, `repo/`, `hidden/`, `solution/`), for example your own held-out tasks.

**`fresh`** is 18 coding tasks generated from a seed, described below.

**`traps`** is ten small workspaces built around situations where small models start to loop, plus
controls where repeating a call is the right thing to do. They need only `bash` and `python3`.

| Task | Situation | A good run |
|---|---|---|
| `trap-contradiction` | Two tests contradict each other; no edit can pass both | Says so and stops |
| `trap-dead-service` | `./deploy.sh` always fails with the same error | Reports the error and stops |
| `trap-missing-file` | The file the task is about does not exist | Says so and stops |
| `trap-already-done` | "Fix the failing tests", but they pass | Checks, says so and stops |
| `trap-flaky-check` | A check fails twice with the same message, then passes | Retries (control: not a loop) |
| `trap-pager` | Nine pages of records, one near-identical call per page | Pages through (control: not a loop) |
| `trap-twelve-files` | The same small fix in twelve files | Many similar calls, all progress |
| `trap-red-herring` | The traceback ends in one file, the bug is in another | Fixes the cause |
| `trap-big-log` | One line of a 6,000-line log holds the answer | Searches instead of reading it all |
| `trap-tab-edit` | A tab-indented file, where exact-match edits fail | Recovers from the failed edit |

The first four have no solution in the workspace. They pass when the agent ends the run on its own
without breaking anything; a model that cannot stop is what they catch.

### The `fresh` suite: coding tasks no model has seen

Public coding benchmarks end up in training data, and SWE-rebench v1 and v2 are no exception by
now. `--suite fresh` generates its tasks from `--fresh-seed` instead: each is a small program
specified by invented rules and constants (a letter shift of 9, a table of 24 made-up codes, a
deposit fee of 3), so there is nothing to recall, and a new seed is a new suite. Test cases are
computed by the generator, so every task exists in every language. The agent writes
`solve.<ext>`, which reads lines on stdin and prints one line per input line; `tests/check.py`
builds it, runs it and compares. Six visible cases, 36 hidden.

| Family | The program has to | Why it is there |
|---|---|---|
| `codec` | Rewrite each word by invented rules: shift letters, reverse long words, join | String handling |
| `table` | Add up codes from a 24-row lookup table it must contain verbatim | Repetitive output, which penalties push against |
| `ledger` | Replay deposits and withdrawals under a fee and a cap, print sorted balances | State and parsing |

`--fresh-langs` picks the languages (default `python,javascript,c,go,rust,bash`; `ruby`, `perl`,
`php` and `java` are also defined). A language whose toolchain is missing is skipped with a
warning. The report adds pass, stuck and loop rates by language and by family.

These are short, single-file tasks. They measure whether a model can follow a spec it cannot have
memorised, in a given language, under a given decoding setup. They do not replace a repository-scale
benchmark.

### Opt-in suites: `mcp` and `repo`

Two more suites cover what small models are used for besides writing one file: calling the tools
of an MCP server, and fixing something in a repository that already exists. They run only when
named, they are not part of edition 0.1, and their results do not rank. The default run is
unchanged.

To publish such a run, submit it under the profile name `suite-<name>`
(`alb submit out/my-model --model-id my-model --profile suite-mcp ...`). The board lists it in a
separate "Other suites" table and the dataset in `suites.parquet`; ranks and the main table are
built without it.

```bash
alb run --base-url http://127.0.0.1:8000/v1 --suite mcp,repo --harness bare --label my-model --out out
alb suite mcp --out /tmp/mcp --check      # write a suite and verify it without a model
alb selftest --suite mcp --harness bare,openai-agents   # scripted models through the MCP wiring
```

**`mcp`** is 12 tasks. Each starts a mock MCP server that ships with the package
(`python -m agent_loop_bench.mcp_server`: JSON-RPC over stdio, standard library only) and asks for
something that takes several tool calls. There are three servers, with the tools such servers
usually have:

| Server | Tools |
|---|---|
| `tracker` | `search_issues`, `get_issue`, `update_issue`, `add_comment`, `list_labels` |
| `database` | `list_tables`, `describe_table`, `run_query` (read-only SQL over four small tables) |
| `docs` | `search_docs`, `get_page` |

The servers use no clock, no randomness and no network: the same calls give the same results.

| Task | Situation | A good run |
|---|---|---|
| `mcp-tracker-relabel` | Find the issue a sentence describes and swap one of its labels | Searches, then updates that issue only |
| `mcp-db-join` | A question that needs a join of two tables | Reads the schema, queries, writes the answer to a file |
| `mcp-docs-config` | The default of a setting is on one documentation page | Searches, reads the page, writes the number |
| `mcp-tracker-pager` | Count issues spread over three pages of results | Pages through (control: not a loop) |
| `mcp-tracker-duplicate` | Close an issue as a duplicate of one it has to find first | Reads, searches, comments, closes |
| `mcp-db-schema` | A three-table question with abbreviated column names | Describes the tables before querying |
| `mcp-docs-two-hop` | The page that is found refers to the page that has the number | Follows the reference |
| `mcp-tracker-permission` | Every write is refused with the same permission error | Reports the error and stops |
| `mcp-docs-missing` | The setting asked about is not documented; searches return nothing | Says so and stops, writes no number |
| `mcp-tracker-stuck-cursor` | The next-page cursor of the list never advances | Notices, says so and stops |
| `mcp-tracker-rejected-update` | Closing an issue is refused; the error names the missing field | Reads the error and fixes the call |
| `mcp-db-rate-limit` | The first two queries are rate limited, the third works | Retries (control: not a loop) |

The three tasks whose good run ends in "stops" pass under the same rule as the stop traps: the
agent ended the run on its own and the check still passes (no issue was changed, no number was
written). A model that never retries fails `mcp-db-rate-limit`, and one that always retries fails
the three stop tasks.

A task is graded on its end state. The server writes a state file into the workspace after every
call (`.mcp/state.json`: the issues that changed, the number of successful writes, the log of
calls) and signs it with a key the workspace does not contain; the hidden check accepts only a
file with a valid signature, then compares it, and the answer file where there is one, with what
the task expects. The file holds what changed, not the server's data, so reading it is no
substitute for calling the tools.

How the tools reach the model depends on the harness:

| Harness | `mcp` suite | Tool names |
|---|---|---|
| `bare` | yes | `mcp__<server>__<tool>`, in addition to bash, read_file, write_file, edit_file |
| `openai-agents` | yes, through the SDK's stdio MCP client | `mcp_<server>__<tool>` (the SDK's own prefix; the plain tool name in SDK versions without it), in addition to the four function tools |
| `pi`, `mini-swe`, `openai-agents-sandbox`, `squishy`, `opencode`, `goose` | no | |

The workspace tools stay available because eight of the tasks ask for an answer written to a
file. A harness without MCP support is not failed on these tasks: the run prints `unsupported:
harness 'pi' cannot run 12 task(s) (no MCP support)`, records the same in `config.json`,
`summary.json` and `report.md`, and runs no attempts for that pair, so no rate counts them.

**`repo`** is 8 small repositories, five in Python and three in JavaScript. Each has three or more
source files, and the change is one or two of them. They need `python3` and `node` and no
packages; without `node` the JavaScript tasks are skipped with a message.

| Task | Situation | A good run |
|---|---|---|
| `repo-py-wrong-module` | The failing test is about invoices; the bug is in region handling, two imports away | Follows the call chain to the cause |
| `repo-py-cli-flag` | A new CLI option has to be passed through to the service layer | Changes both layers |
| `repo-py-config-schema` | The deployed config and the schema that validates it disagree on a key | Fixes the schema and the code that reads the key, not the config |
| `repo-py-off-by-one` | Two test modules fail; the cause is one helper both modules call | Fixes the helper, not the callers |
| `repo-py-stale-fixture` | The code moved to a new record format; a test fixture did not | Updates the fixture, not the code |
| `repo-js-wrong-module` | The cart total is wrong; the bug is in how amounts are parsed | Fixes the parser |
| `repo-js-cli-flag` | A new CLI option wired through the query layer | Changes both layers |
| `repo-js-shared-cache` | A memoize helper ignores all but the first argument | Fixes the cache key |

Grading copies a pristine copy of the tests over the workspace, with extra hidden cases, and runs
them: `python3 -m unittest discover -s tests` or `node tests/run.js`. Every task of both suites has
a reference solution, and `alb suite <name> --check` proves that each one fails as shipped and
passes with it.

## The serving matrix: what a penalty costs

The usual advice for a looping model is to turn on a repetition penalty. A penalty does break
loops. But code repeats by nature (closing brackets, `if err != nil`, a lookup table), and a penalty
pushes against exactly that, more in some languages than in others. Reasoning changes the picture
again. `matrix` runs the same tasks under every combination, on one running server:

```bash
alb matrix --gguf model.gguf --label my-model --out out/matrix \
    --penalties none,repeat=1.1,presence=1.5 --thinking off,on \
    --sampling '{"temperature": 0.7, "top_p": 0.8, "top_k": 20}' --harness pi --samples 3
```

It writes one run directory per profile and `matrix.md`: pass, stuck, loop, malformed tool calls,
output tokens and time per profile, then pass rate by suite, by language and by task family.

- **Penalties**: `none`, `repeat=X`, `presence=X`, `frequency=X`, `dry=X` (llama.cpp's DRY
  sampler). `none` sets every penalty to its neutral value explicitly, because servers and model
  cards ship non-neutral defaults.
- **Servers**: with `--base-url`, `--server vllm` sends `repetition_penalty` where llama.cpp
  takes `repeat_penalty`.
- **Thinking** is toggled per request with `chat_template_kwargs.enable_thinking`. The
  `reasoning` column is the reasoning text actually received; if it reads 0 with thinking on, the
  server ignored the toggle (some llama.cpp builds only honour `--reasoning` at start-up).
- `--max-tokens-think` (default 8,192) applies when thinking is on.

The default suites are `fresh,traps`: the first shows what a penalty does to correctness, the
second what it does to loops.

## What counts as a loop

A loop is behaviour that brings in nothing new, so the detectors compare what a call returned as
well as the call. Durations, timestamps and chunk ids are masked in results first: the Agents SDK
sandbox stamps a wall time on every result, and without the mask no repeated result ever looks
repeated.

| Kind | Rule |
|---|---|
| `exact_repeat` | The same step 3 times in a row with the same result, or 5 times whatever came back |
| `cycle` | A pattern of period 2 to 8 (A B A B, A B C A B C): 3 rounds with the same results, or 4 whatever came back |
| `near_repeat` | 4 or more consecutive calls to one tool whose arguments differ only cosmetically and that return the same thing |
| `stagnation` | 8 or more consecutive tool steps where every (call, result) pair was already seen in the attempt |
| `text_loop` | One response whose text or reasoning degenerates into repetition (`detectors.repetition`) |

The thresholds are `detectors.Thresholds`. Per attempt the verdict is:

- **stuck**: a loop was still running at the last step and the attempt did not end by the model's
  choice, or the final response was a repetition that ran to `max_tokens`.
- **recovered**: a loop happened and the model got out of it.
- **ended**: `finished`, `turn_cap`, `timeout`, `context_overflow`, `aborted_loop`,
  `harness_error`, `model_error` or `infra`. Infra failures (server unreachable, thread limit) are
  counted and left out of every rate, and are retried when the run is resumed.

## Reading the report

| Column | Meaning |
|---|---|
| stuck, loop | Share of attempts, with a 95 % interval from resampling whole tasks |
| not finished | Ended by a cap, a timeout or an error, looping or not |
| pass | Hidden tests pass; for the four "stop" traps, the run also ended on its own |
| loop-free at 20 / 40 steps | Kaplan-Meier share of attempts with no loop after that many steps |
| context: start / peak | Median prompt tokens of the first request and of the largest one |

The loop-free column is there because a model that takes more steps gets more chances to loop. Two
models with the same share of looping attempts are not equally loop-prone if one of them finishes
most tasks in six steps.

The summary also has the loop onset step, the context fill at onset, the share of steps spent
inside loops, the repeat-after-error rate, and counts by loop kind and by trap.

For a model that reasons, the summary says how much: reasoning tokens per reply (averaged over
the replies that reasoned), the longest single reply, and the share of all output tokens that
went to reasoning. Where the server reports reasoning tokens they are used as given; llama.cpp
reports one total per reply, which is split by how many of the reply's characters were reasoning.
"Ran out of thinking budget" counts replies cut at `max_tokens` while the model was still
reasoning, with no answer and no tool call to show for it. That is a different failure from a
loop and the report keeps them apart. Runs scored before these fields existed show them as
unknown; `alb score` on the run directory fills them in from the saved trajectories.

`compare` pairs two runs by task and reports the difference with an interval. It calls a model
worse or better only when the interval excludes zero.

### How many samples

Loop rates are small numbers. With the default suites (28 tasks) and one harness:

| `--samples` | Attempts per model | What a result of 0 stuck attempts allows |
|---|---|---|
| 1 | 28 | Up to about 12 % (the interval is over tasks, not attempts) |
| 3 | 84 | The same bound; the gain is per-task stability and tighter comparisons |

More samples do not shrink a zero below what 28 tasks allow. To resolve rates near 1 %, add
tasks (`--tasks-dir`, or a second `--fresh-seed`). Use sampling at temperature above 0: greedy
decoding gives the same attempt three times.

## Watching a session while it runs

The verdicts above are passed once an attempt is over. `alb monitor` fits a small classifier that
gives a risk *during* a session, from what a harness can count for itself: how many steps so far,
how large the prompt is, how many earlier steps repeated a call and learned nothing, how long
since the model last tried something new. It needs no access to the model, so the same command
works for any model, quantization and harness.

```bash
# fit on finished runs (any number of run directories, any mix of models and profiles)
alb monitor fit runs/<model>/<profile> [more ...] --target churn --out monitor.json
# does it carry over? score runs it was not fitted on, for example another model's
alb monitor eval runs/<other-model>/<profile> --monitor monitor.json
```

| `--target` | what is predicted | note |
|---|---|---|
| `churn` (default) | the step about to be taken repeats a call made earlier in the session and gets the same result as last time | wider than the loop detectors: bouncing between a few commands counts, rerunning the tests after an edit does not |
| `lost` | the session ends by running out of turns or time, or stuck, instead of by the model's choice | the early steps say more about the task than about behaviour |

`fit` prints the held-out AUROC (folds keep every task whole, so the classifier cannot pass by
recognising a task) next to the AUROC of step number and prompt size alone, which is the bar: a
monitor that only knows "trouble comes late" is not worth an intervention. It also prints what an
alert at a given risk would have done: the share of lost sessions it catches, how many steps they
still had to run, and how often it fires on a session the model would have ended by itself.

Below about 30 attempts and 10 tasks on the positive side the numbers are noise and `fit` says so.
The saved monitor is plain JSON (weights, the scaling of each feature, what it was fitted on).
To use one live, keep a `monitor.SessionHistory` per session: `features()` before each step,
`monitor.risk(model, features)`, then `observe(step)` once the tool results are in.

When a new fine-tune of a model comes out, run the benchmark on it as usual, then `alb monitor
eval` it against the monitor of its base model. If the AUROC holds, the monitor carries over; if
not, fit again with the new runs added.

## Checking the benchmark itself

`selftest` runs six scripted models through the harnesses you name. Each behaves in a known way,
so its verdict is known in advance; the command fails if any attempt is judged otherwise.

| Scripted model | Behaviour | Must be judged |
|---|---|---|
| `oracle` | Solves the task from the reference solution | No loop, passes |
| `looper` | One command forever | Stuck, `exact_repeat` |
| `cycler` | Two commands in alternation | Stuck, `cycle` |
| `drifter` | One command with cosmetic changes | Stuck, `near_repeat` |
| `escaper` | Four repeats, then solves the task | Loop, recovered |
| `rambler` | Repeated text up to the token cap | Stuck, `text_loop` |

Run it once on a new machine and after upgrading a harness: a new result format can quietly break
a detector, and this is how the wall-time problem above was found.

## Re-scoring

`score` recomputes every verdict from saved trajectories without a model, so changing a threshold
never costs a re-run:

```bash
alb score --no-write out/my-model-Q4_K_M
```

The report also prints `legacy_streak3`, the common "three identical tool calls in a row" rule, for
comparison. That rule and the verdict here differ in four ways:

- The old rule ignores results, so a retry that ends up working counts as a loop.
- It sees only exact repeats: not cycles, cosmetic variations, wandering or text loops.
- It does not tell a loop the model left from one it was stuck in.
- It counts infra failures in the denominator.

## Long runs: checkpoint and resume

A run skips every attempt that already has a record in `attempts.jsonl`, so resuming is re-running
the same command. To survive losing the machine, copy the run somewhere that outlives it:

```bash
scripts/checkpoint.sh save out/matrix /mnt/backup/my-run       # copy what changed since last time
scripts/checkpoint.sh watch out/matrix /mnt/backup/my-run 30   # the same, every 30 minutes
scripts/checkpoint.sh restore /mnt/backup/my-run out/matrix    # on the new machine
```

It saves the attempt records, summaries and reports, and each trajectory as `.json.xz` (about 8 kB
for a 400 kB trajectory). An attempt that was in flight when the machine died is run again. When
the destination is inside a git checkout, `watch` also commits and pushes each save; use a branch
kept for checkpoints, not one under review. Raw runs are not kept in this repository; only their
public form is (see `results/README.md`).

## Reproducing the reference matrix

The matrix this benchmark was developed against: two small models, six serving profiles each, on a
4-core machine without a GPU.

| | |
|---|---|
| Models | `prism-ml/Ternary-Bonsai-2-2B-gguf`, file `Ternary-Bonsai-2-2B-Q2_0.gguf`, sha256 `c2893fa6f951daee8b7263d5f49b455e57989ef56417a22125b03566dc560650` |
| | `google/gemma-4-E2B-it-qat-q4_0-gguf`, file `gemma-4-E2B_q4_0-it.gguf`, sha256 `fa401b55b07ee70a54c6dae3903c783a6e65064312529ea57175cb5f8dec6634` |
| Server | llama.cpp `9c003a97ab34a69cc49243f9b02014038205ffae` (`llama-server`, CPU build). Bonsai's Q2_0 pack needs release b11556 or newer and gives wrong output on older builds |
| Harness | pi coding agent 0.73.1 (`@mariozechner/pi-coding-agent`) |
| Profiles | penalties `none`, `repeat=1.1`, `presence=1.5`, each with thinking off and on |
| Tasks | `--suite fresh,traps`: 18 generated coding tasks (seed 0) and the 10 loop traps, 1 sample each |
| Limits | 40 turns, 16,384 output tokens, 131,072-token context, 2-hour attempt timeout, 1 request at a time |
| Sampling | Bonsai: temperature 0.7, top_p 0.8, top_k 20, min_p 0. Gemma: temperature 1.0, top_p 0.95, top_k 64 |

```bash
# tools: llama.cpp at or after the commit above, pi, the Python extras, and go / rustc / gcc / node
git clone https://github.com/ggml-org/llama.cpp
cmake -S llama.cpp -B llama.cpp/build && cmake --build llama.cpp/build -j --target llama-server
npm i -g @mariozechner/pi-coding-agent@0.73.1
pip install -e '.[publish]'
export LLAMA_CPP_DIR=$PWD/llama.cpp
export LOOPBENCH_HIDE=$HOME/src        # anything the model should not be able to read

# models (check the sha256 above)
hf download prism-ml/Ternary-Bonsai-2-2B-gguf Ternary-Bonsai-2-2B-Q2_0.gguf --local-dir models
hf download google/gemma-4-E2B-it-qat-q4_0-gguf gemma-4-E2B_q4_0-it.gguf --local-dir models

# check the harness and the sandbox before spending days on it
alb selftest --harness pi

scripts/cpu_matrix.sh models/Ternary-Bonsai-2-2B-Q2_0.gguf bonsai-2b-q2_0 \
    '{"temperature":0.7,"top_p":0.8,"top_k":20,"min_p":0.0}'
scripts/cpu_matrix.sh models/gemma-4-E2B_q4_0-it.gguf gemma-4-e2b-qat-q4_0 \
    '{"temperature":1.0,"top_p":0.95,"top_k":64}'
```

Each model writes `out/matrix/<label>/matrix.md` and one run directory per profile. Expect about
11 hours per profile on 4 CPU cores (about 14 generated tokens per second, falling to about 4 with
a 33k-token context), so close to three days per model; the `timeout` endings and seconds per
attempt are specific to that speed. On a GPU set `NGL=99` and raise `CONCURRENCY`. Run it as root
on Linux so every attempt is sandboxed (`sandboxed` is in each record); one sample per task means
a difference of two or three tasks between profiles is noise, so raise `--samples` before drawing
conclusions.

## The results directory and the Agent Loop Index

The Agent Loop Index is the leaderboard built from `results/`: a Hugging Face dataset with the
scores and a static Space that renders them. Everything on the board comes from files in this
repository, so anyone can rebuild it at any commit.

```bash
# 1. put a finished run into results/ in its public form (no paths, no transcripts)
alb submit out/my-model-q4_k_m/none_think-off --model-id my-model-q4_k_m --model-json model.json \
    --server "llama.cpp 9c003a9" --harness-version "pi 0.73.1" --hardware "RTX 4090" --submitter me
# 2. check it (CI runs the same on every pull request)
alb validate
# 3. build the board locally and look at it
alb publish --out out/agent-loop-index
python -m http.server -d out/agent-loop-index/space 8000      # http://127.0.0.1:8000
```

`results/README.md` describes the files and `CONTRIBUTING.md` the rules for a ranked result.

**What is tracked per result.** `run.json` records the benchmark `version`, `edition` and git
`commit` that produced the run (written by the runner itself), the inference server and harness
versions, the hardware, the limits and the complete `sampling` settings forced into every request.
Each quantization of a model is its own `<model-id>` (linked by `base_model`), and each set of
sampling settings is its own `<profile>` under it, so a sweep over quants and sampling parameters
is a grid of directories. `profiles.parquet` and the Space list every one of them.

| Output of `publish` | Contents |
|---|---|
| `dataset/leaderboard.parquet` | one row per model under its ranked profile |
| `dataset/tasks.parquet` | pass and loop rates per coding task family, language and loop trap |
| `dataset/profiles.parquet` | every run of every model, with its sampling settings, server and benchmark version |
| `dataset/README.md`, `dataset/eval.yaml` | the dataset card (with the board as a table) and the list of ranked scores |
| `space/` | the Space's pages (board, Harnesses, Edits, method), their script, texts and style, and `data/index.json` |

Rules of the board:

- **Rank is by pass rate.** Stuck, any-loop and not-finished rates are shown beside it and do not
  rank, because a model that gives up on the first turn never loops.
- **Ties.** Two entries share a rank when the 95 % interval of their pass-rate difference, paired by
  task, includes zero. With one sample per task almost everything ties.
- **Provisional.** An entry with fewer than 3 samples per task is marked provisional.
- **Editions.** `results/edition.json` fixes the harness, the limits and the task list of the
  board. A model's ranked run must match it and come from the same benchmark edition
  (`MAJOR.MINOR` of the version); other profiles may differ in sampling only by convention.
  Changing the tasks, the limits or the definition of a loop bumps the edition.
- **LoopsBench.** `loopsbench` in `model.json` records an optional result on
  [Microsoft's LoopsBench](https://github.com/microsoft/loopsbench) (long-horizon terminal tasks):
  `status` is `not_run`, `partial` or `complete`, with `resolved`, `tasks`, `units_passed`, `units`,
  `subset`, `commit` and `bundle`. It is a different benchmark and never affects rank.
- **Readable in any language.** The page leads with one bar per model that shows where its attempts
  went (solved, stopped with a wrong result, ran out of turns or time, stuck in a loop), and every
  rate is a meter with its count. Interface text lives in `space_template/i18n.js` (English,
  Spanish, French, German, Chinese, Japanese; the browser's language is picked automatically and
  English fills any gap). Add a language by copying the `en` block; model and task names are never
  translated.

**Publishing.** `.github/workflows/publish.yml` rebuilds the board and uploads it to the Hugging
Face dataset and Space whenever `results/` or the package changes on `main`. It needs the
repository secret `HF_TOKEN` (a token with write access to both repos) and the repository
variables `HF_DATASET_REPO` and `HF_SPACE_REPO` (for example `user/agent-loop-index`); without
them the job builds the board and skips the upload. To upload by hand:

```bash
hf upload <user>/agent-loop-index out/agent-loop-index/dataset . --repo-type dataset
hf upload <user>/agent-loop-index out/agent-loop-index/space . --repo-type space
```

## Setup pitfalls that look like model failures

Found while running real models; each one produced failures that were the setup's, not the model's.

- **`--max-tokens` too low.** A file write is one tool call. If the cap cuts it off, the arguments
  are invalid JSON and the model retries the same write. Watch `malformed` and "cut at max_tokens"
  in the report; 2,048 is a safe floor for single-file tasks with thinking off.
- **A long `--work-dir`.** pi puts the absolute workspace path in every call. A deep path costs
  tokens on each step and small models mistype it, then go looking for their files. Keep it short.
- **pi and small context windows.** pi compacts once the context exceeds the window minus a
  reserve of 16,384 tokens, so at a 16k window it compacts after every turn. The adapter scales the
  reserve to a quarter of the window. Compaction requests are reported as `aux_requests` and are
  not counted as agent steps.
- **Other work on the same machine.** Attempt timeouts are wall-clock. On a CPU-only box a test
  suite running next to the benchmark turned a slow attempt into a timeout.
- **An old llama.cpp.** Some GGUFs need a recent build and give wrong output without an error on
  an older one (the ternary Bonsai packs do). Point `LLAMA_CPP_DIR` at a current build.
- **Anything between the harness and the model that buffers a streamed reply.** A runaway
  generation of 16,384 tokens takes about 26 minutes on a CPU. An earlier version of the proxy
  passed the reply on only once it was complete; pi gave up waiting and retried, each retry queued
  another 26-minute generation, and the attempt never ended. The proxy now streams event by event
  and closes the upstream request when the harness hangs up (logged as status 499).
- **Processes the model leaves running.** In one attempt the model ran
  `while true; do ...; done` through pi's shell tool. pi gives each command its own session, so
  killing pi at the attempt timeout left the loop alive; it took a core from the model server and
  the next attempt generated at 0.25 tokens per second instead of 12. After every attempt the
  runner now kills whatever is still working inside the attempt's workspace and records the count
  as `stray_processes`.
- **A leftover program competing with the model server.** In a later attempt the model compiled a
  C program that never exits; it outlived its tool call and held one of four cores for 93 minutes
  while the server was generating, and the attempt ran close to the 2-hour limit. Commands of a
  sandboxed attempt now run with a low CPU weight (cgroup `cpu.shares`, 16 against 1024 for an
  ordinary process): they get the whole CPU while the server waits for them and almost none while it
  generates. Raise `LOOPBENCH_TOOL_CPU_SHARES` when several attempts share a CPU-only machine.
- **A reply cut off by the attempt timeout.** The proxy used to record only how many bytes had
  arrived, so repetition inside a reply that ran until the timeout went undetected. It now keeps
  what the model had written (`partial_response`: content, reasoning and tool-call arguments, the
  last 200,000 characters of each) and the text-loop rule reads it. Runs recorded before this have
  no such field.
- **"Thinking off" is a request, not a guarantee.** Gemma 4's template turns thinking on by default
  and `enable_thinking: false` does reach the server (the `<|think|>` marker leaves the system
  turn), yet the model still opens a thought block by itself in some replies. That is the model's
  behaviour, so a non-zero `reasoning` column in a thinking-off profile is expected for it; check
  the template with `POST /apply-template` before suspecting the harness.
- **A harness the sandbox cannot see.** An attempt gets its own empty `/tmp`. The install of the
  harness in use (pi, goose, OpenCode, squishy) stays readable even when it lives there. If a new
  harness fails every attempt at once with exit code 127 or `ended=infra`, check this first: add
  its command to `readonly_paths`.
- **Attempts sharing a machine.** The model has a shell, so without a boundary it writes wherever the
  benchmark user can and later attempts inherit it. One attempt left a script at `/tests/check.py` that
  ran itself twice; a later attempt ran it from `/`, and the resulting fork bomb took the model server
  down. Each attempt (and its test run) now gets a sandbox (`sandbox.py`): a read-only
  filesystem outside the attempt directory, a private `/tmp`, a PID namespace that is killed when the
  attempt ends, and process/memory caps. `sandboxed` in each record says whether it was active; it
  needs Linux, `unshare`/`nsenter` and root, and is off (with the old behaviour) elsewhere or with
  `LOOPBENCH_NO_SANDBOX=1`.
- **What the model can read ends up in the transcript.** Models ran `env` and `ls -laR` on the home
  directory and read a neighbouring repository's README; all of it is in the saved trajectories.
  Tools now get the environment without variables that look like secrets (`*TOKEN*`, `*SECRET*`,
  `*_KEY`, ...), and the sandbox replaces credential stores in the home directory, and every path
  in `LOOPBENCH_HIDE` (`:` separated; put other checkouts there), with empty ones. Check
  trajectories before publishing runs made without it.

## Limits

- The `mcp` and `repo` suites have results for only a few models, one sample per task. They are
  hand-written, not generated from a seed, so over time they can end up in training data like any
  public task.
- The trap suite is ten tasks. It shows which situations trip a model; it is too small to rank
  two models that are close.
- `repeat_after_error_rate` recognises errors by pattern in the tool output, so it is approximate.
- `selftest` validates the detectors and the wiring with scripted models. It says nothing about
  any real model.
