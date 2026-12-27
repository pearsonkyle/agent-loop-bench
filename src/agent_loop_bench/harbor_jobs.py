"""Score local Harbor job folders, such as our own Terminal-Bench runs, for loops.

Harbor (the runner the Harness Leaderboard uses) writes one folder per job and, inside it, one
folder per trial with ``result.json`` (task, agent, model, reward, exception) and, when the agent
records one, ``agent/trajectory.json`` in ATIF. Each trial gets the same loop verdict as the
Harness Leaderboard's public trajectories (:func:`agent_loop_bench.atif.score`), and the summary
has one row per model and harness.
"""
from __future__ import annotations

import collections
import json
from pathlib import Path

from agent_loop_bench.atif import _NAME, score

COUNTS = ("n", "solved", "loop", "stuck", "timeout", "other_error", "steps")


def _name(value: object, what: str) -> str:
    if not isinstance(value, str) or not _NAME.match(value):
        raise ValueError(f"unexpected {what} {value!r}")
    return value


def _load(path: Path) -> dict | None:
    if not path.is_file():
        return None
    with path.open() as f:
        return json.load(f)


def scan_trial(trial: Path) -> dict | None:
    """One trial's record, or None when the folder holds no ``result.json``."""
    result = _load(trial / "result.json")
    if result is None:
        return None
    agent = result.get("agent_info") or {}
    task = str(result.get("task_name") or trial.name.split("__")[0]).rsplit("/", 1)[-1]
    reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward") or 0
    error = (result.get("exception_info") or {}).get("exception_type") or None
    model = str((agent.get("model_info") or {}).get("name") or "").rsplit("/", 1)[-1]  # "local/x" -> "x"
    doc = _load(trial / "agent" / "trajectory.json")
    verdict = score(doc, result)
    return {"model": _name(model, "model"),
            "harness": _name(agent.get("name"), "harness"), "task": _name(task, "task"),
            "pass": reward >= 1, "scored": verdict is not None,
            "loop": bool(verdict and (verdict["tool_loop"] or verdict["loop"])),
            "stuck": bool(verdict and verdict["stuck"]),
            "ended": verdict["ended"] if verdict else None,
            "steps": len((doc or {}).get("steps") or []),
            # A setup timeout means the harness never started, so it is an error, not a time limit.
            "timeout": bool(error and "Timeout" in error and "Setup" not in error),
            "error": _name(error, "exception") if error else None}


def scan(jobs: list[Path]) -> list[dict]:
    """Every trial in these job folders (job-level files such as ``config.json`` are skipped)."""
    recs = []
    for job in jobs:
        for trial in sorted(p for p in Path(job).iterdir() if p.is_dir() and "__" in p.name):
            rec = scan_trial(trial)
            if rec is not None:
                recs.append(rec)
    return recs


def summarize(records: list[dict], source: dict) -> dict:
    """One row per (model, harness): counts over its trials, plus each trial's outcome."""
    groups: dict[tuple[str, str], list[dict]] = collections.defaultdict(list)
    for r in records:
        groups[r["model"], r["harness"]].append(r)
    rows = []
    for (model, harness), recs in sorted(groups.items()):
        recs.sort(key=lambda r: r["task"])
        rows.append({"model": model, "harness": harness, "n": len(recs),
                     "solved": sum(r["pass"] for r in recs), "loop": sum(r["loop"] for r in recs),
                     "stuck": sum(r["stuck"] for r in recs), "timeout": sum(r["timeout"] for r in recs),
                     "other_error": sum(bool(r["error"]) and not r["timeout"] for r in recs),
                     "steps": sum(r["steps"] for r in recs),
                     "trials": [{k: r[k] for k in ("task", "pass", "loop", "stuck", "timeout", "steps")}
                                for r in recs]})
    return {"source": source, "n_trials": len(records), "tasks": sorted({r["task"] for r in records}),
            "models": sorted({r["model"] for r in records}),
            "harnesses": sorted({r["harness"] for r in records}), "rows": rows}


def check(summary: dict) -> dict:
    """Check the shape of a :func:`summarize` output before it reaches the Space."""
    for key in ("tasks", "models", "harnesses"):
        for value in summary.get(key, []):
            _name(value, key)
    for row in summary.get("rows", []):
        _name(row.get("model"), "model")
        _name(row.get("harness"), "harness")
        if any(type(row.get(k)) is not int for k in COUNTS):
            raise ValueError(f"malformed counts for {row.get('model')}/{row.get('harness')}")
        for t in row.get("trials", []):
            _name(t.get("task"), "task")
            if type(t.get("steps")) is not int:
                raise ValueError(f"malformed trial {t.get('task')!r}")
    return summary
