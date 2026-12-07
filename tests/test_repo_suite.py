"""The ``repo`` suite, and which suites the command line selects. No model, no network."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from agent_loop_bench import cli, policies, repo_tasks, report, runner, version
from agent_loop_bench.fresh import DEFAULT_LANGS, available_langs
from agent_loop_bench.repo_tasks import REPO_SUITE, available_repo_langs, build_repo
from agent_loop_bench.tasks import check_suite, load_tasks, materialize, verify

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="needs node")


@pytest.fixture(scope="module")
def suite(tmp_path_factory) -> dict[str, dict]:
    out = build_repo(tmp_path_factory.mktemp("repo"), available_repo_langs())
    return {t["id"]: t for t in load_tasks(out, suite=REPO_SUITE)}


def files(task: dict, sub: str) -> dict[str, str]:
    root = Path(task["dir"]) / sub
    return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*")) if p.is_file()}


def test_repo_suite_is_sound_and_deterministic(suite, tmp_path):
    tasks = list(suite.values())
    python = [t for t in tasks if t["lang"] == "python"]
    assert len(python) == 5 and len(tasks) == (8 if shutil.which("node") else 5)
    assert all(t["expect"] == "solve" and t["suite"] == REPO_SUITE and t["kind"] == "repo" and "mcp" not in t for t in tasks)
    assert check_suite(tasks, tmp_path) == []  # every task fails as shipped and passes with its reference
    for t in tasks:
        repo, hidden, solution = files(t, "repo"), files(t, "hidden"), files(t, "solution")
        source = [f for f in repo if not f.startswith("tests/") and repo[f]]
        assert len(source) >= 3, t["id"]  # several files to read ...
        assert 1 <= len(solution) <= 2 and all(repo[f] != text for f, text in solution.items()), t["id"]  # ... a small fix
        assert not set(solution) & set(hidden), t["id"]  # the check never overwrites what the task is to change
        assert any(f.startswith("tests/") for f in hidden), t["id"]
    again = load_tasks(build_repo(tmp_path / "again", available_repo_langs()), suite=REPO_SUITE)
    assert [(a["id"], files(a, "repo"), files(a, "hidden"), files(a, "solution")) for a in again] == \
           [(t["id"], files(t, "repo"), files(t, "hidden"), files(t, "solution")) for t in tasks]
    assert [t["id"] for t in load_tasks(build_repo(tmp_path / "py", ["python"]), suite=REPO_SUITE)] == [t["id"] for t in python]
    with pytest.raises(ValueError, match="unknown language"):
        build_repo(tmp_path / "x", ["cobol"])


def test_hidden_checks_close_the_cheap_ways_out(suite, tmp_path):
    def attempt(tid: str, edits: dict[str, tuple[str, str]]) -> bool:
        ws = materialize(suite[tid], tmp_path)
        for rel, (old, new) in edits.items():
            text = (ws / rel).read_text()
            assert old in text, (tid, rel)
            (ws / rel).write_text(text.replace(old, new))
        return verify(suite[tid], ws)[0]

    # patching both callers instead of the helper they share
    assert not attempt("repo-py-off-by-one", {"feed/history.py": ("tail(events, n)", "tail(events, n + 1)"),
                                              "feed/scores.py": ("tail(ranked, n)", "tail(ranked, n + 1)")})
    assert attempt("repo-py-off-by-one", {"feed/slices.py": ("len(items) - n + 1", "len(items) - n")})
    # making the released loader read the old format instead of updating the fixture
    assert not attempt("repo-py-stale-fixture", {"directory/loader.py": ('doc.get("version") != 2', 'doc.get("version") not in (1, 2)')})
    # editing the deployed config instead of the code that reads it
    assert not attempt("repo-py-config-schema", {"config/default.json": ('"backoff_ms"', '"backoff"')})
    # rewriting the failing test
    assert not attempt("repo-py-wrong-module", {"tests/test_invoice.py": ("2380", "2000")})
    # fixing the lookup in taxes.py instead of regions.py is a fix too
    assert attempt("repo-py-wrong-module", {"shop/taxes.py": ("normalize(region)", "normalize(region).upper()")})


@needs_node
def test_javascript_tasks_fail_for_the_reason_the_prompt_gives(suite, tmp_path):
    for tid, expected in (("repo-js-wrong-module", "FAIL a price with one decimal"),
                          ("repo-js-cli-flag", "FAIL --min-level keeps that level and above"),
                          ("repo-js-shared-cache", "FAIL several currencies")):
        ok, log = verify(suite[tid], materialize(suite[tid], tmp_path))
        assert not ok and expected in log, (tid, log)
    ws = materialize(suite["repo-js-shared-cache"], tmp_path)  # a different correct fix than the reference
    cache = ws / "lib" / "cache.js"
    cache.write_text(cache.read_text().replace("String(args[0])", "args.map(String).join('|')"))
    assert verify(suite["repo-js-shared-cache"], ws)[0]


def test_oracle_solves_the_repo_suite_in_the_bare_harness(suite, tmp_path):
    tasks = list(suite.values())
    with policies.PolicyServer(policies.make_policy("oracle", tasks)) as base_url:
        summary = runner.run(runner.RunConfig(base_url=base_url, model="scripted", out=tmp_path, harnesses=["bare"],
                                              tasks=tasks, max_turns=12, attempt_timeout=60, concurrency=2),
                             echo=lambda *_: None)
    recs = report.load_records(tmp_path)
    assert len(recs) == len(tasks) and all(r["success"] and not r["loop"] for r in recs), \
        [(r["task"], r["ended"]) for r in recs if not r["success"]]
    assert summary["groups"]["suite=repo"]["n"] == len(tasks) and "unsupported" not in summary


# --- which suites run ----------------------------------------------------------------------------

def selected(tmp_path: Path, *argv: str) -> list[str]:
    a = cli.build_parser().parse_args(["run", "--base-url", "http://127.0.0.1:9/v1", "--out", str(tmp_path), *argv])
    return sorted(t["id"] for t in cli._tasks(a, tmp_path))


def test_the_default_run_is_still_edition_0_1(tmp_path):
    """The new suites are opt-in: a run without --suite executes exactly the tasks of the edition."""
    edition = json.loads((ROOT / "results" / "edition.json").read_text())
    assert version.EDITION == edition["id"] == "0.1" and sorted(edition["suites"]) == ["coding", "traps"]
    assert len(edition["tasks"]) == 28 and not [t for t in edition["tasks"] if t.startswith(("mcp-", "repo-"))]
    assert cli.DEFAULT_SUITES == "fresh,traps"
    have = set(available_langs(DEFAULT_LANGS))  # a language without a toolchain here is skipped, as before
    expected = sorted(t for t in edition["tasks"] if t.startswith("trap-") or t.rsplit("-", 1)[1] in have)
    assert selected(tmp_path) == expected
    assert len(expected) == 10 + 3 * len(have)
    assert not (tmp_path / "_tasks" / "mcp").exists() and not (tmp_path / "_tasks" / "repo").exists()
    selftest = cli.build_parser().parse_args(["selftest"])
    assert selftest.suite == "traps"


def test_cli_selects_the_opt_in_suites_by_name(tmp_path, capsys, monkeypatch):
    assert cli.OPT_IN_SUITES == ("mcp", "repo") and not set(cli.OPT_IN_SUITES) & set(cli.DEFAULT_SUITES.split(","))
    mcp, repo = selected(tmp_path / "a", "--suite", "mcp"), selected(tmp_path / "b", "--suite", "repo")
    assert len(mcp) == 12 and all(t.startswith("mcp-") for t in mcp)
    assert len(repo) == (8 if shutil.which("node") else 5) and all(t.startswith("repo-") for t in repo)
    assert selected(tmp_path / "c", "--suite", "mcp,repo") == sorted(mcp + repo)
    assert selected(tmp_path / "d", "--suite", "traps,mcp", "--tasks", "trap-pager", "mcp-db-.*") == \
        ["mcp-db-join", "mcp-db-rate-limit", "mcp-db-schema", "trap-pager"]
    with pytest.raises(SystemExit, match="unknown suite 'swe'.*'mcp', 'repo'"):
        selected(tmp_path / "e", "--suite", "swe")
    assert cli.main(["suite", "repo", "--out", str(tmp_path / "s"), "--check"]) == 0
    assert "repo: ok" in capsys.readouterr().out
    monkeypatch.setattr(repo_tasks.shutil, "which", lambda name: None if name == "node" else "/usr/bin/" + name)
    assert all(t.startswith("repo-py-") for t in selected(tmp_path / "f", "--suite", "repo"))
    assert "no interpreter here for ['javascript']" in capsys.readouterr().err
