"""Account for measured completion tokens inside loop events in one paired study."""

import json
import sys
from pathlib import Path

from agent_loop_bench import Thresholds, from_proxy_log, judge
from agent_loop_bench.bilingual import LANGUAGES, collect, read


def cost(full, thresholds):
    trajectory = from_proxy_log(full["proxy_log"])
    verdict = judge(trajectory, full["ended"], thresholds)
    for key in ("steps", "calls", "events", "looped_steps", "loop", "stuck", "completion_tokens"):
        if verdict[key] != full[key]:
            raise ValueError(f"Changed trajectory or detector for {key}")
    tokens = [step.completion_tokens for step in trajectory.steps]
    if any(type(n) is not int or n < 0 for n in tokens) or sum(tokens) != full["completion_tokens"]:
        raise ValueError("Missing or inconsistent step usage")
    # Event ranges include the initial attempt. Attribute only later iterations
    # to exact tool repetition, and count overlapping indices just once.
    looped = set()
    repeats = set()
    for event in verdict["events"]:
        start, end = event["start"], event["end"]
        looped.update(range(start, end))
        if event["kind"] == "exact_repeat":
            repeats.update(i for i in range(start + 1, end) if trajectory.steps[i].calls)
    return dict(
        tokens=sum(tokens),
        loop_tokens=sum(tokens[i] for i in looped),
        repeated_tool_turns=len(repeats),
        repeated_tool_tokens=sum(tokens[i] for i in repeats),
        errors_without_step_usage=len(trajectory.http_errors),
    )


def audit(folder):
    label, scores, expected = read(folder)
    controls = json.loads((folder / "paired-config.json").read_text())["controls"]
    thresholds = Thresholds(**controls["thresholds"])
    result = {}
    for language in LANGUAGES:
        path = folder / language
        rows = collect(path, set(expected), language)
        tasks = []
        for key, row in sorted(rows.items()):
            name = row["attempt"]
            if Path(name).name != name:
                raise ValueError("Invalid trajectory name")
            full = json.loads((path / "trajectories" / (name + ".json")).read_text())
            if any(full[k] != v for k, v in row.items()):
                raise ValueError("Unmatched saved trajectory")
            tasks.append(
                dict(task=key[0], harness=key[1], sample=key[2], success=row["success"], **cost(full, thresholds))
            )
        totals = {
            k: sum(t[k] for t in tasks)
            for k in (
                "tokens",
                "loop_tokens",
                "repeated_tool_turns",
                "repeated_tool_tokens",
                "errors_without_step_usage",
            )
        }
        if totals["tokens"] != scores["totals"][language]["completion_tokens"]:
            raise ValueError("Unmatched paired token total")
        result[language] = dict(totals=totals, tasks=tasks)
    return dict(label=label, model=scores["identity"]["model"], protocol=scores["protocol"], languages=result)


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1])), indent=2))
