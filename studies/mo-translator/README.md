# Mo translator MCP study

The [translator](https://pearsonkyle.github.io/free-live-translator/me/ai) needs a model that finishes a conversation, calls the right tools and stops when evidence runs out. We test the deployed decoders on all twelve mock MCP tasks with a restricted version of the reference harness. These results are separate from the Agent Loop Index coding leaderboard.

| Deployed IQ4_XS decoder | Solved | Any loop | Stuck | Unfinished | Calls | Completion tokens | Median seconds |
|---|---:|---:|---:|---:|---:|---:|---:|
| [LFM3 Omni 2B](lfm-release.json) | 6/12 | 1 | 1 | 1 | 51 | 2,236 | 17.45 |
| [Gemma 4 E2B](gemma-release.json) | 7/12 | 0 | 0 | 0 | 31 | 1,133 | 9.95 |

LFM got stuck on the database join. Both models submitted unsupported counts on the stalled cursor and missed the paging control. Gemma stopped before recovering from a temporary rate limit. A zero loop count alone does not show task success.

Each run used one greedy sample per task, seed 42, thinking disabled, one slot, 12 turns, up to 384 generated tokens per reply and a 32,768-token server context. The tasks did not fill that context. Other training jobs shared the Mac during these runs, so latency is descriptive. A single sample cannot estimate a production failure rate.

The harness exposes the mock MCP tools and a writer restricted to answer.txt. It retains the reference loop, signed state checks and trajectory detectors. The model cannot issue shell commands. Use the same Python environment and llama-server build for both models. Run from the repository root with Python 3.11 or later.

```sh
export PYTHONPATH="$PWD/src"
export LLAMA_SERVER=/path/to/llama-server
study=studies/mo-translator
python3 "$study/run.py" "$BASELINE_GGUF" out/base
python3 "$study/run.py" "$CANDIDATE_GGUF" out/new
python3 "$study/compare.py" out/base out/new > out/paired.json
```

The comparison rejects mismatched harnesses and incomplete results. A candidate must retain each solved task, finish all tasks, avoid malformed calls and show no detected loops. Review the remaining wrong answers, token use and latency before deployment. No task transcripts enter the preference data.
