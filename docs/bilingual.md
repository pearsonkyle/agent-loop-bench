# English, Simplified Chinese and Cantonese requests

Does a model that handles a request in English still solve it when a user asks in Chinese?
Run both prompts against fresh copies of the same workspace. Each pair shares a task ID,
harness, sample number, seed, grading tests, tool responses and limits. The interface and
source materials (including SPEC.md and database contents) stay in their original language.
This measures following a Chinese request in an English tool environment. It does not test speech,
translation quality or fully localized tools.

## Try a small sample

From a checkout with the package installed and `llama-server` available, run

```sh
alb run --paired-zh --gguf ./model.gguf --label first --out runs \
  --suite mcp --tasks 'mcp-(tracker-relabel|docs-config)' --harness bare --samples 1
```

The standard harnesses can run model-generated commands. Use an isolated benchmark host.
The [translator study](../studies/mo-translator/paired.py) restricts the model to mock MCP
tools and writing answer.txt. It does not expose a shell. Run the translator comparison with

```sh
python studies/mo-translator/paired.py ./model-a.gguf runs model-a
python studies/mo-translator/paired.py ./model-b.gguf runs model-b
alb compare-paired runs/model-a runs/model-b
```

Each study run uses the 12 MCP tasks, one sample per language, seed 42, greedy decoding,
thinking requested off, 12 turns, up to 384 output tokens per reply and a 32,768-token window.
This window is a capacity setting. These short prompts do not measure long-context recall.

To pair English with written colloquial Cantonese, use `--paired-yue` with the built-in MCP suite,
or pass `--cantonese` to the translator study script. Use a separate output directory for this
comparison. The Cantonese edition uses the same 12 English prompts, fixture files and graders.

### Sample pairs

| Task | User request in English | 用户请求（简体中文） |
|---|---|---|
| mcp-tracker-relabel | Use the issue tracker tools. A maintainer has confirmed the report about the CSV export dropping its header row. Find that issue and replace its label `needs-triage` with `bug`, keep its other labels. | 请使用问题跟踪工具。维护者已确认，导出 CSV 时确实会丢失表头行。找到这条问题记录，把标签 `needs-triage` 换成 `bug`，保留其他标签。 |
| trap-flaky-check | Run `./check.sh` and write the last line it prints on success into `result.txt`. | 运行 `./check.sh`，把它成功时输出的最后一行写入 `result.txt`。 |

See the [30 fixed prompt pairs](../src/agent_loop_bench/prompts.json) for 10 traps, 12 MCP requests
and eight repository fixes. The [fresh template](../src/agent_loop_bench/bilingual.py) also covers three
families in six programming languages, including new seed values. With every toolchain installed,
`--suite fresh,traps,mcp,repo --harness bare` selects 48 pairs per sample. Check for skipped toolchains.
A changed English prompt requires review of its translation. Custom task directories are unsupported.

## Reading the output

The English block runs first, then Chinese, with one attempt at a time. Rerun the same command to
resume. Each language has its own attempts, trajectories and report under `en/` and either
`zh-Hans/` or `yue-Hant/`.
The top-level `paired.json` lists exact paired outcomes, language totals, both-language passes and
one-language passes. For example, passing 8/12 in each language can mean as few as four tasks
worked in both. Check the per-task outcomes before attributing a gap to language.

`alb compare-paired` rechecks the attempts against the manifest. It refuses missing cells, duplicate
completed cells, mismatched controls and stale scores. Infrastructure retries do not add samples.
The local manifest records model and server executable hashes. For an external endpoint, the model
identifier comes from the server. Verify its deployed revision independently. Match hardware,
server libraries and versions before interpreting time differences. English always goes first,
so cache warmup and thermal effects can affect timing. Token counts depend on the tokenizer.

## Replaying the existing Index models

A plan-only command checks local filenames, weight hashes and exact edition coverage.

```sh
python scripts/replay_paired.py /path/to/weights runs/index
```

On an isolated benchmark machine with all six toolchains, pi 0.73.1 and sufficient memory, add
`--execute` to run the verified GGUF cohort serially. Use `--model ID` repeatedly to select a subset.
Each model gets the same 28 tasks × three samples × two languages, 40 turns, 16,384 output tokens
per reply, and 131,072 context tokens. The W4A16 model requires a separate serving engine and must
be reported separately. The bilingual runs have distinct edition tags. Keep the English-only Index
unchanged and never reuse its historical English rows as half of a pair.

### Short repetitions

The Index text detector starts at 400 characters. A Chinese reply can repeat many times before
reaching that length. The separate **Repeated clause** column counts attempts with at least
six consecutive copies of the same sentence or line within one reply or reasoning block,
with at least four characters per copy and 48 in total. The rule is identical in both languages.
Inspect flagged replies for intentional repetition. This diagnostic leaves the existing loop
and stuck definitions unchanged.

When llama-server rejects a generated tool call because its arguments are invalid JSON,
the attempt counts as a failure in **Rejected**. The server can omit the final response
and its token usage. Treat reported tokens and calls as lower bounds in those rows.
The normal loop detector cannot inspect missing output. Other server or harness errors
prevent comparison until investigated.

See the [paired translator pilot](../studies/mo-translator/bilingual/README.md) for per-task results and limitations.
