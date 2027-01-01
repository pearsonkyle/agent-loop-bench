#!/bin/bash
# Run one served model through every harness on the Terminal-Bench task folders.
#
#   scripts/harbor/run_matrix.sh <model-alias>      (from a folder holding tasks/)
#
# The model must already be served by llama-server under that alias (docs/gpu-handoff.md).
# Environment: SERVER (default http://127.0.0.1:8091, no /v1), ATTEMPTS (3), HARNESSES
# ("pi goose mini-swe-agent opencode squishy"), TASKS (tasks), OUT (jobs), HARBOR (harbor),
# CONCURRENT (1), DRY_RUN=1 to print the commands only. A job folder that exists is skipped.
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
die() { echo "$1" >&2; exit 2; }
[ $# -eq 1 ] || die "usage: run_matrix.sh <model-alias>"
m=$1
SERVER=${SERVER:-http://127.0.0.1:8091} ATTEMPTS=${ATTEMPTS:-3} TASKS=${TASKS:-tasks} OUT=${OUT:-jobs}
HARBOR=${HARBOR:-harbor} CONCURRENT=${CONCURRENT:-1}
HARNESSES=${HARNESSES:-pi goose mini-swe-agent opencode squishy}
[[ $OUT == /* ]] || OUT=$PWD/$OUT
[[ $m =~ ^[A-Za-z0-9._-]+$ ]] || die "bad model alias: $m"
[[ $ATTEMPTS =~ ^[1-9][0-9]*$ ]] || die "ATTEMPTS must be a positive number"
for h in $HARNESSES; do
  case $h in pi|goose|mini-swe-agent|opencode|squishy) ;; *) die "unknown harness: $h" ;; esac
done
export OPENAI_API_KEY=${OPENAI_API_KEY:-sk-local} PYTHONPATH=$here${PYTHONPATH:+:$PYTHONPATH}

if [ -z "${DRY_RUN:-}" ]; then
  curl -sf "$SERVER/v1/models" | grep -q "\"$m\"" || die "no server at $SERVER with the alias $m"
  mkdir -p "$OUT"
  # the task containers must reach a server listening on the host's 127.0.0.1
  printf 'services:\n  main:\n    network_mode: host\n' > "$OUT/host-network.yaml"
  printf 'model:\n  context_window: 65536\n' > "$OUT/mswea.yaml"  # LiteLLM needs a local model's size
fi

for h in $HARNESSES; do
  name=$m-$h
  if [ -z "${DRY_RUN:-}" ] && [ -d "$OUT/$name" ]; then echo "skip $name: $OUT/$name exists"; continue; fi
  cmd=("$HARBOR" run -p "$TASKS" -e docker -k "$ATTEMPTS" -n "$CONCURRENT" -o "$OUT" --job-name "$name" -y
       --api-format openai_chat_completions --extra-docker-compose "$OUT/host-network.yaml")
  case $h in
    pi) cmd+=(-a pi --ak version=1.12.0 -m "openai/$m" --base-url "$SERVER/v1") ;;
    goose) cmd+=(-a goose --ak version=v1.64.0 --ak context_limit=65536 -m "openai/$m" --base-url "$SERVER") ;;
    mini-swe-agent) cmd+=(-a mini-swe-agent --ak version=3.1.0 --ak "config_file=$OUT/mswea.yaml"
                          -m "openai/$m" --base-url "$SERVER/v1") ;;
    # A provider called "openai" would use the Responses API; the naming request would hold up the task.
    opencode) cmd+=(-a opencode --ak version=1.19.6 --ak 'opencode_config={"agent":{"title":{"disable":true}}}'
                    -m "local/$m" --base-url "$SERVER/v1") ;;
    squishy) cmd+=(--agent squishy_agent:Squishy -m "openai/$m" --base-url "$SERVER/v1") ;;
  esac
  if [ -n "${DRY_RUN:-}" ]; then echo "${cmd[*]} "; else "${cmd[@]}" || echo "job $name exited $?" >&2; fi
done
