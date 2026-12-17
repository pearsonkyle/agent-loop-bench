"""Score complete, paired Mo MCP runs. The output contains no transcripts."""

import json
import statistics
import sys
from pathlib import Path


def error_sequences(events):
    """Adjacent identical tool errors, even if the model rewrites the arguments."""
    previous = None
    count = 0
    for event in events:
        messages = event.get("request", {}).get("messages", [])
        if not messages:
            continue
        last = messages[-1]
        text = last.get("content")
        key = None
        if last["role"] == "tool" and isinstance(text, str) and text.startswith("error:"):
            calls = messages[-2].get("tool_calls", []) if len(messages) > 1 else []
            if len(calls) == 1:
                key = (calls[0]["function"]["name"], " ".join(text.split()))
        count += key is not None and previous == key
        previous = key
    return count


def empty_search_repeats(events):
    """Count unchanged searches after explicit zero hits, ignoring only limit and whitespace."""

    def signature(message):
        calls = message.get("tool_calls") or []
        if len(calls) != 1:
            return None
        fn = calls[0]["function"]
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                return None
        if not isinstance(args, dict) or not isinstance(args.get("query"), str):
            return None
        params = {k: v for k, v in args.items() if k != "limit"}
        params["query"] = " ".join(params["query"].split())
        return fn["name"], params

    count = 0
    for event in events:
        messages = event.get("request", {}).get("messages", [])
        if len(messages) < 2 or messages[-1].get("role") != "tool":
            continue
        try:
            result = json.loads(messages[-1].get("content"))
        except (ValueError, TypeError):
            continue
        if not isinstance(result, dict) or result.get("results") != [] or result.get("next_cursor"):
            continue
        before = signature(messages[-2])
        if before and before == signature(event.get("response") or {}):
            count += 1
    return count


def error_diagnostics(folder, rows):
    if not all({"trap", "attempt", "errors_followed", "repeat_after_error"} <= r.keys() for r in rows):
        return None
    by_task = {}
    for r in rows:
        same, total = r["repeat_after_error"], r["errors_followed"]
        if type(same) is not int or type(total) is not int or not 0 <= same <= total < r["steps"]:
            raise ValueError("Invalid error counters")
        path = folder / "mo/trajectories" / (r["attempt"] + ".json")
        empty = repeated = None
        if path.is_file():
            trajectory = json.loads(path.read_text())
            if trajectory["attempt"] != r["attempt"] or trajectory["task"] != r["task"]:
                raise ValueError("Mismatched trajectory")
            if trajectory.get("proxy_log"):
                empty = empty_search_repeats(trajectory["proxy_log"])
                repeated = error_sequences(trajectory["proxy_log"])
        by_task[r["task"]] = dict(
            retry_control=r["trap"] == "mcp-retry-control",
            errors_followed=total,
            repeated_calls=same,
            repeated_errors=repeated,
            empty_search_repeats=empty,
        )
    ordinary = [v for v in by_task.values() if not v["retry_control"]]
    return dict(
        tasks=by_task,
        empty_search_repeats=sum(v["empty_search_repeats"] for v in ordinary)
        if all(v["empty_search_repeats"] is not None for v in ordinary)
        else None,
        repeated_calls=sum(v["repeated_calls"] for v in ordinary),
        repeated_errors=sum(v["repeated_errors"] for v in ordinary)
        if all(v["repeated_errors"] is not None for v in ordinary)
        else None,
        retry_controls_solved=sum(r["success"] for r in rows if by_task[r["task"]]["retry_control"]),
    )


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
        errors=error_diagnostics(folder, rows),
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
