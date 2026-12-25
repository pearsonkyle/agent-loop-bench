# Agent Loop Bench

How often does a model get stuck in a loop when it runs inside a real agent harness?

Small and heavily quantized models fail agentic work in a particular way: they repeat a tool call,
bounce between two of them, or write the same line until the token cap. Agent Loop Bench runs a
model through coding tasks and loop traps inside an agent harness, records every request, and
reports how often it solved the task, stopped with a wrong result, ran out of turns, or was still
looping when it was cut off.

It works with any OpenAI-compatible endpoint (llama-server, vLLM, Ollama, LM Studio, or a hosted
API) and can serve a local GGUF itself. Results contributed to [`results/`](results/README.md)
build the **Agent Loop Index** leaderboard on Hugging Face.

**Leaderboard:** https://huggingface.co/spaces/pearsonkyle/agent-loop-index
(scores as a dataset: https://huggingface.co/datasets/pearsonkyle/agent-loop-index)

[Run the same tasks in English and Simplified Chinese](docs/bilingual.md) with `alb run --paired-zh`.
Use `--paired-yue` to pair English and Cantonese MCP requests.

## Current results

<!-- board:start -->

[![Where each model's attempts went](docs/board.svg)](https://huggingface.co/spaces/pearsonkyle/agent-loop-index)

| Rank | Model | Quant | Solved | Coding | Loop traps | Stuck in a loop | Any loop | Did not finish | Memory |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Inkling 2 Mini | IQ2_XXS | 99% [96–100] (83/84) | 100% [82–100] (54/54) | 97% [90–100] (29/30) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 20.6 GB |
| =2 | Nemotron Labs Dory2.0-4B (k=2) | BF16 | 79% [67–89] (66/84) | 80% [65–93] (43/54) | 77% [53–97] (23/30) | 0% [0–12] (0/84) | 1% [0–4] (1/84) | 13% [4–25] (11/84) | – |
| =2 | Nemotron Labs Dory2.0-4B (k=1) * | BF16 | 68% [50–86] (19/28) | 67% [44–89] (12/18) | 70% [40–100] (7/10) | 4% [0–11] (1/28) | 4% [0–11] (1/28) | 29% [14–46] (8/28) | – |
| =2 | Gemma 4 E4B QAT | Q4_0 | 65% [50–80] (55/84) | 57% [37–78] (31/54) | 80% [57–100] (24/30) | 0% [0–12] (0/84) | 8% [2–15] (7/84) | 1% [0–4] (1/84) | 11.7 GB |
| =5 | Gemma 4 E2B QAT | Q4_0 | 50% [35–68] (42/84) | 50% [28–72] (27/54) | 50% [27–73] (15/30) | 1% [0–4] (1/84) | 7% [2–13] (6/84) | 4% [0–8] (3/84) | 5.7 GB |
| =5 | Gemma 4 E4B Coder | IQ4_XS | 49% [36–63] (41/84) | 41% [26–57] (22/54) | 63% [37–87] (19/30) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | – |
| =5 | Gemma 4 E2B QAT, published two-neuron edit | Q4_0 | 46% [32–62] (39/84) | 39% [20–59] (21/54) | 60% [40–83] (18/30) | 1% [0–4] (1/84) | 15% [8–23] (13/84) | 4% [0–8] (3/84) | – |
| =5 | Gemma 4 E4B Coder | W4A16 | 45% [32–60] (38/84) | 37% [20–56] (20/54) | 60% [37–83] (18/30) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | – |
| =5 | LFM3-1.7B QAD | Q4_0 | 42% [26–58] (35/84) | 30% [13–48] (16/54) | 63% [33–90] (19/30) | 26% [15–37] (22/84) | 36% [24–49] (30/84) | 55% [38–71] (46/84) | – |
| =10 | Ternary Bonsai 2 2B | Q2_0 | 25% [12–40] (21/84) | 7% [0–19] (4/54) | 57% [33–80] (17/30) | 4% [0–8] (3/84) | 11% [5–18] (9/84) | 65% [49–81] (55/84) | 2.3 GB |
| =10 | LFM3-Omni-2B | Q4_0 | 12% [1–24] (10/84) | 0% [0–18] (0/54) | 33% [10–63] (10/30) | 77% [62–90] (65/84) | 77% [62–90] (65/84) | 69% [54–83] (58/84) | – |

Each cell is the share, its 95% interval in brackets, and the counts behind it. The interval comes from resampling whole tasks; two shares whose intervals overlap are not shown to differ.

\* provisional: fewer than 3 samples per task.

![Memory needed against how each model's attempts ended](docs/memory.svg)

Memory is the size of the weights plus the server's working memory at the benchmark's context window, as reported with each run.

**In [`results/`](results/README.md):** 11 model(s), 38 run(s), 1,736 attempts. Each run records its sampling settings, server, harness and benchmark version.

<details><summary>Every run, by serving settings</summary>

| Model | Profile | Reasoning | Sampling | Solved | Stuck in a loop | Any loop | Did not finish | Benchmark |
|---|---|---|---|---|---|---|---|---|
| Inkling 2 Mini | `none_think-off` (ranked) | off | temperature 1.0, top_p 1.0 | 99% [96–100] (83/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0.1.0 |
| Nemotron Labs Dory2.0-4B (k=2) | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95 | 79% [67–89] (66/84) | 0% [0–12] (0/84) | 1% [0–4] (1/84) | 13% [4–25] (11/84) | 0.10.0 |
| Nemotron Labs Dory2.0-4B (k=1) | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95 | 68% [50–86] (19/28) | 4% [0–11] (1/28) | 4% [0–11] (1/28) | 29% [14–46] (8/28) | 0.10.0 |
| Gemma 4 E4B QAT | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95, top_k 64 | 65% [50–80] (55/84) | 0% [0–12] (0/84) | 8% [2–15] (7/84) | 1% [0–4] (1/84) | 0.1.0 |
| Gemma 4 E4B QAT | `none_think-on` | on | temperature 1.0, top_p 0.95, top_k 64 | 71% [54–89] (20/28) | 0% [0–12] (0/28) | 4% [0–11] (1/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E4B QAT | `presence1.5_think-off` | off | temperature 1.0, top_p 0.95, top_k 64, presence_penalty 1.5 | 61% [43–79] (17/28) | 0% [0–12] (0/28) | 4% [0–11] (1/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E4B QAT | `presence1.5_think-on` | on | temperature 1.0, top_p 0.95, top_k 64, presence_penalty 1.5 | 57% [39–75] (16/28) | 0% [0–12] (0/28) | 4% [0–11] (1/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E4B QAT | `repeat1.1_think-off` | off | temperature 1.0, top_p 0.95, top_k 64, repeat_penalty 1.1 | 57% [39–75] (16/28) | 0% [0–12] (0/28) | 4% [0–11] (1/28) | 4% [0–11] (1/28) | 0.1.0 |
| Gemma 4 E4B QAT | `repeat1.1_think-on` | on | temperature 1.0, top_p 0.95, top_k 64, repeat_penalty 1.1 | 64% [46–82] (18/28) | 0% [0–12] (0/28) | 11% [0–25] (3/28) | 4% [0–11] (1/28) | 0.1.0 |
| Gemma 4 E2B QAT | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95, top_k 64 | 50% [35–68] (42/84) | 1% [0–4] (1/84) | 7% [2–13] (6/84) | 4% [0–8] (3/84) | 0.1.0 |
| Gemma 4 E2B QAT | `none_think-on` | on | temperature 1.0, top_p 0.95, top_k 64 | 46% [29–64] (13/28) | 0% [0–12] (0/28) | 7% [0–18] (2/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E2B QAT | `presence1.5_think-off` | off | temperature 1.0, top_p 0.95, top_k 64, presence_penalty 1.5 | 57% [39–75] (16/28) | 0% [0–12] (0/28) | 4% [0–11] (1/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E2B QAT | `presence1.5_think-on` | on | temperature 1.0, top_p 0.95, top_k 64, presence_penalty 1.5 | 54% [36–71] (15/28) | 0% [0–12] (0/28) | 0% [0–12] (0/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E2B QAT | `repeat1.1_think-off` | off | temperature 1.0, top_p 0.95, top_k 64, repeat_penalty 1.1 | 50% [32–68] (14/28) | 0% [0–12] (0/28) | 7% [0–18] (2/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E2B QAT | `repeat1.1_think-on` | on | temperature 1.0, top_p 0.95, top_k 64, repeat_penalty 1.1 | 46% [29–64] (13/28) | 0% [0–12] (0/28) | 0% [0–12] (0/28) | 0% [0–12] (0/28) | 0.1.0 |
| Gemma 4 E4B Coder | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95, top_k 64 | 49% [36–63] (41/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0.8.0 |
| Gemma 4 E4B Coder | `none_think-on` | on | temperature 1.0, top_p 0.95, top_k 64 | 56% [40–73] (47/84) | 1% [0–4] (1/84) | 1% [0–4] (1/84) | 0% [0–12] (0/84) | 0.8.0 |
| Gemma 4 E2B QAT, published two-neuron edit | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95, top_k 64 | 46% [32–62] (39/84) | 1% [0–4] (1/84) | 15% [8–23] (13/84) | 4% [0–8] (3/84) | 0.8.0 |
| Gemma 4 E4B Coder | `none_think-off` (ranked) | off | temperature 1.0, top_p 0.95, top_k 64 | 45% [32–60] (38/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0.8.0 |
| Gemma 4 E4B Coder | `none_think-on` | on | temperature 1.0, top_p 0.95, top_k 64 | 46% [33–61] (39/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0% [0–12] (0/84) | 0.8.0 |
| LFM3-1.7B QAD | `none_think-off` (ranked) | off | temperature 0.1, top_k 50 | 42% [26–58] (35/84) | 26% [15–37] (22/84) | 36% [24–49] (30/84) | 55% [38–71] (46/84) | 0.8.0 |
| LFM3-1.7B QAD | `none_think-on` | on | temperature 0.1, top_k 50 | 68% [50–86] (19/28) | 18% [7–32] (5/28) | 29% [14–46] (8/28) | 18% [7–32] (5/28) | 0.8.0 |
| LFM3-1.7B QAD | `presence1.5_think-off` | off | temperature 0.1, top_k 50, presence_penalty 1.5 | 39% [21–57] (11/28) | 14% [4–29] (4/28) | 21% [7–39] (6/28) | 57% [39–75] (16/28) | 0.8.0 |
| LFM3-1.7B QAD | `presence1.5_think-on` | on | temperature 0.1, top_k 50, presence_penalty 1.5 | 64% [46–82] (18/28) | 7% [0–18] (2/28) | 39% [21–57] (11/28) | 32% [14–50] (9/28) | 0.8.0 |
| LFM3-1.7B QAD | `repeat1.1_think-off` | off | temperature 0.1, top_k 50, repeat_penalty 1.1 | 39% [21–57] (11/28) | 18% [4–36] (5/28) | 21% [7–39] (6/28) | 57% [39–75] (16/28) | 0.8.0 |
| LFM3-1.7B QAD | `repeat1.1_think-on` | on | temperature 0.1, top_k 50, repeat_penalty 1.1 | 71% [54–86] (20/28) | 7% [0–18] (2/28) | 29% [14–46] (8/28) | 25% [11–43] (7/28) | 0.8.0 |
| Ternary Bonsai 2 2B | `none_think-off` (ranked) | off | temperature 0.7, top_p 0.8, top_k 20 | 25% [12–40] (21/84) | 4% [0–8] (3/84) | 11% [5–18] (9/84) | 65% [49–81] (55/84) | 0.1.0 |
| Ternary Bonsai 2 2B | `none_think-on` | on | temperature 0.7, top_p 0.8, top_k 20 | 21% [7–39] (6/28) | 14% [4–29] (4/28) | 32% [14–50] (9/28) | 68% [50–86] (19/28) | 0.1.0 |
| Ternary Bonsai 2 2B | `presence1.5_think-off` | off | temperature 0.7, top_p 0.8, top_k 20, presence_penalty 1.5 | 29% [11–46] (8/28) | 0% [0–12] (0/28) | 11% [0–21] (3/28) | 61% [43–79] (17/28) | 0.1.0 |
| Ternary Bonsai 2 2B | `presence1.5_think-on` | on | temperature 0.7, top_p 0.8, top_k 20, presence_penalty 1.5 | 39% [21–57] (11/28) | 7% [0–18] (2/28) | 14% [4–29] (4/28) | 46% [29–64] (13/28) | 0.1.0 |
| Ternary Bonsai 2 2B | `repeat1.1_think-off` | off | temperature 0.7, top_p 0.8, top_k 20, repeat_penalty 1.1 | 29% [14–46] (8/28) | 0% [0–12] (0/28) | 4% [0–11] (1/28) | 64% [46–82] (18/28) | 0.1.0 |
| Ternary Bonsai 2 2B | `repeat1.1_think-on` | on | temperature 0.7, top_p 0.8, top_k 20, repeat_penalty 1.1 | 29% [14–46] (8/28) | 4% [0–11] (1/28) | 14% [4–29] (4/28) | 68% [50–86] (19/28) | 0.1.0 |
| LFM3-Omni-2B | `none_think-off` (ranked) | off | temperature 0.1, top_k 50 | 12% [1–24] (10/84) | 77% [62–90] (65/84) | 77% [62–90] (65/84) | 69% [54–83] (58/84) | 0.8.0 |
| LFM3-Omni-2B | `none_think-on` | on | temperature 0.1, top_k 50 | 14% [4–29] (4/28) | 75% [57–89] (21/28) | 75% [57–89] (21/28) | 64% [46–82] (18/28) | 0.8.0 |
| LFM3-Omni-2B | `presence1.5_think-off` | off | temperature 0.1, top_k 50, presence_penalty 1.5 | 18% [7–32] (5/28) | 75% [57–89] (21/28) | 75% [57–89] (21/28) | 75% [57–89] (21/28) | 0.8.0 |
| LFM3-Omni-2B | `presence1.5_think-on` | on | temperature 0.1, top_k 50, presence_penalty 1.5 | 21% [7–39] (6/28) | 75% [57–89] (21/28) | 75% [57–89] (21/28) | 75% [57–89] (21/28) | 0.8.0 |
| LFM3-Omni-2B | `repeat1.1_think-off` | off | temperature 0.1, top_k 50, repeat_penalty 1.1 | 21% [7–39] (6/28) | 71% [54–86] (20/28) | 71% [54–86] (20/28) | 68% [50–86] (19/28) | 0.8.0 |
| LFM3-Omni-2B | `repeat1.1_think-on` | on | temperature 0.1, top_k 50, repeat_penalty 1.1 | 7% [0–18] (2/28) | 79% [61–93] (22/28) | 79% [61–93] (22/28) | 75% [57–89] (21/28) | 0.8.0 |

</details>

<!-- board:end -->

The figure and tables above are generated from [`results/`](results/README.md) by `alb readme`.

## Findings so far

- **Dory2.0-4B barely loops at either loop count.** NVIDIA's looped 4B model (BF16, the only GGUF
  published; it needs NVIDIA's llama.cpp fork) solves 66 of 84 ranked attempts at k=2 (79%), second
  only to Inkling 2 Mini. It is never stuck and loops once in 84 attempts, recovering. Its misses
  are mostly long ledger builds that run out of turns (9) or time out (2), and traps answered
  wrongly, not loops. At k=1 (one sample per task, provisional) it solves 19 of 28, gets stuck
  once, on ledger-bash, and runs out of turns more often (8 vs 5 of the same 28).
- **LFM3-Omni-2B loops most.** At Liquid's temperature 0.1, text only, it is stuck in a loop in
  65 of 84 ranked attempts (77%) and solves 10 (12%). Neither penalty nor reasoning helps: every
  other setting is stuck in 20 to 22 of 28 attempts and solves 2 to 6. On the opt-in suites it
  solves 5 of 12 MCP tasks and none of 8 repository tasks, stuck in 5 of those 8.
- **LFM3-1.7B also loops often, and temperature helps more than penalties.** At Liquid's temperature
  0.1 it loops in 36% of ranked attempts and stays stuck in 26%. Temperature 0.7–1.0 cuts
  looping to 14–18% at the same pass rate; repetition, presence, frequency and DRY penalties at
  0.1 do not help. Turning reasoning on raises its pass rate to 64–71%. One sample per setting
  in the sweep, so provisional: [docs/lfm3-sampling.md](docs/lfm3-sampling.md).
- **goose against pi on our own tasks.** LFM3-1.7B solved 7 of 28 under goose against 11–12 in pi's
  three runs. Gemma 4 E4B and Dory2.0-4B showed no clear difference. One goose run per model;
  details in [docs/harness-loops.md](docs/harness-loops.md#our-board-tasks-goose-against-pi).
- **The harness changes how often a model loops.** Scoring the 33,128 public trajectories of the
  [Harness Leaderboard](https://huggingface.co/spaces/harness-hub/harness-leaderboard) (7 larger
  models, 25 harnesses, attempt 1) with this detector: on Terminal-Bench 2.1, tool-call loops range
  from 0% of trials (Oppi, Goose, OpenHands SDK) to 20% (Antigravity), and on DeepSWE from 0% to 26%.
  Trials with a loop pass less often (41% against 63% on Terminal-Bench). Table on the Space's
  Harnesses page; method in [docs/harness-loops.md](docs/harness-loops.md).
- **Small models on Terminal-Bench 2.1 run out of time before they loop.** Gemma 4 E4B and
  LFM3-1.7B in pi, mini-swe-agent, opencode and squishy, 7 tasks each on 4 CPU cores: Gemma solved
  1 of 28 trials and LFM3 2 of 28, and 2 of 56 trials looped (both recovered). Most trials hit the time limit
  after 2 to 35 steps; pi and mini-swe-agent fit two to three times as many steps as opencode.
  Details in [docs/harness-loops.md](docs/harness-loops.md#our-own-runs-small-models-on-terminal-bench-21).
- **Tool use through MCP did not make these models loop.** On the opt-in `mcp` suite Bonsai,
  Gemma 4 E2B and E4B solved 5, 7 and 9 of 12 tasks and none looped; the failures are wrong
  answers. On the `repo` suite they solved 0, 1 and 3 of 8. One sample per task, so provisional;
  the runs are on the [board](https://huggingface.co/spaces/pearsonkyle/agent-loop-index) under
  "Other suites".
- **Editing a few neurons did not stop loops.** A published two-neuron edit for Gemma 4 E2B was
  not reproduced: 11 of 64 long-list generations loop with it, 12 without, 10 and 17 with two
  random edits of the same shape. A guided search on Bonsai, which loops in 40 of 64, found an
  edit that beats random edits but not the unedited model (38 of 64). Guided edits and run-time
  steering against loops across agent turns were nulls on E2B and E4B as well, and guided edits
  and patching were nulls on LFM3-1.7B, where higher temperature is what cuts looping. Nothing larger
  than E4B was tested. On the full benchmark the edited E2B solves 46% (39/84) against 50% for
  the unedited model (-4 points, -12 to +4) and loops more often, 15% (13/84) against 7% (+8
  points, +1 to +15), with 1 stuck attempt each. Method, tables and limits: [docs/weight-edits.md](docs/weight-edits.md).

## Install

```bash
git clone https://github.com/pearsonkyle/agent-loop-bench && cd agent-loop-bench
pip install -e .                      # the runner needs only the Python standard library
npm i -g @mariozechner/pi-coding-agent   # the harness the leaderboard uses
```

The coding tasks need `bash`, `python3`, `node`, `gcc`, `go` and `rustc`; a language without its
toolchain is skipped with a message.

## Run

```bash
alb selftest --harness bare,pi        # no model needed: checks the detectors and the harness wiring

# a server that is already running, local or hosted
alb run --base-url http://127.0.0.1:8000/v1 --label my-model --samples 3 --out out
alb run --base-url https://api.example.com/v1 --model some-model --label some-model --samples 3 --out out

# a local GGUF, served with llama-server for the length of the run
alb run --gguf my-model-Q4_K_M.gguf --label my-model-q4_k_m --samples 3 --out out

# the same tasks under several sampling settings (penalties x reasoning), one directory per profile
alb matrix --gguf my-model-Q4_K_M.gguf --label my-model-q4_k_m --out out \
    --sampling '{"temperature": 0.7, "top_p": 0.8}' --penalties none,repeat=1.1 --thinking off,on
```

An API key is read from `--api-key`, `$ALB_API_KEY` or `$OPENAI_API_KEY` and is never written to
disk. For a hosted API use `alb matrix --server openai --thinking default`, which sends only
fields such APIs accept.

Each run writes `report.md`, `summary.json`, `attempts.jsonl` and full transcripts under
`<out>/<label>/`. An interrupted run resumes when the same command is run again.

> **The agent runs shell commands.** Run the benchmark in a throwaway container or VM. On Linux as
> root every attempt is sandboxed; elsewhere it is not, and each record says which.

## Contribute a result

```bash
alb submit out/my-model-q4_k_m/none_think-off --model-id my-model-q4_k_m --model-json model.json \
    --server "llama.cpp 9c003a9" --harness-version "pi 0.73.1" --hardware "RTX 4090" --submitter you
alb validate
```

Then open a pull request with the new files under `results/`. Each result records the benchmark
version and commit, the server, the harness and the full sampling settings, so different quants
and sampling parameters of one model sit side by side. [CONTRIBUTING.md](CONTRIBUTING.md) has the
full steps, and also covers adding tasks, harnesses and translations.

## More

- [docs/guide.md](docs/guide.md): harnesses, tasks, what counts as a loop, reading the report,
  setup pitfalls that look like model failures, and how the leaderboard is built and published.
- [Two opt-in suites](docs/guide.md#opt-in-suites-mcp-and-repo), not part of the leaderboard:
  `--suite mcp` is 12 tasks done through the tools of a mock MCP server (issue tracker, SQL
  database, documentation), five of them loop traps in tool form; `--suite repo` is 8 small
  multi-file repositories in Python and JavaScript. The `mcp` suite runs in the `bare` and
  `openai-agents` harnesses; `repo` runs in all of them.

  ```bash
  alb run --base-url http://127.0.0.1:8000/v1 --suite mcp,repo --harness bare --label my-model --out out
  ```
- [results/README.md](results/README.md): the results format.
- [Watching a session while it runs](docs/guide.md#watching-a-session-while-it-runs): `alb monitor`
  fits a classifier on finished runs that flags a session going wrong before it is lost.

## Translator MCP study

The [Mo study](studies/mo-translator) measures two browser translator decoders on multi-step MCP tasks, including when to retry and when to stop. Its restricted harness results are reported separately from the coding leaderboard.

## License

MIT, see [LICENSE](LICENSE).
