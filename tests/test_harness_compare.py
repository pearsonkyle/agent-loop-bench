"""Comparing another harness's attempts with the board's pi attempts on the same tasks."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_loop_bench import harness_compare


def attempt(task: str, harness: str, *, sample: int = 0, success: bool = True, loop: bool = False,
            stuck: bool = False, ended: str = "finished", steps: int = 5) -> dict:
    return {"task": task, "harness": harness, "sample": sample, "success": success, "loop": loop,
            "stuck": stuck, "ended": ended, "steps": steps}


def write(folder: Path, records: list[dict]) -> Path:
    folder.mkdir(parents=True)
    (folder / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    return folder


@pytest.fixture
def dirs(tmp_path: Path) -> tuple[Path, Path]:
    results = tmp_path / "results"
    write(results / "m1" / "none_think-off", [
        attempt("a", "pi", steps=3),
        attempt("a", "pi", sample=1, success=False),  # only the first sample is compared
        attempt("b", "pi", success=False, ended="turn_cap", loop=True, stuck=True, steps=40),
        attempt("only-pi", "pi"),
    ])
    (results / "m1" / "model.json").write_text(json.dumps({"id": "m1", "name": "Model One"}))
    run = write(tmp_path / "matrix" / "m1-goose" / "none_think-off", [
        attempt("a", "goose", success=False, ended="timeout", steps=7),
        attempt("b", "goose", steps=9),
    ])
    return results, run


def test_compare_pairs_the_same_tasks(dirs: tuple[Path, Path]) -> None:
    results, run = dirs
    summary = harness_compare.compare(results, [run], {"hardware": "4 CPU cores"})
    assert summary["harnesses"] == ["goose", "pi"]
    (model,) = summary["models"]
    assert (model["id"], model["name"], model["tasks"]) == ("m1", "Model One", 2)
    pi, goose = model["rows"]
    # pi ran twice on task "a"; only its first run covers both tasks, so the other is not a full run
    assert pi == {"harness": "pi", "n": 2, "solved": 1, "loop": 1, "stuck": 1, "turn_cap": 1,
                  "timeout": 0, "steps": 43}
    assert goose == {"harness": "goose", "n": 2, "solved": 1, "loop": 0, "stuck": 0, "turn_cap": 0,
                     "timeout": 1, "steps": 16}
    assert [t["task"] for t in model["trials"]] == ["a", "b"]
    assert model["trials"][0]["goose"] == {"pass": False, "loop": False, "stuck": False, "ended": "timeout"}


def test_infrastructure_failures_are_refused(dirs: tuple[Path, Path], tmp_path: Path) -> None:
    results, _ = dirs
    bad = write(tmp_path / "bad" / "m1-goose" / "none_think-off", [attempt("a", "goose", ended="infra")])
    with pytest.raises(ValueError, match="infrastructure"):
        harness_compare.compare(results, [bad], {})


def test_unknown_model_is_refused(dirs: tuple[Path, Path], tmp_path: Path) -> None:
    results, _ = dirs
    other = write(tmp_path / "x" / "nope-goose" / "none_think-off", [attempt("a", "goose")])
    with pytest.raises(ValueError, match="no board entry"):
        harness_compare.compare(results, [other], {})


def test_check_refuses_markup_in_names(dirs: tuple[Path, Path]) -> None:
    results, run = dirs
    summary = harness_compare.compare(results, [run], {})
    summary["models"][0]["rows"][0]["harness"] = "<img>"
    with pytest.raises(ValueError):
        harness_compare.check(summary)


def test_baseline_row_shows_the_spread_of_its_full_runs(dirs: tuple[Path, Path]) -> None:
    results, run = dirs
    with (results / "m1" / "none_think-off" / "attempts.jsonl").open("a") as f:
        f.write(json.dumps(attempt("b", "pi", sample=1, steps=4)) + "\n")
    pi, goose = harness_compare.compare(results, [run], {})["models"][0]["rows"]
    assert pi["runs"] == 2
    assert pi["solved"] == 1  # the paired first run
    assert (pi["min"]["solved"], pi["max"]["solved"]) == (1, 1)
    assert (pi["min"]["loop"], pi["max"]["loop"]) == (0, 1)
    assert (pi["min"]["steps"], pi["max"]["steps"]) == (9, 43)
    assert "runs" not in goose
