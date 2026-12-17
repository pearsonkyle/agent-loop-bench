import runpy
from pathlib import Path

import pytest

from agent_loop_bench.harnesses import kill_strays

study = runpy.run_path(str(Path(__file__).parents[1] / "studies/mo-translator/compare.py"))


def run(ok=True, loop=False):
    return dict(
        options=[],
        script="v1",
        solved=int(ok),
        unfinished=0,
        tasks={"task": dict(success=ok, loop=loop, stuck=False, malformed_calls=0)},
    )


def test_no_procfs(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "is_symlink", lambda p: False)
    assert kill_strays(tmp_path) == 0


def test_mo_regression():
    compare = study["compare"]
    assert compare(run(), run())["cleared"]
    assert not compare(run(), run(False))["cleared"]
    assert not compare(run(), run(loop=True))["cleared"]
    with pytest.raises(ValueError):
        compare(run(), dict(run(), script="v2"))


def test_model_errors_block_promotion_but_keep_the_run(tmp_path):
    import json

    keys = ("loop", "stuck", "malformed_calls", "calls", "completion_tokens", "seconds")
    rows = [
        dict.fromkeys(keys, 0)
        | dict(task=str(i), suite="mcp", harness="mo-mcp", sample=0, steps=1, ended="finished", success=True)
        for i in range(12)
    ]
    folder = tmp_path / "mo"
    folder.mkdir()
    (tmp_path / "study.json").write_text('{"options":[],"script":"x"}')

    def score(ending):
        rows[0].update(ended=ending, success=False)
        (folder / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
        return study["read"](tmp_path)

    failed = score("model_error")
    assert failed["unfinished"] == 1
    assert failed["looped_steps"] is None
    for row in rows:
        row.update(looped_steps=0)
    rows[0].update(loop=True, steps=12, looped_steps=10)
    stuck = score("turn_cap")
    assert stuck["looped_steps"] == 10
    assert stuck["steps"] == 23
    assert stuck["tasks"]["0"]["looped_steps"] == 10
    rows[0].update(looped_steps=13)
    with pytest.raises(ValueError, match="looped steps"):
        score("turn_cap")
    assert not study["compare"](failed, failed)["cleared"]
    with pytest.raises(ValueError):
        score("infra_error")


def test_repeated_error_even_after_changed_arguments(tmp_path):
    def event(value, message):
        call = dict(function=dict(name="fetch", arguments=value))
        return dict(
            request=dict(messages=[dict(role="assistant", tool_calls=[call]), dict(role="tool", content=message)])
        )

    events = [event("a", "error: unknown key"), event("b", "error:  unknown key"), event("b", "success")]
    assert study["error_sequences"](events + events) == 2
    assert study["error_sequences"]([event("1", "error: x"), event("1", "error: y")]) == 0
    rows = [
        dict(
            task="retry",
            attempt="a",
            trap="mcp-retry-control",
            steps=4,
            errors_followed=2,
            repeat_after_error=2,
            success=True,
        ),
        dict(task="repair", attempt="b", trap=None, steps=3, errors_followed=1, repeat_after_error=1, success=False),
    ]
    diagnostics = study["error_diagnostics"]
    assert diagnostics(tmp_path, [{}]) is None
    result = diagnostics(tmp_path, rows)
    assert result["repeated_calls"] == 1
    assert result["retry_controls_solved"] == 1
    assert result["repeated_errors"] is None
    rows[1]["repeat_after_error"] = 2
    with pytest.raises(ValueError, match="counter"):
        diagnostics(tmp_path, rows)


def test_empty_search_repeats_respect_changed_queries_and_pagination():
    import json

    count = study["empty_search_repeats"]

    def call(query, **extra):
        return dict(tool_calls=[dict(function=dict(name="catalog", arguments=json.dumps(dict(query=query, **extra))))])

    def event(next_call, **result):
        return dict(
            request=dict(messages=[call("rain cloud", limit=3), dict(role="tool", content=json.dumps(result))]),
            response=next_call,
        )

    same = call("rain  cloud", limit=12)
    assert count([event(same, results=[]), event(call("rain cloud"), results=[])]) == 2
    assert count([event(same, results=[1]), event(same, results=[], next_cursor="next")]) == 0
    assert (
        count([event(call("rain"), results=[]), event(call("rain cloud", page=2), results=[]), event({}, results=[])])
        == 0
    )
