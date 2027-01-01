# Handoff: rerun the Terminal-Bench harness comparison on a GPU

Paste the block below into a new session (or hand it to a person) on a Linux machine with an NVIDIA
GPU, Docker and internet access. Nothing in it has been run on a GPU yet.

````text
Repository: https://github.com/pearsonkyle/agent-loop-bench (work from main).
Read docs/gpu-handoff.md, docs/harness-loops.md and scripts/harbor/README.md first.

Goal: rerun our Terminal-Bench 2.1 comparison on a GPU with 3 attempts per task, so harnesses can
actually be compared. The CPU run (1 attempt, 4 cores) solved 2 of 105 trials and 80 hit the time
limit, so it says how far each harness got in the time, not which loops less.

Matrix: 3 models x 5 harnesses x 7 tasks x 3 attempts = 315 trials.
  Harnesses: pi 1.12.0, goose v1.64.0, mini-swe-agent 3.1.0, opencode 1.19.6, squishy (main).
  Tasks: fix-git overfull-hbox prove-plus-comm cobol-modernization configure-git-webserver
         portfolio-optimization rstan-to-pystan (default time limits; do not raise them).

Models (check each sha256):
  gemma-4-e4b  google/gemma-4-E4B-it-qat-q4_0-gguf : gemma-4-E4B_q4_0-it.gguf
    676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee
  lfm3-1.7b    LiquidAI/LFM3-1.7B-GGUF : LFM3-1.7B-QAD-Q4_0.gguf
    43a7d09a0e9cba91b63eb7052488b9564569bddfd65754d2e426465e572a7452
  dory2.0-4b   nvidia/NVIDIA-Nemotron-Labs-Dory2.0-4B-GGUF : NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16.gguf
    9cbc59e3100d768affe4372fb0cc5cbc2ed28c3e19529171aadd254f344ccd17

Setup:
  1. llama.cpp, built with -DGGML_CUDA=ON, target llama-server:
       stock (Gemma, LFM3): https://github.com/ggml-org/llama.cpp at 9c003a9
       Dory: https://github.com/shan18/llama.cpp branch nemotron-academia,
             commit c7a2009584dce855eb7dece379010e89f1ceb521 (NVIDIA's model card pins it).
       The Dory fork has only been run on CPU here: check it builds and answers on CUDA.
  2. Harbor 0.30.0 (pip install harbor==0.30.0) and Docker.
  3. Tasks: clone https://github.com/harbor-framework/terminal-bench-2-1 (we used 12b7565) and copy
     the 7 folders above from its tasks/ into ./tasks/.

Serve one model at a time (port 8091, alias exactly as above):
  COMMON="--host 127.0.0.1 --port 8091 -c 65536 -np 1 -ngl 99 -fa on --jinja"
  THINK='{"enable_thinking":true}'
  llama-server -m gemma-4-E4B_q4_0-it.gguf --alias gemma-4-e4b $COMMON --chat-template-kwargs "$THINK" \
    --temp 1.0 --top-p 0.95 --top-k 64
  llama-server -m LFM3-1.7B-QAD-Q4_0.gguf --alias lfm3-1.7b $COMMON --chat-template-kwargs "$THINK" \
    --temp 0.1 --top-k 50
  <fork>/llama-server -m NVIDIA-Nemotron-Labs-Dory2.0-4B-BF16.gguf --alias dory2.0-4b $COMMON \
    --chat-template-kwargs "$THINK" --reasoning on -b 512 -ub 512 --no-context-shift \
    --cache-ram 0 --ctx-checkpoints 4 --temp 1.0 --top-p 0.95 --top-k 0 --min-p 0 --repeat-penalty 1 \
    --override-kv "dory2.num_loops=int:2,dory2.recurrent_kv_cache_mode=str:per_loop"
  Dory's weights alone are 8.2 GB, so it probably needs a 16 GB card or larger.

Run (from the folder holding tasks/, once per served model):
  <repo>/scripts/harbor/run_matrix.sh gemma-4-e4b     # DRY_RUN=1 prints the commands first
Try one task with one attempt before the full run, and check the trial has a trajectory with steps.

Things that went wrong on the CPU run:
  - A leftover server on the port answers for the wrong model. The script checks the alias; also
    restart the server for each model.
  - llama-server's prompt cache pushed Dory into swap and it slowed about 20x. Keep --cache-ram 0
    and watch tokens per second in the server log.
  - opencode's session-naming request held up the task. The script turns it off.
  - AgentSetupTimeoutError means the model was never called: rerun those trials (a new job name and
    -i <task>), and leave the failed folder out when scoring.
  - opencode sometimes hits a broken pipe, still answers, then exits non-zero. Those trials are
    graded; count them and say so.
  - Do not use CONCURRENT>1 unless the server has matching -np and -c (65536 per slot), and say so in
    the write-up: it changes how much work fits in a task's time limit.

Score and publish:
  alb harness-board local jobs/*/ --out results/_external/terminal-bench-local.json \
    --name "Terminal-Bench 2.1, 7 tasks, 3 attempts" --hardware "<GPU name>, llama.cpp CUDA"
  This replaces the CPU rows. Never mix CPU and GPU rows: they are keyed only by model and harness.
  Then update the "one attempt per task" and CPU wording in
  src/agent_loop_bench/space_template/i18n.js (hr_lede, hr_n1, hr_n2) and the section
  "Our own runs" in docs/harness-loops.md, bump the version (version.py) and CHANGELOG, run
  `pytest tests/ -v` and `ruff check src tests`, and open a PR. Merging to main publishes the Space.

Report per model and harness: solved, looped, stuck, hit time limit, and how much the 3 attempts
disagree. Do not rank harnesses on differences of a few trials. Never write tokens or keys to files.
````
