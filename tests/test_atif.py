"""ATIF trajectories (Harbor's format) scored with the loop detector, and the per-harness summary."""
from __future__ import annotations

import pytest

from agent_loop_bench import atif


def _step(i: int, cmd: str, out: str, with_ids: bool = True) -> dict:
    call = {"function_name": "bash", "arguments": {"command": cmd}}
    res = {"content": out}
    if with_ids:
        call["tool_call_id"] = f"c{i}"
        res["source_call_id"] = f"c{i}"
    return {"step_id": i, "source": "agent", "message": f"step {i}", "tool_calls": [call],
            "observation": {"results": [res]}, "metrics": {"prompt_tokens": 100 * i, "completion_tokens": 10}}


def _traj(steps: list[dict]) -> dict:
    return {"schema_version": "ATIF-v1.4", "steps": [{"step_id": 0, "source": "user", "message": "task"}, *steps]}


def test_to_trajectory_matches_results_by_id() -> None:
    t = atif.to_trajectory(_traj([_step(1, "ls", "a b"), _step(2, "cat a", "hello")]))
    assert len(t) == 2  # the user step is not an agent step
    assert t.steps[0].calls[0].name == "bash"
    assert t.steps[1].calls[0].result == "hello"
    assert t.steps[1].prompt_tokens == 200


def test_to_trajectory_falls_back_to_call_order_without_ids() -> None:
    t = atif.to_trajectory(_traj([_step(1, "ls", "a b", with_ids=False)]))
    assert t.steps[0].calls[0].result == "a b"


def test_to_trajectory_tolerates_missing_fields() -> None:
    t = atif.to_trajectory({"steps": [{"source": "agent"}, {"source": "agent", "tool_calls": None}]})
    assert [s.calls for s in t.steps] == [(), ()]


@pytest.mark.parametrize(("result", "want"), [
    ({"exception_info": None}, "finished"),
    ({}, "finished"),
    (None, "finished"),
    ({"exception_info": {"exception_type": "AgentTimeoutError"}}, "timeout"),
    ({"exception_info": {"exception_type": "ContextLengthExceededError"}}, "context_overflow"),
    ({"exception_info": {"exception_type": "NonZeroAgentExitCodeError"}}, "harness_error"),
])
def test_ending(result: dict | None, want: str) -> None:
    assert atif.ending(result) == want


def test_score_flags_a_stuck_repeat_at_timeout() -> None:
    steps = [_step(1, "ls", "x")] + [_step(i, "make", "error: same") for i in range(2, 9)]
    rec = atif.score(_traj(steps), {"exception_info": {"exception_type": "AgentTimeoutError"}})
    assert rec["tool_loop"] and rec["stuck"] and rec["ended"] == "timeout"
    clean = atif.score(_traj([_step(1, "ls", "x"), _step(2, "cat x", "y")]), {})
    assert not clean["loop"] and not clean["stuck"]


def test_score_returns_none_without_agent_steps() -> None:
    assert atif.score({"steps": []}, {}) is None
    assert atif.score(None, {}) is None


def _rec(harness: str, bench: str, model: str, *, loop: bool = False, stuck: bool = False, ok: bool = True) -> dict:
    return {"harness": harness, "benchmark": bench, "model": model, "effort": "high", "scored": True,
            "tool_loop": loop, "stuck": stuck, "verdict": "pass" if ok else "fail", "wasted_frac": 0.5 if loop else 0.0}


def test_summarize_counts_rates_and_intervals() -> None:
    recs = ([_rec("pi", "tb", "m1")] * 8 + [_rec("pi", "tb", "m1", loop=True, stuck=True, ok=False)] * 2
            + [_rec("codex", "tb", "m2", loop=True)] * 5 + [{"harness": "codex", "scored": False}])
    s = atif.summarize(recs, source={"name": "Harness Leaderboard", "release": "v0.1.20"})
    assert s["source"]["release"] == "v0.1.20"
    assert s["benchmarks"] == ["tb"]
    pi = next(r for r in s["harnesses"] if r["harness"] == "pi")
    cell = pi["cells"]["tb"]
    assert cell["n"] == 10 and cell["tool_loop"]["k"] == 2 and cell["stuck"]["k"] == 2 and cell["pass"]["k"] == 8
    assert 0 < cell["tool_loop"]["lo"] < 0.2 < cell["tool_loop"]["hi"] < 1
    assert cell["wasted_steps"] == pytest.approx(0.1)
    assert cell["models"] == 1
    assert s["harnesses"][0]["harness"] == "codex"  # sorted by tool-loop rate, highest first
    assert s["n_trials"] == 15 and s["n_unscored"] == 1


def test_summarize_rejects_unsafe_names() -> None:
    with pytest.raises(ValueError):
        atif.summarize([_rec("<script>", "tb", "m")], source={})


def test_scan_is_resumable_and_skips_other_attempts(tmp_path) -> None:
    import csv
    import json

    rows = [{"harness": "pi", "model": "m", "effort": "high", "benchmark": "tb", "task": f"t{i}", "attempt": a,
             "verdict": v, "trial_path": f"runs/r/tb/t{i}/"} for i, (a, v) in enumerate(
                [("1", "pass"), ("1", "fail"), ("2", "pass"), ("1", "infra-excluded")])]
    trials = tmp_path / "trials.csv"
    with trials.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    seen = []

    def fake(path: str) -> dict | None:
        seen.append(path)
        if path.endswith("trajectory.json"):
            return None if "t1/" in path else _traj([_step(1, "ls", "x")])
        return {}

    out = tmp_path / "scan.jsonl"
    assert atif.scan(str(trials), str(out), fetch=fake, workers=1) == 2
    recs = [json.loads(line) for line in out.open()]
    assert sorted((r["task"], r["scored"]) for r in recs) == [("t0", True), ("t1", False)]
    assert atif.scan(str(trials), str(out), fetch=fake, workers=1) == 0  # nothing left to do


def test_scan_trial_rejects_odd_paths() -> None:
    with pytest.raises(ValueError):
        atif.scan_trial({"trial_path": "../etc/", **dict.fromkeys(atif.TRIAL_FIELDS[:-1], "x")}, fetch=lambda p: None)
