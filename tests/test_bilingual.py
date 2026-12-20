import json
import re

import pytest

from agent_loop_bench import bilingual, cli, policies, runner
from agent_loop_bench.fresh import DEFAULT_LANGS, build_fresh
from agent_loop_bench.mcp_tasks import build_mcp
from agent_loop_bench.repo_tasks import REPO_LANGS, build_repo
from agent_loop_bench.tasks import build_traps, load_tasks


def test_every_prompt(tmp_path):
    tasks = []
    for name, build in (("mcp", build_mcp), ("traps", build_traps), ("repo", build_repo)):
        tasks.extend(load_tasks(build(tmp_path / name, REPO_LANGS) if name == "repo" else build(tmp_path / name)))
    assert {t["id"] for t in tasks} == bilingual.PROMPTS.keys()
    tasks.extend(load_tasks(build_fresh(tmp_path / "fresh", 37, DEFAULT_LANGS)))
    assert len(tasks) == 48
    for task in tasks:
        zh = bilingual.translate(task)
        assert re.search("[一-龥]", zh["prompt"])
        assert dict(zh, prompt=task["prompt"]) == task

        def literals(prompt):
            return sorted(re.findall(r"`([^`]+)`", re.sub("<[^>]+>", "<id>", prompt)))

        assert literals(task["prompt"]) == literals(zh["prompt"])
        with pytest.raises(ValueError, match="changed prompt"):
            bilingual.translate(dict(task, prompt="changed"))
        if task["suite"] == "mcp":
            yue = bilingual.translate(task, "yue-Hant")
            assert dict(yue, prompt=task["prompt"]) == task
            assert yue["prompt"] != zh["prompt"]
            assert literals(task["prompt"]) == literals(yue["prompt"])
            with pytest.raises(ValueError, match="changed prompt"):
                bilingual.translate(dict(task, prompt="changed"), "yue-Hant")


@pytest.mark.parametrize("flag, language", [("--paired-zh", "zh-Hans"), ("--paired-yue", "yue-Hant")])
def test_paired_oracle(tmp_path, capsys, flag, language):
    tasks = load_tasks(build_mcp(tmp_path / "fixtures"), ["mcp-tracker-relabel"])
    oracle = policies.make_policy("oracle", tasks + [bilingual.translate(t, language) for t in tasks])
    with policies.PolicyServer(oracle) as url:
        args = [
            "run",
            flag,
            "--out",
            str(tmp_path),
            "--model",
            "oracle",
            "--base-url",
            url,
            "--suite",
            "mcp",
            "--tasks",
            tasks[0]["id"],
            "--harness",
            "bare",
            "--samples",
            "1",
        ]
        for label in ("one", "two"):
            assert cli.main(args + ["--label", label]) == 0
        assert cli.main(args + ["--label", "one"]) == 0
        with pytest.raises(ValueError, match="changed"):
            cli.main(args + ["--label", "one", "--seed", "12"])
    root = tmp_path / "one"
    result = json.loads((root / "paired.json").read_text())
    assert result["both"] == result["n"] == 1
    for lang in ("en", language):
        meta = json.loads((root / lang / "config.json").read_text())
        assert meta["bench"]["edition"].endswith("-paired-v1-" + lang)
        assert meta["concurrency"] == 1
    compare = ["compare-paired", str(root), str(tmp_path / "two")]
    assert cli.main(compare) == 0
    assert f"| two | {language} | 1/1" in capsys.readouterr().out
    manifest = root / "paired-config.json"
    data = json.loads(manifest.read_text())
    data["controls"]["max_tokens"] += 1
    manifest.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="Different protocols"):
        cli.main(compare)


def test_invalid_pairs(tmp_path):
    row = dict(
        task="a", harness="bare", sample=0, prompt_language="en", ended="finished", steps=1, seed=1, sandboxed=True
    )
    key = ("a", "bare", 0)
    log = tmp_path / "attempts.jsonl"
    log.write_text((json.dumps(row) + "\n") * 2)
    with pytest.raises(ValueError, match="duplicated"):
        bilingual.collect(tmp_path, {key}, "en")
    log.write_text(json.dumps(dict(row, ended="infra")))
    with pytest.raises(ValueError, match="Incomplete"):
        bilingual.collect(tmp_path, {key}, "en")
    with pytest.raises(ValueError, match="Unmatched"):
        bilingual.score({key: row}, {key: dict(row, seed=2)})
    (tmp_path / "paired-config.json").touch()
    with pytest.raises(ValueError, match="separate directory"):
        runner.run(runner.RunConfig("unused", "m", tmp_path, [], []))


def test_repeated_clause_without_spaces():
    assert runner.repeated_clause("我再检查一下配置。" * 6)
    assert runner.repeated_clause("Let me check again. " * 6)
    assert not runner.repeated_clause("我再检查一下配置。" * 5 + "操作完成。" + "我再检查一下配置。")
    assert not runner.repeated_clause("好的。" * 6)


def test_generation_error_is_a_failed_attempt(tmp_path):
    key = ("a", "bare", 0)
    log = tmp_path / "attempts.jsonl"
    row = dict(
        task="a",
        harness="bare",
        sample=0,
        prompt_language="zh-Hans",
        ended="model_error",
        steps=0,
        success=True,
        harness_detail="HTTP 500: Failed to parse tool call arguments as JSON",
    )
    log.write_text(json.dumps(row))
    assert bilingual.collect(tmp_path, {key}, "zh-Hans")[key]["success"] is False
    log.write_text(json.dumps(dict(row, harness_detail="HTTP 500: server overloaded")))
    with pytest.raises(ValueError, match="Unusable"):
        bilingual.collect(tmp_path, {key}, "zh-Hans")
