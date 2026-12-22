"""Results directory and Agent Loop Index: run directories -> results/ -> dataset files and the static Space."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from agent_loop_bench import cli, figure, publish, submit

GENERATED = "2026-11-29T00:00:00Z"
LIMITS = {"max_turns": 40, "max_tokens": 16384, "context_window": 131072, "attempt_timeout": 7200}
BENCH = {"version": "0.1.0", "edition": "0.1", "commit": "abc1234def"}


def _rec(task: str, sample: int, ok: bool, *, suite: str = "fresh", stuck: bool = False,
         ended: str = "finished") -> dict:
    fam, lang = (task.split("-")[2], task.split("-")[3]) if suite == "fresh" else (None, None)
    return {"attempt": f"{task}--pi--{sample}", "label": "x", "model": "/secret/home/user/models/m.gguf",
            "task": task, "suite": suite, "trap": "retry-control" if suite == "traps" else None,
            "lang": lang, "family": fam, "harness": "pi", "sample": sample, "max_turns": 40,
            "context_window": 131072, "sandboxed": True, "seconds": 10.0, "ended": ended, "steps": 5,
            "calls": 4, "loop": stuck, "tool_loop": stuck, "text_loop": False, "stuck": stuck,
            "recovered": False, "kinds": [], "stuck_kind": None, "onset_step": 2 if stuck else None,
            "onset_context_tokens": 100 if stuck else None, "looped_steps": 0, "wasted_frac": 0.0,
            "legacy_streak3": False, "length_capped": 0, "malformed_calls": 0, "aux_requests": 0,
            "completion_tokens": 100, "reasoning_chars": 0, "repeat_after_error": 0, "errors_followed": 0,
            "base_context_tokens": 10, "peak_context_tokens": 20, "tests_pass": ok, "success": ok,
            "harness_detail": "Traceback /secret/home/user/x.py"}


TASKS = [f"fresh-s0-codec-{lang}" for lang in ("c", "go", "python", "rust", "bash", "javascript")] + \
        [f"fresh-s0-table-{lang}" for lang in ("c", "go", "python", "rust", "bash", "javascript")]
TRAPS = ["trap-pager", "trap-big-log"]


def _raw_run(root: Path, n_pass: int, samples: int = 3, stuck: int = 0, thinking: bool = False,
             **config) -> Path:
    """A run directory as ``alb run`` leaves it: local paths included."""
    root.mkdir(parents=True)
    recs = []
    for i, t in enumerate(TASKS + TRAPS):
        for s in range(samples):
            recs.append(_rec(t, s, i < n_pass, suite="traps" if t.startswith("trap") else "fresh",
                             stuck=i >= len(TASKS + TRAPS) - stuck,
                             ended="turn_cap" if i >= len(TASKS + TRAPS) - stuck else "finished"))
    (root / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
    (root / "config.json").write_text(json.dumps({
        "model": "/secret/home/user/models/m.gguf", "out": "/secret/out", "work_dir": "/secret/w",
        "base_url": "http://127.0.0.1:1/v1", "label": "x", "samples": samples, "seed": 0, "concurrency": 1,
        "harnesses": ["pi"], "tasks": TASKS + TRAPS, "bench": BENCH, "temperature": None, "top_p": None,
        "extra_body": {"temperature": 1.0, "repeat_penalty": 1.0,
                       "chat_template_kwargs": {"enable_thinking": thinking}}, **LIMITS, **config}))
    return root


def _model(mid: str, **kw) -> dict:
    return {"name": mid.upper(), "organization": "Org", "weights_repo": f"org/{mid}", "quant": "Q4_0",
            "format": "gguf", "params_b": 2.0, **kw}


def _submit(tmp: Path, results: Path, mid: str, profile: str, n_pass: int, model: dict | None = None, **kw) -> Path:
    raw = _raw_run(tmp / "raw" / mid / profile, n_pass, **kw)
    return submit.submit(raw, results, mid, model=model, server="llama.cpp 9c003a9", harness_version="pi 0.73.1",
                         hardware="4 CPU cores", submitter="someone", submitted="2026-11-29")


@pytest.fixture
def results(tmp_path: Path) -> Path:
    root = tmp_path / "results"
    root.mkdir()
    (root / "edition.json").write_text(json.dumps({
        "id": "0.1", "label": "Agent Loop Index 0.1", "harness": "pi", "limits": LIMITS, "tasks": TASKS + TRAPS}))
    _submit(tmp_path, root, "strong", "none_think-off", 13, _model("strong"))
    _submit(tmp_path, root, "strong", "repeat1.1_think-on", 12, thinking=True)
    _submit(tmp_path, root, "close", "none_think-off", 12, _model("close"))
    _submit(tmp_path, root, "weak", "none_think-off", 2, _model("weak"), samples=1, stuck=3)
    return root


def _board(results: Path) -> dict:
    return publish.build_board(results, generated=GENERATED)


def test_submit_writes_only_public_fields(results: Path) -> None:
    text = "".join(p.read_text() for p in results.rglob("*") if p.is_file())
    assert "/secret" not in text and "127.0.0.1" not in text
    run = json.loads((results / "strong" / "none_think-off" / "run.json").read_text())
    assert run["bench"] == BENCH and run["server"] == "llama.cpp 9c003a9" and run["limits"] == LIMITS
    assert run["sampling"]["repeat_penalty"] == 1.0 and run["harness"] == "pi" and run["samples"] == 3
    model = json.loads((results / "strong" / "model.json").read_text())
    assert model["id"] == "strong" and model["profile"] == "none_think-off"
    rec = json.loads((results / "weak" / "none_think-off" / "attempts.jsonl").read_text().splitlines()[0])
    assert not set(submit.PRIVATE_KEYS) & set(rec) and rec["task"] and "stuck" in rec
    assert submit.validate(results) == []


def test_submit_refuses_unknown_models_and_bad_ids(results: Path, tmp_path: Path) -> None:
    raw = _raw_run(tmp_path / "raw2", 3)
    kw = {"server": "s", "harness_version": "h"}
    with pytest.raises(ValueError, match="new model"):
        submit.submit(raw, results, "newcomer", **kw)
    with pytest.raises(ValueError, match="must match"):
        submit.submit(raw, results, "../etc", model=_model("x"), **kw)
    with pytest.raises(ValueError, match="unknown fields"):
        submit.submit(raw, results, "newcomer", model=_model("newcomer", colour="red"), **kw)
    with pytest.raises(ValueError, match="loopsbench"):
        submit.submit(raw, results, "newcomer", model=_model("newcomer", loopsbench={"status": "done"}), **kw)
    (raw / "config.json").write_text(json.dumps({k: v for k, v in json.loads(
        (raw / "config.json").read_text()).items() if k != "bench"}))
    with pytest.raises(ValueError, match="benchmark version"):
        submit.submit(raw, results, "newcomer", model=_model("newcomer"), **kw)


def test_validate_reports_what_is_wrong(results: Path, tmp_path: Path) -> None:
    run = results / "close" / "none_think-off"
    lines = (run / "attempts.jsonl").read_text().splitlines()
    (run / "attempts.jsonl").write_text("\n".join(lines[:-1] + [lines[0]]) + "\n")  # one missing, one twice
    manifest = json.loads((run / "run.json").read_text())
    manifest["limits"]["max_turns"] = 80
    manifest["bench"]["edition"] = "0.2"
    manifest["notes"] = "see /home/someone/run.log"
    (run / "run.json").write_text(json.dumps(manifest))
    (results / "weak" / "model.json").write_text(json.dumps({"id": "other", "name": "W", "organization": "O",
                                                             "profile": "missing"}))
    problems = "\n".join(submit.validate(results))
    for want in ("recorded twice", "local file path", "id 'other' must equal", "ranked profile 'missing'"):
        assert want in problems, want
    with pytest.raises(ValueError, match="not valid"):
        _board(results)
    manifest["notes"] = ""
    (run / "run.json").write_text(json.dumps(manifest))
    (run / "attempts.jsonl").write_text("\n".join(lines) + "\n")
    problems = "\n".join(submit.validate(results))
    assert "max_turns=80" in problems and "edition 0.2" in problems
    (run / "attempts.jsonl").write_text("\n".join(lines[:-1]) + "\n")
    assert "same number of attempts" in "\n".join(submit.validate(results))


def test_ranks_by_pass_rate_and_ties_overlapping_entries(results: Path) -> None:
    board = _board(results)
    rows = board["entries"]
    assert [e["id"] for e in rows] == ["strong", "close", "weak"]
    assert [e["rank"] for e in rows] == [1, 1, 3]
    assert rows[0]["tied"] and rows[1]["tied"] and not rows[2]["tied"]
    assert rows[0]["pass"]["rate"] == pytest.approx(13 / 14, abs=1e-3)
    assert rows[0]["pass"]["lo"] <= rows[0]["pass"]["rate"] <= rows[0]["pass"]["hi"]
    assert rows[2]["stuck"]["k"] == 3 and rows[2]["not_finished"]["k"] == 3
    assert rows[0]["coding_pass"]["n"] == 36 and rows[0]["trap_pass"]["n"] == 6
    assert rows[0]["outcomes"] == {"passed": 39, "wrong": 3, "cut_off": 0, "stuck": 0}
    assert rows[2]["outcomes"] == {"passed": 2, "wrong": 9, "cut_off": 0, "stuck": 3}


def test_few_samples_are_provisional(results: Path) -> None:
    rows = {e["id"]: e for e in _board(results)["entries"]}
    assert rows["weak"]["provisional"] and rows["weak"]["samples"] == 1
    assert not rows["strong"]["provisional"] and rows["strong"]["samples"] == 3


def test_profiles_and_breakdowns(results: Path) -> None:
    rows = {e["id"]: e for e in _board(results)["entries"]}
    profs = {p["profile"]: p for p in rows["strong"]["profiles"]}
    assert set(profs) == {"none_think-off", "repeat1.1_think-on"}
    assert profs["repeat1.1_think-on"]["thinking"] is True and profs["none_think-off"]["thinking"] is False
    assert profs["none_think-off"]["default"] and not profs["repeat1.1_think-on"]["default"]
    kinds = {b["kind"] for b in rows["strong"]["breakdown"]}
    assert kinds == {"family", "lang", "trap"}


def test_no_local_paths_leak(results: Path) -> None:
    assert "/secret" not in json.dumps(_board(results))


def test_loopsbench_fields_and_provenance(results: Path, tmp_path: Path) -> None:
    lb = {"status": "partial", "resolved": 1, "tasks": 17, "units_passed": 40, "units": 180,
          "subset": "easy", "commit": "f44331c", "bundle": "c47e13a"}
    model = json.loads((results / "strong" / "model.json").read_text())
    (results / "strong" / "model.json").write_text(json.dumps({**model, "loopsbench": lb}))
    rows = {e["id"]: e for e in _board(results)["entries"]}
    assert rows["weak"]["loopsbench"] == {"status": "not_run"}
    assert rows["strong"]["loopsbench"]["resolved"] == 1
    assert rows["strong"]["bench"] == BENCH and rows["strong"]["server"] == "llama.cpp 9c003a9"
    assert rows["strong"]["sampling"]["temperature"] == 1.0 and rows["strong"]["limits"] == LIMITS
    assert all(p["bench"] == BENCH and p["sampling"] for p in rows["strong"]["profiles"])


def test_write_dataset(results: Path, tmp_path: Path) -> None:
    pq = pytest.importorskip("pyarrow.parquet")
    out = tmp_path / "dataset"
    publish.write_dataset(_board(results), out)
    lb = pq.read_table(out / "leaderboard.parquet").to_pylist()
    assert [r["model_id"] for r in lb] == ["strong", "close", "weak"]
    assert lb[0]["rank"] == 1 and lb[0]["loopsbench_status"] == "not_run" and lb[0]["loopsbench_resolved"] is None
    assert {"pass_rate", "pass_lo", "pass_hi", "stuck_rate", "any_loop_rate", "not_finished_rate",
            "coding_pass_rate", "trap_pass_rate", "provisional", "weights_repo", "sampling", "server",
            "bench_version", "bench_commit", "harness_version"} <= set(lb[0])
    assert lb[0]["bench_version"] == "0.1.0" and json.loads(lb[0]["sampling"])["repeat_penalty"] == 1.0
    tasks = pq.read_table(out / "tasks.parquet").to_pylist()
    assert {t["kind"] for t in tasks} == {"family", "lang", "trap"}
    profs = pq.read_table(out / "profiles.parquet").to_pylist()
    assert len(profs) == 4 and {p["bench_commit"] for p in profs} == {"abc1234def"}
    assert {json.loads(p["sampling"])["chat_template_kwargs"]["enable_thinking"] for p in profs} == {True, False}
    readme = (out / "README.md").read_text()
    assert "Agent Loop Index" in readme and "| =1 | STRONG |" in readme and "config_name: leaderboard" in readme
    assert "id: agent_loop_index" in (out / "eval.yaml").read_text()


def test_write_space(results: Path, tmp_path: Path) -> None:
    out = tmp_path / "space"
    publish.write_space(_board(results), out)
    data = json.loads((out / "data" / "index.json").read_text())
    assert data["name"] == "Agent Loop Index" and data["generated_utc"] == GENERATED
    assert len(data["entries"]) == 3
    for name in ("index.html", "methodology.html", "style.css", "app.js", "i18n.js", "README.md"):
        assert (out / name).is_file(), name
    assert "sdk: static" in (out / "README.md").read_text()
    js = (out / "app.js").read_text()
    assert "innerHTML" not in js  # model names are data: built with textContent only


def test_output_is_deterministic(results: Path, tmp_path: Path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    publish.write_space(_board(results), a)
    publish.write_space(_board(results), b)
    assert (a / "data" / "index.json").read_bytes() == (b / "data" / "index.json").read_bytes()


def test_cli_submit_validate_publish(results: Path, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    raw = _raw_run(tmp_path / "raw" / "fresh-model" / "t0.7", 9)
    card = tmp_path / "model.json"
    card.write_text(json.dumps(_model("fresh-model", base_model="org/fresh")))
    assert cli.main(["submit", str(raw), "--results", str(results), "--model-id", "fresh-model", "--model-json",
                     str(card), "--server", "vLLM 0.27.1", "--harness-version", "pi 0.73.1"]) == 0
    assert (results / "fresh-model" / "t0.7" / "run.json").is_file()
    assert cli.main(["validate", str(results)]) == 0
    out = tmp_path / "out"
    assert cli.main(["publish", str(results), "--out", str(out), "--generated", GENERATED]) == 0
    assert (out / "space" / "data" / "index.json").is_file()
    assert (out / "dataset" / "README.md").is_file()
    assert "fresh-model" in capsys.readouterr().out.lower()
    (results / "fresh-model" / "model.json").write_text("{}")
    assert cli.main(["validate", str(results)]) == 1


def test_readme_figure_and_tables_follow_the_results(results: Path, tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"# Title\n\n{figure.START}\nold\n{figure.END}\n\ntail\n")
    fig = tmp_path / "docs" / "board.svg"
    assert cli.main(["readme", str(results), "--readme", str(readme), "--figure", str(fig), "--check"]) == 1
    assert cli.main(["readme", str(results), "--readme", str(readme), "--figure", str(fig)]) == 0
    assert cli.main(["readme", str(results), "--readme", str(readme), "--figure", str(fig), "--check"]) == 0
    text, image = readme.read_text(), fig.read_text()
    assert text.startswith("# Title") and text.endswith("tail\n") and "old" not in text
    assert "](docs/board.svg)" in text and re.search(r"\| =1 \| STRONG \| Q4_0 \| 93% \[\d+–\d+\] \(39/42\) \|", text)
    assert "`repeat1.1_think-on` | on |" in text and "WEAK *" in text and "4 run(s), 140 attempts" in text
    assert image.startswith("<svg") and image.count("<title>") == 7 and "93%" in image and "/secret" not in image
    # a submit made inside a checkout refreshes both
    (results.parent / "README.md").write_text(text)
    _submit(tmp_path, results, "fourth", "none_think-off", 7, _model("fourth", name="<Fourth & co>"))
    raw = _raw_run(tmp_path / "raw3", 5)
    assert cli.main(["submit", str(raw), "--results", str(results), "--model-id", "fourth", "--profile", "t0.2",
                     "--server", "s", "--harness-version", "h"]) == 0
    assert "updated the board" in capsys.readouterr().out
    assert "&lt;Fourth &amp; co&gt;" in (results.parent / "docs" / "board.svg").read_text()
    with pytest.raises(ValueError, match="no <!-- board:start -->"):
        figure.replace_block("nothing here", "x")


def _submit_mem(tmp: Path, results: Path, mid: str, n_pass: int, memory: dict | None, **kw) -> Path:
    raw = _raw_run(tmp / "rawmem" / mid, n_pass, **kw)
    return submit.submit(raw, results, mid, profile="none_think-off", model=_model(mid), server="s",
                         harness_version="h", submitted="2026-11-29", memory=memory)


def test_memory_is_recorded_and_reaches_the_board(results: Path, tmp_path: Path) -> None:
    dest = _submit_mem(tmp_path, results, "small", 6, {"weights_gb": 1.25, "working_gb": 0.5})
    assert json.loads((dest / "run.json").read_text())["memory"] == {"weights_gb": 1.25, "working_gb": 0.5}
    assert submit.validate(results) == []
    board = _board(results)
    by_id = {e["id"]: e for e in board["entries"]}
    assert by_id["small"]["memory_gb"] == 1.75 and by_id["strong"]["memory_gb"] is None
    rows = {r["model_id"]: r for r in publish.leaderboard_rows(board)}
    assert rows["small"]["memory_gb"] == 1.75 and rows["strong"]["memory_gb"] is None
    assert "memory" not in json.loads((results / "strong" / "none_think-off" / "run.json").read_text())


@pytest.mark.parametrize("memory", [
    {"weights_gb": -1, "working_gb": 1}, {"weights_gb": 1}, {"weights_gb": "a", "working_gb": 1},
    {"weights_gb": 1, "working_gb": 1, "extra": 2}, {"weights_gb": True, "working_gb": 1}])
def test_bad_memory_is_refused(results: Path, tmp_path: Path, memory: dict) -> None:
    with pytest.raises(ValueError, match="memory"):
        _submit_mem(tmp_path, results, "small", 6, memory)
    dest = _submit_mem(tmp_path / "ok", results, "small", 6, {"weights_gb": 1, "working_gb": 1})
    run = json.loads((dest / "run.json").read_text())
    (dest / "run.json").write_text(json.dumps({**run, "memory": memory}))
    assert any("memory" in line for line in submit.validate(results))


def test_memory_figure_follows_the_results(results: Path, tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(f"{figure.START}\n{figure.END}\n")
    fig = tmp_path / "docs" / "board.svg"
    mem = tmp_path / "docs" / "memory.svg"
    assert cli.main(["readme", str(results), "--readme", str(readme), "--figure", str(fig)]) == 0
    assert not mem.exists() and "memory.svg" not in readme.read_text()  # nobody reported memory yet
    _submit_mem(tmp_path, results, "small", 6, {"weights_gb": 1.25, "working_gb": 0.5})
    _submit_mem(tmp_path, results, "large", 13, {"weights_gb": 10.0, "working_gb": 10.5}, stuck=1)
    raw = _raw_run(tmp_path / "rawcli", 9)
    assert cli.main(["submit", str(raw), "--results", str(results), "--model-id", "mid", "--profile", "none_think-off",
                     "--model-json", str(_card(tmp_path, "<Mid>")), "--server", "s", "--harness-version", "h",
                     "--weights-gb", "4", "--working-gb", "2.5"]) == 0  # refreshes the README next to results/
    assert cli.main(["readme", str(results), "--readme", str(readme), "--figure", str(fig), "--check"]) == 0
    image, text = mem.read_text(), readme.read_text()
    assert "](docs/memory.svg)" in text and "| Memory |" in text and "| 20.5 GB |" in text
    assert image.startswith("<svg") and "/secret" not in image and "&lt;Mid&gt;" in image
    for label in ("Solved", "Stuck in a loop", "Did not finish"):
        assert label in image
    assert image.count("<circle") == 9 and "LARGE: 20.5 GB" in image  # three models in each of three panels
    assert "STRONG" not in image  # no memory reported: not on this figure
    mem.write_text("stale")
    assert cli.main(["readme", str(results), "--readme", str(readme), "--figure", str(fig), "--check"]) == 1


def _card(tmp: Path, name: str) -> Path:
    path = tmp / "card.json"
    path.write_text(json.dumps(_model("mid", name=name)))
    return path


def test_reasoning_length_and_exhausted_thinking_reach_the_board(tmp_path: Path) -> None:
    from agent_loop_bench import report

    recs = [_rec(t, 0, True) for t in TASKS]
    for i, r in enumerate(recs):
        r.update(reasoning_steps=4, reasoning_tokens=400 + 100 * (i == 0), reasoning_tokens_max=150 + 850 * (i == 0),
                 thinking_capped=1 if i < 3 else 0, completion_tokens=1000)
    agg = report.summarize(recs)["groups"]["all"]
    assert agg["reasoning_tokens_per_step"] == round((400 * 12 + 100) / 48)
    assert agg["reasoning_tokens_step_max"] == 1000 and agg["reasoning_token_share"] == round(4900 / 12000, 4)
    assert agg["thinking_capped"] == {"k": 3, "n": 12, "steps": 3}
    assert "ran out of thinking budget" in report.markdown(report.summarize(recs, "x")).lower()
    cell = publish._cell(recs)
    assert cell["reasoning_tokens_per_step"] == agg["reasoning_tokens_per_step"] and cell["thinking_capped"]["k"] == 3
    # runs scored before these fields existed say "unknown", never zero
    old = report.summarize([_rec(t, 0, True) for t in TASKS])["groups"]["all"]
    assert old["reasoning_tokens_per_step"] is None and old["thinking_capped"] is None
    # reasoning off: known, and nothing to average
    off = [dict(r, reasoning_steps=0, reasoning_tokens=0, reasoning_tokens_max=0, thinking_capped=0) for r in recs]
    agg = report.summarize(off)["groups"]["all"]
    assert agg["reasoning_tokens_per_step"] is None and agg["thinking_capped"] == {"k": 0, "n": 12, "steps": 0}



def test_intervals_are_shown_wherever_a_rate_is(results: Path) -> None:
    board = _board(results)
    m = board["entries"][0]["pass"]
    lo, hi = round(100 * m["lo"]), round(100 * m["hi"])
    assert lo <= round(100 * m["rate"]) <= hi
    cell = figure._pct(m)
    assert cell == f"{100 * m['rate']:.0f}% [{lo}–{hi}] ({m['k']}/{m['n']})"
    assert figure._pct(None) == "–" and figure._pct({"rate": 0.5, "k": 1, "n": 2}) == "50% (1/2)"
    text = figure.markdown(board)
    assert "95% interval" in text
    # every rate cell of both tables carries its interval
    rows = [ln for ln in text.splitlines() if ln.startswith("| ") and "%" in ln]
    assert rows and all(ln.count("% [") == ln.count("% ") for ln in rows)
    card = publish.dataset_card(board)
    assert cell in card and "95 % interval" in card


def test_license_file_matches_the_package_metadata() -> None:
    root = Path(__file__).resolve().parents[1]
    text = (root / "LICENSE").read_text()
    assert text.startswith("MIT License") and "Permission is hereby granted, free of charge" in text
    assert 'license = { text = "MIT" }' in (root / "pyproject.toml").read_text()


# --- opt-in suites: published beside the board, never ranked ------------------------------------------
MCP_TASKS = ["mcp-db-join", "mcp-docs-config", "mcp-tracker-pager"]


def _submit_suite(tmp: Path, results: Path, mid: str, suite: str, tasks: list[str], n_pass: int,
                  harness: str = "bare") -> Path:
    raw = tmp / "raw" / mid / f"suite-{suite}"
    raw.mkdir(parents=True)
    recs = [{**_rec(t, 0, i < n_pass, suite=suite), "harness": harness, "trap": None}
            for i, t in enumerate(tasks)]
    (raw / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in recs))
    (raw / "config.json").write_text(json.dumps({
        "model": "/secret/home/user/models/m.gguf", "samples": 1, "seed": 0, "concurrency": 1,
        "harnesses": [harness], "tasks": tasks, "bench": {**BENCH, "version": "0.6.0"}, "temperature": None,
        "top_p": None, "extra_body": {"chat_template_kwargs": {"enable_thinking": False}}, **LIMITS}))
    return submit.submit(raw, results, mid, server="llama.cpp 9c003a9", harness_version="alb 0.6.0",
                         submitted="2026-12-08")


def test_opt_in_suites_are_listed_without_changing_the_board(results: Path, tmp_path: Path) -> None:
    before = _board(results)
    _submit_suite(tmp_path, results, "strong", "mcp", MCP_TASKS, 2)
    _submit_suite(tmp_path, results, "weak", "repo", ["repo-py-cli-flag", "repo-js-cli-flag"], 0, harness="pi")
    assert submit.validate(results) == []
    after = _board(results)
    strip = lambda b: [{k: v for k, v in e.items() if k != "suites"} for e in b["entries"]]  # noqa: E731
    assert strip(after) == strip(before)  # ranks, rates and profiles are exactly what they were
    rows = {e["id"]: e for e in after["entries"]}
    assert rows["close"]["suites"] == []
    (mcp,) = rows["strong"]["suites"]
    assert mcp["suite"] == "mcp" and mcp["harness"] == "bare" and mcp["provisional"] is True
    assert (mcp["pass"]["k"], mcp["pass"]["n"]) == (2, 3) and mcp["tasks"] == 3 and mcp["samples"] == 1
    assert mcp["bench"]["version"] == "0.6.0" and mcp["outcomes"]["wrong"] == 1
    assert rows["weak"]["suites"][0]["suite"] == "repo" and rows["weak"]["suites"][0]["pass"]["k"] == 0
    assert set(after["extra_suites"]) == {"mcp", "repo"} and before["extra_suites"] == {}
    assert "/secret" not in json.dumps(after)


def test_a_suite_run_cannot_be_the_ranked_profile(results: Path, tmp_path: Path) -> None:
    _submit_suite(tmp_path, results, "strong", "mcp", MCP_TASKS, 2)
    card = results / "strong" / "model.json"
    card.write_text(json.dumps({**json.loads(card.read_text()), "profile": "suite-mcp"}))
    assert any("suite-mcp" in p and "ranked" in p for p in submit.validate(results))


def test_opt_in_suites_reach_the_dataset_and_the_space(results: Path, tmp_path: Path) -> None:
    pq = pytest.importorskip("pyarrow.parquet")
    publish.write_dataset(_board(results), tmp_path / "plain")
    assert not (tmp_path / "plain" / "suites.parquet").exists()
    assert "config_name: suites" not in (tmp_path / "plain" / "README.md").read_text()
    _submit_suite(tmp_path, results, "strong", "mcp", MCP_TASKS, 2)
    board = publish.publish(results, tmp_path / "out", generated=GENERATED)
    rows = pq.read_table(tmp_path / "out" / "dataset" / "suites.parquet").to_pylist()
    assert len(rows) == 1 and rows[0]["model_id"] == "strong" and rows[0]["suite"] == "mcp"
    assert rows[0]["pass_k"] == 2 and rows[0]["attempts"] == 3 and rows[0]["harness"] == "bare"
    readme = (tmp_path / "out" / "dataset" / "README.md").read_text()
    assert "config_name: suites" in readme and "## Other suites (not ranked)" in readme
    assert len(pq.read_table(tmp_path / "out" / "dataset" / "profiles.parquet").to_pylist()) == 4
    data = json.loads((tmp_path / "out" / "space" / "data" / "index.json").read_text())
    assert data["entries"] == board["entries"]
    js = (tmp_path / "out" / "space" / "app.js").read_text()
    assert "renderSuites" in js and 'id="suites-table"' in (tmp_path / "out" / "space" / "index.html").read_text()


EDIT = {"method": "rank-1 weight edit", "summary": "Push the model away from repeating a tool call it already made.",
        "changes": [{"layers": [10, 12], "module": "mlp.down_proj", "change": "rank-1 update along a loop direction"}],
        "data": "60 contrast pairs of repeated vs new tool calls", "report": "https://github.com/org/repo/blob/main/edit.md",
        "code": "https://github.com/org/repo/tree/main/scripts"}


def _edited(**edit) -> dict:
    return _model("strong-edit", base_model="strong", kind="weight edit", edit={**EDIT, **edit})


def test_an_edited_model_is_validated_and_reaches_the_board(results: Path, tmp_path: Path) -> None:
    _submit(tmp_path, results, "strong-edit", "none_think-off", 11, _edited())
    assert submit.validate(results) == []
    rows = {e["id"]: e for e in _board(results)["entries"]}
    assert rows["strong-edit"]["edit"] == EDIT and rows["strong"]["edit"] is None
    assert rows["strong-edit"]["base_model"] == "strong"
    flat = {r["model_id"]: r for r in publish.leaderboard_rows(_board(results))}
    assert flat["strong-edit"]["edited"] is True and flat["strong"]["edited"] is False
    assert flat["strong-edit"]["edit_method"] == "rank-1 weight edit"
    assert flat["strong-edit"]["edit_layers"] == "mlp.down_proj: 10, 12"
    assert flat["strong-edit"]["edit_report"] == EDIT["report"] and flat["strong"]["edit_layers"] is None


@pytest.mark.parametrize("bad", [
    {"method": ""},                                                   # every edit names its method
    {"summary": "x" * 1001},                                          # why, in a paragraph
    {"changes": []},                                                  # and at least one change
    {"changes": [{"layers": [-1], "module": "mlp", "change": "x"}]},  # layer indices are >= 0
    {"changes": [{"layers": [1], "module": "mlp"}]},                  # each change says what was done
    {"changes": [{"layers": [1], "module": "mlp", "change": "x", "extra": 1}]},
    {"report": "javascript:alert(1)"},                                # links are https only
    {"code": "http://example.com/x"},
    {"surprise": "field"},
])
def test_a_bad_edit_is_refused(bad: dict) -> None:
    edit = {**EDIT, **bad}
    with pytest.raises(ValueError, match="edit"):
        submit.check_model({**_edited(), "id": "strong-edit", "profile": "none_think-off", "edit": edit})


def test_an_edit_needs_a_base_model() -> None:
    card = {**_edited(), "id": "strong-edit", "profile": "none_think-off"}
    for base in (None, "strong-edit"):
        with pytest.raises(ValueError, match="base_model"):
            submit.check_model({**card, "base_model": base})


def test_the_space_has_an_edits_page(results: Path, tmp_path: Path) -> None:
    _submit(tmp_path, results, "strong-edit", "none_think-off", 11, _edited())
    out = publish.write_space(_board(results), tmp_path / "space")
    page = (out / "edits.html").read_text()
    assert 'data-page="edits"' in page and 'id="edits"' in page
    for name in ("index.html", "methodology.html", "edits.html"):
        assert 'href="edits.html"' in (out / name).read_text(), name
    js = (out / "app.js").read_text()
    assert "renderEdits" in js and "innerHTML" not in js


def _harness_summary() -> dict:
    from agent_loop_bench import atif

    recs = [{"harness": "pi", "benchmark": "tb", "model": "m", "effort": "high", "scored": True,
             "tool_loop": i == 0, "stuck": False, "verdict": "pass", "wasted_frac": 0.0} for i in range(4)]
    return atif.summarize(recs, source={"name": "Harness Leaderboard", "release": "v0.1.20"})


def test_board_carries_the_external_harness_summary(results: Path, tmp_path: Path) -> None:
    assert "harness_board" not in _board(results)
    (results / "_external").mkdir()
    (results / "_external" / "harness-leaderboard.json").write_text(json.dumps(_harness_summary()))
    assert submit.validate(results) == []  # the underscore folder is not a model
    board = _board(results)
    assert board["harness_board"]["harnesses"][0]["harness"] == "pi"
    out = publish.write_space(board, tmp_path / "space")
    assert (out / "harnesses.html").is_file()
    assert json.loads((out / "data" / "index.json").read_text())["harness_board"]["n_trials"] == 4


def test_board_rejects_a_malformed_harness_summary(results: Path) -> None:
    bad = _harness_summary()
    bad["harnesses"][0]["harness"] = "<img src=x>"
    (results / "_external").mkdir()
    (results / "_external" / "harness-leaderboard.json").write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        _board(results)


def test_board_carries_the_local_harness_runs(results: Path, tmp_path: Path) -> None:
    from test_harbor_jobs import step, trial

    from agent_loop_bench import harbor_jobs

    assert "harness_runs" not in _board(results)
    jobs = tmp_path / "jobs"
    trial(jobs / "a", "fix-git", model="m", harness="pi", reward=1.0, exc=None, steps=[step(1, "ls", "x")])
    trial(jobs / "b", "fix-git", model="m", harness="squishy", reward=0.0, exc=None, steps=[step(1, "ls", "x")])
    summary = harbor_jobs.summarize(harbor_jobs.scan(sorted(jobs.iterdir())), {"name": "local"})
    (results / "_external").mkdir(exist_ok=True)
    (results / publish.LOCAL_RUNS_FILE).write_text(json.dumps(summary))
    assert submit.validate(results) == []
    board = _board(results)
    assert board["harness_runs"]["n_trials"] == 2
    out = publish.write_space(board, tmp_path / "space")
    assert json.loads((out / "data" / "index.json").read_text())["harness_runs"]["rows"]
    html = (out / "harnesses.html").read_text()
    assert 'id="hr-table"' in html
