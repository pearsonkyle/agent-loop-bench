"""Compare another harness with pi, task for task, on the board's own tasks.

The board ranks every model under pi. A run of the same 28 tasks under another harness is not a
board entry; it is paired here with the first pi sample of the same model, so both sides are one
attempt per task. pi's row also carries the spread of its other full runs, so a difference can be
read against how much pi varies on its own.
"""
from __future__ import annotations

import json
from pathlib import Path

from agent_loop_bench.atif import _NAME

BASELINE = "pi"
COUNTS = ("n", "solved", "loop", "stuck", "turn_cap", "timeout", "steps")


def _samples(profile: Path) -> dict[int, dict[str, dict]]:
    """A profile folder's attempts as ``{sample: {task: record}}``."""
    samples: dict[int, dict[str, dict]] = {}
    with (profile / "attempts.jsonl").open() as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                samples.setdefault(r["sample"], {})[r["task"]] = r
    return samples


def _baseline_row(samples: dict[int, dict[str, dict]], tasks: list[str]) -> dict:
    """pi's counts for its first run, plus the spread over every run that covers these tasks."""
    runs = [_counts(BASELINE, [samples[s][t] for t in tasks])
            for s in sorted(samples) if set(tasks) <= samples[s].keys()]
    row = runs[0]
    if len(runs) > 1:
        row = {**row, "runs": len(runs), "min": {k: min(r[k] for r in runs) for k in COUNTS},
               "max": {k: max(r[k] for r in runs) for k in COUNTS}}
    return row


def _counts(harness: str, records: list[dict]) -> dict:
    return {"harness": harness, "n": len(records), "solved": sum(bool(r["success"]) for r in records),
            "loop": sum(bool(r["loop"]) for r in records), "stuck": sum(bool(r["stuck"]) for r in records),
            "turn_cap": sum(r["ended"] == "turn_cap" for r in records),
            "timeout": sum(r["ended"] == "timeout" for r in records), "steps": sum(r["steps"] for r in records)}


def _outcome(r: dict) -> dict:
    return {"pass": bool(r["success"]), "loop": bool(r["loop"]), "stuck": bool(r["stuck"]), "ended": r["ended"]}


def _pair(results: Path, run: Path) -> dict:
    """One model: ``run`` is ``<out>/<model id>-<harness>/<profile>``."""
    theirs = _samples(run).get(0, {})
    if not theirs:
        raise ValueError(f"{run}: no attempts")
    if any(r["ended"] == "infra" for r in theirs.values()):
        raise ValueError(f"{run}: has infrastructure failures, which are not model outcomes")
    harness = next(iter(theirs.values()))["harness"]
    model_id = run.parent.name.removesuffix(f"-{harness}")
    meta = results / model_id / "model.json"
    if not meta.is_file():
        raise ValueError(f"{run}: no board entry for {model_id!r} in {results}")
    samples = _samples(results / model_id / run.name)
    ours = samples.get(0, {})
    tasks = sorted(theirs.keys() & ours.keys())
    return {"id": model_id, "name": json.loads(meta.read_text())["name"], "tasks": len(tasks),
            "rows": [_baseline_row(samples, tasks), _counts(harness, [theirs[t] for t in tasks])],
            "trials": [{"task": t, BASELINE: _outcome(ours[t]), harness: _outcome(theirs[t])} for t in tasks]}


def compare(results: Path, runs: list[Path], source: dict) -> dict:
    """Pair each run's profile folder with the same model's pi attempts in ``results``."""
    models = sorted((_pair(Path(results), Path(run)) for run in runs), key=lambda m: m["name"])
    return check({"source": source, "models": models,
                  "harnesses": sorted({r["harness"] for m in models for r in m["rows"]})})


def check(summary: dict) -> dict:
    """Check the shape of a :func:`compare` output before it reaches the Space."""
    for model in summary.get("models", []):
        if not _NAME.match(str(model.get("id"))):
            raise ValueError(f"unexpected model id {model.get('id')!r}")
        for row in model.get("rows", []):
            if not _NAME.match(str(row.get("harness"))):
                raise ValueError(f"unexpected harness name {row.get('harness')!r}")
            spreads = [row[k] for k in ("min", "max") if k in row]
            if any(type(c.get(k)) is not int for c in [row, *spreads] for k in COUNTS):
                raise ValueError(f"malformed counts for {model.get('id')}/{row.get('harness')}")
    return summary
