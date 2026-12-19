import runpy
from pathlib import Path

import pytest

from agent_loop_bench import Thresholds, from_proxy_log, judge

cost = runpy.run_path(str(Path(__file__).parents[1] / "studies/mo-translator/loop_cost.py"))["cost"]


def fixture(n, tool=True):
    reply = {"tool_calls": [{"function": {"name": "read", "arguments": "{}"}}]} if tool else {"content": "same"}
    entries = [
        dict(path="/chat/completions", status=200, response=reply, usage={"completion_tokens": i + 2}) for i in range(n)
    ]
    entries.append(dict(path="/chat/completions", synthetic="turn_cap"))
    entries.append(dict(path="/chat/completions", status=500))
    return dict(proxy_log=entries, **judge(from_proxy_log(entries), "finished"))


def test_repeat_cost_excludes_original_call_and_non_agent_responses():
    assert cost(fixture(6), Thresholds()) == dict(
        tokens=27, loop_tokens=27, repeated_tool_turns=5, repeated_tool_tokens=25, errors_without_step_usage=1
    )
    assert cost(fixture(2), Thresholds())["loop_tokens"] == 0
    assert cost(fixture(6, False), Thresholds())["repeated_tool_tokens"] == 0


def test_cost_rejects_missing_usage_or_different_events():
    broken = fixture(6)
    broken["proxy_log"][1]["usage"] = {}
    with pytest.raises(ValueError):
        cost(broken, Thresholds())
    with pytest.raises(ValueError, match="events"):
        cost(dict(fixture(6), events=[]), Thresholds())
