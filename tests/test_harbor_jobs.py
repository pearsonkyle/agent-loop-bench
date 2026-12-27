"""Scoring local Harbor job folders (our own Terminal-Bench runs) for loops."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_loop_bench import harbor_jobs


def step(i: int, cmd: str, out: str) -> dict:
    return {"step_id": i, "source": "agent", "message": "",
            "tool_calls": [{"tool_call_id": f"c{i}", "function_name": "bash", "arguments": {"command": cmd}}],
            "observation": {"results": [{"source_call_id": f"c{i}", "content": out}]}}


def trial(job: Path, task: str, *, model: str, harness: str, reward: float | None, exc: str | None,
           steps: list[dict] | None) -> Path:
    d = job / f"{task}__abc123"
    (d / "agent").mkdir(parents=True)
    result = {"task_name": f"terminal-bench/{task}", "agent_info": {"name": harness, "model_info": {"name": model}},
              "verifier_result": {"rewards": {"reward": reward}} if reward is not None else None,
              "exception_info": {"exception_type": exc} if exc else None}
    (d / "result.json").write_text(json.dumps(result))
    if steps is not None:
        (d / "agent" / "trajectory.json").write_text(json.dumps({"steps": steps}))
    return d


@pytest.fixture
def jobs(tmp_path: Path) -> Path:
    root = tmp_path / "jobs"
    a = root / "m-pi"
    trial(a, "fix-git", model="m", harness="pi", reward=1.0, exc=None,
           steps=[step(1, "git status", "clean"), step(2, "git log", "abc")])
    trial(a, "overfull-hbox", model="m", harness="pi", reward=0.0, exc="AgentTimeoutError",
           steps=[step(i, "ls", "same") for i in range(1, 7)])
    b = root / "m-squishy"
    trial(b, "fix-git", model="local/m", harness="squishy", reward=0.0, exc=None, steps=[step(1, "git status", "x")])
    trial(b, "overfull-hbox", model="m", harness="squishy", reward=None, exc="RuntimeError", steps=None)
    (root / "m-pi" / "config.json").write_text("{}")  # job-level files are not trials
    return root


def test_scan_reads_everytrial(jobs: Path) -> None:
    recs = harbor_jobs.scan([jobs / "m-pi", jobs / "m-squishy"])
    assert len(recs) == 4
    by = {(r["harness"], r["task"]): r for r in recs}
    assert by["pi", "fix-git"]["pass"] is True and by["pi", "fix-git"]["loop"] is False
    hbox = by["pi", "overfull-hbox"]
    assert hbox["timeout"] is True and hbox["loop"] is True and hbox["stuck"] is True
    broken = by["squishy", "overfull-hbox"]
    assert broken["scored"] is False and broken["error"] == "RuntimeError" and broken["pass"] is False


def test_summary_has_one_row_per_model_and_harness(jobs: Path) -> None:
    summary = harbor_jobs.summarize(harbor_jobs.scan(sorted(jobs.iterdir())), {"name": "local", "hardware": "4 CPU"})
    assert summary["tasks"] == ["fix-git", "overfull-hbox"]
    assert summary["n_trials"] == 4
    rows = {(r["model"], r["harness"]): r for r in summary["rows"]}
    pi = rows["m", "pi"]
    assert (pi["n"], pi["solved"], pi["loop"], pi["stuck"], pi["timeout"], pi["steps"]) == (2, 1, 1, 1, 1, 8)
    sq = rows["m", "squishy"]
    assert (sq["n"], sq["solved"], sq["other_error"]) == (2, 0, 1)
    assert [t["task"] for t in sq["trials"]] == ["fix-git", "overfull-hbox"]
    assert harbor_jobs.check(summary) is summary


def test_check_rejects_odd_names_and_counts(jobs: Path) -> None:
    summary = harbor_jobs.summarize(harbor_jobs.scan(sorted(jobs.iterdir())), {"name": "local"})
    bad = json.loads(json.dumps(summary))
    bad["rows"][0]["harness"] = "<script>"
    with pytest.raises(ValueError):
        harbor_jobs.check(bad)
    bad = json.loads(json.dumps(summary))
    bad["rows"][0]["solved"] = "1"
    with pytest.raises(ValueError):
        harbor_jobs.check(bad)


def test_scan_rejects_odd_names(tmp_path: Path) -> None:
    trial(tmp_path / "j", "fix-git", model="m;rm", harness="pi", reward=1.0, exc=None, steps=[])
    with pytest.raises(ValueError):
        harbor_jobs.scan([tmp_path / "j"])


def test_setup_timeout_is_an_error_not_a_time_limit(tmp_path: Path) -> None:
    """The harness never started, so the model did not run out of time."""
    job = tmp_path / "job"
    trial(job, "fix-git", model="local/m", harness="opencode", reward=None, exc="AgentSetupTimeoutError", steps=None)
    rec = harbor_jobs.scan([job])[0]
    assert rec["timeout"] is False
    row = harbor_jobs.summarize([rec], {"name": "n", "hardware": "h"})["rows"][0]
    assert (row["timeout"], row["other_error"]) == (0, 1)
