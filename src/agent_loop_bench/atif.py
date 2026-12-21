"""Loop scores for trajectories recorded by other benchmarks, in Harbor's ATIF format.

The Harness Leaderboard (huggingface.co/spaces/harness-hub/harness-leaderboard) publishes the
trajectory of every trial it scores. Each is an ATIF document: a list of steps, where an agent step
carries the model's message, its tool calls and the results that came back. :func:`to_trajectory`
turns one into a :class:`~agent_loop_bench.trajectory.Trajectory`, so the same detectors and verdict
as this benchmark's own runs apply; :func:`summarize` reduces scored trials to one row per harness.

Only tool-call loops are summarized. Text loops depend on what a harness writes into its
trajectory (several record no message text at all), so they are not comparable across harnesses.
"""
from __future__ import annotations

import collections
import re
from typing import Any

from agent_loop_bench.detectors import judge
from agent_loop_bench.stats import wilson
from agent_loop_bench.trajectory import Call, Step, Trajectory, canonical_args, text_of

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/+-]{0,95}$")
KEEP = ("ended", "steps", "calls", "loop", "tool_loop", "text_loop", "stuck", "recovered", "kinds",
        "wasted_frac", "repeat_after_error", "errors_followed", "malformed_calls")


def _results(step: dict) -> list[dict]:
    obs = step.get("observation") or {}
    return [r for r in (obs.get("results") or []) if isinstance(r, dict)]


def to_trajectory(doc: dict) -> Trajectory:
    """The agent steps of an ATIF document, each call paired with its result.

    Results are matched to calls by ``source_call_id``; a harness that leaves the ids out
    (mini-swe-agent) lists them in call order, so they are matched by position instead."""
    steps: list[Step] = []
    for s in doc.get("steps") or []:
        if not isinstance(s, dict) or s.get("source") != "agent":
            continue
        obs = _results(s)
        by_id = {r["source_call_id"]: text_of(r.get("content")) for r in obs if r.get("source_call_id")}
        calls = []
        for i, c in enumerate(s.get("tool_calls") or []):
            if not isinstance(c, dict):
                continue
            result = by_id.get(c.get("tool_call_id"))
            if result is None and not by_id and i < len(obs):
                result = text_of(obs[i].get("content"))
            calls.append(Call(str(c.get("function_name") or ""), canonical_args(c.get("arguments")), result))
        m = s.get("metrics") or {}
        steps.append(Step(index=len(steps), content=text_of(s.get("message")),
                          reasoning=str(s.get("reasoning_content") or ""), calls=tuple(calls),
                          prompt_tokens=m.get("prompt_tokens"), completion_tokens=m.get("completion_tokens")))
    return Trajectory(steps=steps)


def ending(result: dict | None) -> str:
    """How a Harbor trial ended, from its ``result.json``, as one of the detector's endings."""
    exc = (result or {}).get("exception_info")
    if not exc:
        return "finished"
    kind = str(exc.get("exception_type", "") if isinstance(exc, dict) else exc)
    if "Timeout" in kind:
        return "timeout"
    if "ContextLength" in kind or "context" in kind.lower():
        return "context_overflow"
    return "harness_error"


def score(doc: dict | None, result: dict | None) -> dict | None:
    """The loop verdict of one trial, or None when it has no agent steps to score."""
    if not doc:
        return None
    traj = to_trajectory(doc)
    if not traj.steps:
        return None
    verdict = judge(traj, ending(result))
    return {k: verdict[k] for k in KEEP}


def _check(name: Any) -> str:
    if not isinstance(name, str) or not _NAME.match(name):
        raise ValueError(f"unexpected name {name!r} in the scanned trials")
    return name


def _rate(k: int, n: int) -> dict:
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "rate": round(k / n, 4) if n else None, "lo": round(lo, 4), "hi": round(hi, 4)}


def summarize(records: list[dict], source: dict) -> dict:
    """One row per harness: per benchmark, how often a trial had a tool-call loop, was stuck in
    one at the end, and passed, with 95% Wilson intervals over trials."""
    scored = [r for r in records if r.get("scored")]
    cells: dict[str, dict[str, list[dict]]] = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in scored:
        cells[_check(r["harness"])][_check(r["benchmark"])].append(r)
        _check(r["model"])
    benchmarks = sorted({b for per in cells.values() for b in per})
    rows = []
    for harness, per in cells.items():
        out = {}
        for bench, rs in per.items():
            n = len(rs)
            out[bench] = {
                "n": n,
                "models": len({(r["model"], r.get("effort")) for r in rs}),
                "tool_loop": _rate(sum(bool(r["tool_loop"]) for r in rs), n),
                "stuck": _rate(sum(bool(r["stuck"]) for r in rs), n),
                "pass": _rate(sum(r["verdict"] == "pass" for r in rs), n),
                "wasted_steps": round(sum(r.get("wasted_frac", 0.0) for r in rs) / n, 4),
            }
        rows.append({"harness": harness, "cells": out})
    mean_loop = {r["harness"]: sum(c["tool_loop"]["rate"] for c in r["cells"].values()) / len(r["cells"]) for r in rows}
    rows.sort(key=lambda r: (-mean_loop[r["harness"]], r["harness"]))
    return {"source": source, "benchmarks": benchmarks, "n_trials": len(scored),
            "n_unscored": len(records) - len(scored), "harnesses": rows}


# --- scanning the Harness Leaderboard's public bucket ---------------------------------------------
BUCKET = "https://huggingface.co/buckets/harness-hub/harness-leaderboard/resolve/"
TRIAL_FIELDS = ("harness", "model", "effort", "benchmark", "task", "attempt", "verdict", "trial_path")


def fetch_json(path: str, timeout: float = 120.0) -> dict | None:
    """A JSON file of the public bucket, or None when it is missing or unreadable."""
    import json
    import urllib.request

    try:
        with urllib.request.urlopen(BUCKET + path, timeout=timeout) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def scan_trial(row: dict, fetch=fetch_json) -> dict:
    """Score one row of the board's ``trials.csv``: fetch its trajectory and result, run the verdict."""
    path = row["trial_path"]
    if not path.startswith("runs/") or ".." in path:
        raise ValueError(f"unexpected trial path {path!r}")
    rec = score(fetch(path + "agent/trajectory.json"), fetch(path + "result.json"))
    base = {k: row[k] for k in TRIAL_FIELDS}
    return base | ({"scored": False} if rec is None else {"scored": True, **rec})


def scan(trials_csv: str, out: str, *, attempt: str = "1", fetch=fetch_json, workers: int = 8) -> int:
    """Score every scored trial of one attempt in ``trials_csv`` (the board's ``trials.csv.gz``) into
    ``out`` as JSON lines. Resumable: trials already in ``out`` are skipped. Returns how many were added."""
    import concurrent.futures as cf
    import csv
    import gzip
    import json
    from pathlib import Path

    opener = gzip.open if str(trials_csv).endswith(".gz") else open
    with opener(trials_csv, "rt", newline="") as fh:
        rows = [r for r in csv.DictReader(fh) if r["attempt"] == attempt and r["verdict"] != "infra-excluded"]
    path = Path(out)
    done = {json.loads(line)["trial_path"] for line in path.read_text().splitlines() if line} if path.exists() else set()
    todo = [r for r in rows if r["trial_path"] not in done]
    with path.open("a") as fh, cf.ThreadPoolExecutor(workers) as pool:
        for rec in pool.map(lambda r: scan_trial(r, fetch), todo):
            fh.write(json.dumps(rec) + "\n")
    return len(todo)
