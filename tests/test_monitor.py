"""The session monitor: history features, labels, fitting, scoring, and the CLI (no model needed)."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest

from agent_loop_bench import cli, monitor

TOOLS = [{"type": "function", "function": {"name": "bash", "parameters": {}}}]


def _log(calls: list[tuple[str, str] | None]) -> list[dict]:
    """A proxy log where step i issues ``calls[i]`` = (command, result), or plain text for None."""
    messages: list[dict] = [{"role": "system", "content": "agent"}, {"role": "user", "content": "go"}]
    out = []
    for t, call in enumerate(calls):
        entry = {"t": t, "path": "/v1/chat/completions", "status": 200,
                 "request": {"messages": list(messages), "tools": TOOLS}, "usage": {"prompt_tokens": 100 + 50 * t}}
        if call is None:
            entry["response"] = {"content": f"done {t}"}
            messages.append({"role": "assistant", "content": f"done {t}"})
        else:
            tc = [{"id": f"c{t}", "type": "function",
                   "function": {"name": "bash", "arguments": json.dumps({"command": call[0]})}}]
            entry["response"] = {"content": "", "tool_calls": tc}
            messages.append({"role": "assistant", "content": "", "tool_calls": tc})
            messages.append({"role": "tool", "tool_call_id": f"c{t}", "content": call[1]})
        out.append(entry)
    return out


def _traj(attempt: str, task: str, calls: list, ended: str = "finished", **extra) -> dict:
    return {"attempt": attempt, "task": task, "label": "m/none_think-off", "harness": "pi", "ended": ended,
            "stuck": False, "proxy_log": _log(calls), **extra}


def _write_run(root: Path, trajectories: list[dict], name: str = "run") -> Path:
    run = root / name
    (run / "trajectories").mkdir(parents=True)
    for t in trajectories:
        (run / "trajectories" / f"{t['attempt']}.json").write_text(json.dumps(t))
    return run


def test_a_step_is_churn_only_when_it_repeats_a_call_and_learns_nothing_new():
    rows = monitor.rows_from_trajectory(_traj("a", "t", [
        ("ls", "a.py"), ("pytest", "1 failed"), ("ls", "a.py"),  # step 2: same call, same result
        ("pytest", "1 passed in 0.31s"), ("pytest", "1 passed in 0.52s"),  # 3: new result; 4: only the time differs
        ("cat a.py", "x"), None]))
    assert [r["churn"] for r in rows] == [False, False, True, False, True, False, False]
    assert [r["revisit"] for r in rows] == [False, False, True, True, True, False, False]


def test_features_describe_only_what_happened_before_the_step():
    rows = monitor.rows_from_trajectory(_traj("a", "t", [("ls", "x"), ("ls", "x"), ("ls", "x"), ("pwd", "/")]))
    f = [dict(zip(monitor.FEATURES, r["x"], strict=True)) for r in rows]
    assert f[0]["futile_so_far"] == 0 and f[1]["futile_so_far"] == 0  # step 1 is futile, but not yet known
    assert f[2]["futile_so_far"] == 1 and f[3]["futile_so_far"] == 2 and f[3]["futile_recent"] == 2
    assert [x["since_new_call"] for x in f] == [0, 0, 1, 2] and f[3]["distinct_calls"] == 1
    assert [x["step"] for x in f] == [0, 1, 2, 3] and f[1]["log_prompt_tokens"] > f[0]["log_prompt_tokens"]


def test_history_can_be_fed_one_step_at_a_time_as_a_live_monitor_would():
    from agent_loop_bench import trajectory

    traj = _traj("a", "t", [("ls", "x"), ("ls", "x"), ("pwd", "/"), ("ls", "x")])
    steps = trajectory.from_proxy_log(traj["proxy_log"]).steps
    h = monitor.SessionHistory()
    live = []
    for s in steps:
        live.append(h.features(s.context_tokens))
        h.observe(s)
    assert live == [r["x"] for r in monitor.rows_from_trajectory(traj)]


def test_lost_means_out_of_turns_or_time_or_stuck_and_other_endings_are_left_out():
    calls = [("ls", "x"), None]
    assert [r["lost"] for r in monitor.rows_from_trajectory(_traj("a", "t", calls, "turn_cap"))] == [True, True]
    assert [r["lost"] for r in monitor.rows_from_trajectory(_traj("a", "t", calls, "timeout"))] == [True, True]
    assert [r["lost"] for r in monitor.rows_from_trajectory(_traj("a", "t", calls, "finished"))] == [False, False]
    assert [r["lost"] for r in monitor.rows_from_trajectory(_traj("a", "t", calls, "finished", stuck=True))] == [True, True]
    assert [r["lost"] for r in monitor.rows_from_trajectory(_traj("a", "t", calls, "infra"))] == [None, None]


def test_auc_counts_ties_as_half_and_needs_both_classes():
    assert monitor.auc([0.1, 0.4, 0.35, 0.8], [False, False, True, True]) == 0.75
    assert monitor.auc([1.0, 1.0], [False, True]) == 0.5
    assert monitor.auc([1.0, 2.0], [True, True]) is None


def _runs(tmp_path: Path, n_tasks: int = 12, seed: int = 0) -> Path:
    """Half the attempts wander into repeating ``ls``; the others keep making new calls."""
    rng = random.Random(seed)
    trajs = []
    for i in range(n_tasks):
        for sample in range(2):
            bad = (i + sample) % 2 == 0
            calls = [(f"cmd{j}", f"out{j}") for j in range(rng.randint(2, 4))]
            calls += [("ls", "same")] * 8 if bad else [(f"more{j}", f"o{j}") for j in range(6)]
            trajs.append(_traj(f"task{i}--pi--{sample}", f"task{i}", calls + [None], "turn_cap" if bad else "finished"))
    return _write_run(tmp_path, trajs)


def test_a_fitted_monitor_separates_churn_and_reports_how_it_was_checked(tmp_path):
    rows = monitor.load_rows(_runs(tmp_path))
    model = monitor.fit(rows, "churn", folds=4, seed=0)
    assert model["cv_auc"] > 0.9 and model["cv_auc"] > model["position_auc"]
    assert model["features"] == list(monitor.FEATURES) and model["folds"] == 4
    assert model["n_pos"] == sum(r["churn"] for r in rows) and model["tasks"] == 12
    assert model["trained_on"] == ["m/none_think-off"] and model["format"] == monitor.FORMAT
    bad = next(r for r in rows if r["churn"] and r["x"][2] >= 2)
    good = next(r for r in rows if not r["churn"] and r["step"] == 0)
    assert monitor.risk(model, bad["x"]) > 0.8 > 0.5 > monitor.risk(model, good["x"])
    assert json.loads(json.dumps(model)) == model  # plain JSON all the way down
    assert model["short_of"] == {"positive_attempts": {"have": 12, "need": 30}}  # 12 tasks are enough, 12 attempts not


def test_folds_never_split_a_task_and_too_little_data_is_refused(tmp_path):
    rows = monitor.load_rows(_runs(tmp_path))
    folds = monitor.group_folds([r["task"] for r in rows], [r["churn"] for r in rows], 4, 0)
    assert sorted(i for f in folds for i in f) == list(range(len(rows)))
    owner = {}
    for n, f in enumerate(folds):
        for i in f:
            assert owner.setdefault(rows[i]["task"], n) == n
    with pytest.raises(ValueError, match="positive"):
        monitor.fit([r for r in rows if not r["churn"]], "churn")
    with pytest.raises(ValueError, match="target"):
        monitor.fit(rows, "loop")


def test_evaluate_scores_other_runs_and_says_how_early_an_alert_would_come(tmp_path):
    model = monitor.fit(monitor.load_rows(_runs(tmp_path / "a")), "lost", folds=4)
    report = monitor.evaluate(model, monitor.load_rows(_runs(tmp_path / "b", seed=7)))
    assert report["auc"] > 0.8 and report["n"] > 0 and report["target"] == "lost"
    alert = next(a for a in report["alerts"] if a["threshold"] == 0.7)  # at 0.5 the first steps, alike in both, already alert
    assert alert["caught"] > 0.9 and alert["false_alarms"] < 0.2  # of lost / of kept attempts
    assert alert["median_steps_left"] >= 3
    with pytest.raises(ValueError, match="features"):
        monitor.evaluate({**model, "features": ["step"]}, [])


def test_cli_fits_then_evaluates_and_writes_plain_json(tmp_path, capsys):
    a, b = _runs(tmp_path / "a"), _runs(tmp_path / "b", seed=3)
    out = tmp_path / "monitor.json"
    assert cli.main(["monitor", "fit", str(a), "--target", "churn", "--out", str(out), "--folds", "4"]) == 0
    model = json.loads(out.read_text())
    said = capsys.readouterr().out
    assert model["target"] == "churn" and "held-out AUROC" in said and "too little data" in said
    report = tmp_path / "eval.json"
    assert cli.main(["monitor", "eval", str(b), "--monitor", str(out), "--out", str(report)]) == 0
    assert json.loads(report.read_text())["auc"] > 0.9
    assert "alert" in capsys.readouterr().out
    assert cli.main(["monitor", "fit", str(tmp_path / "missing"), "--out", str(out)]) == 2
