#!/bin/bash
# Checkpoint a loop-benchmark run somewhere that outlives the machine, and restore it elsewhere.
#
#   scripts/checkpoint.sh save    <run-root> <repo-dir>   # copy what changed since last time
#   scripts/checkpoint.sh restore <repo-dir> <run-root>   # rebuild the run directory
#   scripts/checkpoint.sh watch   <run-root> <repo-dir> [minutes]   # save in a loop
#
# <run-root> is the --out directory of `alb run` / `alb matrix`; <repo-dir> is any directory. When
# it is inside a git checkout, `watch` also commits and pushes each save (use a results branch). Saved per run: attempts.jsonl (what resuming needs), config, summary, reports, and
# every trajectory as .json.xz (what re-scoring needs; xz removes the repetition between requests, so
# a 400 kB trajectory is about 8 kB). Task workspaces and server logs are not saved.
#
# After `restore`, re-running the same command with the same --out skips every attempt
# that has a record and carries on with the rest.
set -euo pipefail
cmd=${1:-}; a=${2:-}; b=${3:-}
[ -n "$cmd" ] && [ -n "$a" ] && [ -n "$b" ] || { sed -n 2,14p "$0"; exit 2; }

save() {  # save <run-root> <repo-dir>
  local src=$1 dst=$2 f rel
  [ -d "$src" ] || { echo "no run directory at $src"; return 1; }
  mkdir -p "$dst"
  (cd "$src" && find . -type f \( -name attempts.jsonl -o -name config.json -o -name paired-config.json -o -name paired.json -o -name summary.json \
      -o -name report.md -o -name matrix.md \) -not -path '*/_work/*' -not -path '*/_tasks/*') | while read -r rel; do
    mkdir -p "$dst/$(dirname "$rel")"
    cmp -s "$src/$rel" "$dst/$rel" 2>/dev/null || cp "$src/$rel" "$dst/$rel"
  done
  (cd "$src" && find . -type f -path '*/trajectories/*.json') | while read -r rel; do
    f="$dst/$rel.xz"
    [ -f "$f" ] && continue
    mkdir -p "$(dirname "$f")"
    xz -9 -T1 -c "$src/$rel" > "$f.tmp" && mv "$f.tmp" "$f"
  done
}

restore() {  # restore <repo-dir> <run-root>
  local src=$1 dst=$2 rel out
  [ -d "$src" ] || { echo "no checkpoint at $src"; return 1; }
  (cd "$src" && find . -type f -not -name '*.xz' -not -name 'RESUME.md') | while read -r rel; do
    mkdir -p "$dst/$(dirname "$rel")"; cp "$src/$rel" "$dst/$rel"
  done
  (cd "$src" && find . -type f -name '*.json.xz') | while read -r rel; do
    out="$dst/${rel%.xz}"; mkdir -p "$(dirname "$out")"
    [ -f "$out" ] || xz -dc "$src/$rel" > "$out"
  done
  echo "restored $(find "$dst" -name attempts.jsonl | wc -l) run(s), $(cat $(find "$dst" -name attempts.jsonl) /dev/null | wc -l) attempts into $dst"
}

case $cmd in
  save) save "$a" "$b" ;;
  restore) restore "$a" "$b" ;;
  watch)
    every=${4:-30}
    mkdir -p "$b"
    top=$(git -C "$b" rev-parse --show-toplevel 2>/dev/null || true)
    if [ -z "$top" ]; then  # not a git checkout: just keep the copy current
      while :; do
        save "$a" "$b" && echo "$(date -u +%FT%TZ) checkpoint: $(cat $(find "$b" -name attempts.jsonl) /dev/null | wc -l) attempts"
        [ -f "$a/../matrix.DONE" ] || [ -f "$a/DONE" ] && break
        sleep $((every * 60))
      done
      exit 0
    fi
    b=$(cd "$b" && pwd); cd "$top"
    while :; do
      if save "$a" "$b" && [ -n "$(git status --porcelain -- "$b")" ]; then
        n=$(cat $(find "$b" -name attempts.jsonl) /dev/null | wc -l)
        git add -- "$b"
        git commit -q -m "checkpoint: $n attempts recorded" -- "$b" || true
        for i in 1 2 3 4; do git push -q origin HEAD 2>/dev/null && break; sleep $((2 ** i)); done
        echo "$(date -u +%FT%TZ) checkpoint: $n attempts, pushed=$([ "$(git rev-parse HEAD)" = "$(git rev-parse '@{u}' 2>/dev/null)" ] && echo yes || echo no)"
      fi
      [ -f "$a/../matrix.DONE" ] || [ -f "$a/DONE" ] && [ -z "$(git status --porcelain -- "$b")" ] && break
      sleep $((every * 60))
    done ;;
  *) echo "unknown command $cmd"; exit 2 ;;
esac
