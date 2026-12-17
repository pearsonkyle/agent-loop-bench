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
