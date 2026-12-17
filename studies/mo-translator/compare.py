"""Score complete, paired Mo MCP runs. The output contains no transcripts."""

import json
from pathlib import Path
import statistics
import sys


def read(folder):
    meta = json.loads((folder / "study.json").read_text())
    rows = [json.loads(s) for s in (folder / "mo/attempts.jsonl").read_text().splitlines()]
    if (
        len(rows) != 12
        or len({r["task"] for r in rows}) != 12
        or any(
            r["suite"] != "mcp"
            or r["harness"] != "mo-mcp"
            or r["sample"] != 0
            or not r["steps"]
            or r["ended"] not in ("finished", "turn_cap", "token_cap", "timeout", "model_error")
            for r in rows
        )
    ):
        raise ValueError("Incomplete or invalid MCP run")
    keys = ["success", "loop", "stuck", "steps", "calls", "completion_tokens", "malformed_calls", "seconds", "ended"]
    # Early exports may omit loop counters. Never report missing values as zero.
    have_steps = all("looped_steps" in row for row in rows)
    if have_steps:
        for row in rows:
            n = row["looped_steps"]
            if type(n) is not int or not 0 <= n <= row["steps"]:
                raise ValueError("Invalid count of looped steps")
        keys.append("looped_steps")
    return dict(
        **meta,
        steps=sum(r["steps"] for r in rows),
        looped_steps=sum(r["looped_steps"] for r in rows) if have_steps else None,
        tasks={r["task"]: {k: r[k] for k in keys} for r in rows},
        solved=sum(r["success"] for r in rows),
        loops=sum(r["loop"] for r in rows),
        stuck=sum(r["stuck"] for r in rows),
        unfinished=sum(r["ended"] != "finished" for r in rows),
        calls=sum(r["calls"] for r in rows),
        tokens=sum(r["completion_tokens"] for r in rows),
        median_seconds=statistics.median(r["seconds"] for r in rows),
    )


def compare(old, new):
    if old["options"] != new["options"] or old["script"] != new["script"] or old["tasks"].keys() != new["tasks"].keys():
        raise ValueError("Mismatched MCP runs")
    lost = [t for t, r in old["tasks"].items() if r["success"] and not new["tasks"][t]["success"]]
    failures = {t: [f for f in ("loop", "stuck", "malformed_calls") if r[f]] for t, r in new["tasks"].items()}
    failures = {t: v for t, v in failures.items() if v}
    return dict(
        baseline=old,
        candidate=new,
        lost=lost,
        failures=failures,
        cleared=not lost and not failures and new["unfinished"] == 0 and new["solved"] >= old["solved"],
    )


if __name__ == "__main__":
    a = read(Path(sys.argv[1]))
    print(json.dumps(compare(a, read(Path(sys.argv[2]))) if len(sys.argv) > 2 else a, indent=2))
