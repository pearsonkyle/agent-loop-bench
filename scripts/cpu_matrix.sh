#!/bin/bash
# The reference serving matrix from docs/guide.md ("Reproducing the reference matrix"), one model.
#
#   scripts/cpu_matrix.sh <gguf> <label> '<sampling-json>' [out-dir]
#
#   scripts/cpu_matrix.sh models/Ternary-Bonsai-2-2B-Q2_0.gguf bonsai-2b-q2_0 \
#       '{"temperature":0.7,"top_p":0.8,"top_k":20,"min_p":0.0}'
#   scripts/cpu_matrix.sh models/gemma-4-E2B_q4_0-it.gguf gemma-4-e2b-qat-q4_0 \
#       '{"temperature":1.0,"top_p":0.95,"top_k":64}'
#
# 6 profiles (penalty none / repeat=1.1 / presence=1.5, thinking off / on) x 28 tasks, pi harness.
# Resumable: attempts that already have a record in <out-dir> are skipped, so re-run after a crash.
#
# Environment:
#   LLAMA_SERVER    the llama-server binary (or LLAMA_CPP_DIR, a checkout with build/bin/llama-server;
#                   default: llama-server on PATH)
#   PI_CLI          pi's cli.js, when `pi` is not on PATH
#   LOOPBENCH_HIDE  ':'-separated paths the model must not read (other checkouts, data)
#   WORK_DIR        where attempt workspaces go (default /tmp/lbw; keep it short, pi puts the
#                   absolute path in every tool call)
#   SAMPLES         attempts per task (default 1; the leaderboard needs 3 for the ranked profile)
#   PENALTIES       comma list of penalty profiles (default none,repeat=1.1,presence=1.5)
#   THINKING        comma list of off, on (default off,on)
#   NGL             GPU layers (default 0 = CPU; 99 on a GPU, and raise CONCURRENCY)
set -euo pipefail
[ $# -ge 3 ] || { sed -n 2,20p "$0"; exit 2; }
gguf=$1; label=$2; sampling=$3; out=${4:-out/matrix}
exec alb matrix --gguf "$gguf" --label "$label" --out "$out" \
  --harness pi --suite fresh,traps --samples "${SAMPLES:-1}" --max-turns 40 \
  --penalties "${PENALTIES:-none,repeat=1.1,presence=1.5}" --thinking "${THINKING:-off,on}" \
  --max-tokens 16384 --max-tokens-think 16384 --context-window 131072 \
  --concurrency "${CONCURRENCY:-1}" --attempt-timeout 7200 --ngl "${NGL:-0}" \
  --work-dir "${WORK_DIR:-/tmp/lbw}" --sampling "$sampling"
