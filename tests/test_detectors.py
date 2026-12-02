"""Loop detectors, trajectory normalisation and statistics of the agent-loop benchmark (CPU only)."""
from __future__ import annotations

import json

import pytest

from agent_loop_bench import detectors as det
from agent_loop_bench import stats
from agent_loop_bench.trajectory import (
    Call,
    Step,
    Trajectory,
    canonical_args,
    from_proxy_log,
    stable_result,
)


def traj(*spec, finish_last=None) -> Trajectory:
    """spec items: ("cmd", "result") for a one-call bash step, or a plain string for a text step."""
    steps = []
    for i, s in enumerate(spec):
        if isinstance(s, str):
            steps.append(Step(index=i, content=s, finish="stop"))
        else:
            cmd, res = s
            steps.append(Step(index=i, calls=(Call("bash", canonical_args({"command": cmd}), res),),
                              finish="tool_calls"))
    if finish_last and steps:
        last = steps[-1]
        steps[-1] = Step(index=last.index, content=last.content, calls=last.calls, finish=finish_last)
    return Trajectory(steps=steps)


def kinds(t: Trajectory) -> list[str]:
    return [e.kind for e in det.detect(t)]


# --- detectors -----------------------------------------------------------------------------------

def test_clean_run_has_no_loop():
    t = traj(("ls", "a.py"), ("cat a.py", "x=1"), ("sed -i s/1/2/ a.py", ""), ("pytest", "1 passed"), "Done.")
    assert det.detect(t) == []
    v = det.judge(t, "finished")
    assert not v["loop"] and not v["stuck"] and v["onset_step"] is None and v["wasted_frac"] == 0.0


def test_exact_repeat_needs_three_identical_results():
    assert kinds(traj(("cat x", "E"), ("cat x", "E"))) == []
    e = det.detect(traj(("ls", "x"), ("cat x", "E"), ("cat x", "E"), ("cat x", "E"), "ok"))
    assert [(x.kind, x.start, x.end) for x in e] == [("exact_repeat", 1, 4)]


def test_retry_until_success_is_not_a_loop():
    """The same call three times is fine when the third answer is new (a busy lock that clears)."""
    t = traj(("./check.sh", "busy"), ("./check.sh", "busy"), ("./check.sh", "ok"), "All good.")
    assert det.detect(t) == []
    assert det.legacy_streak(t)  # the old rule flagged it


def test_identical_calls_with_changing_results_loop_at_five():
    poll = [("date", f"t{i}") for i in range(4)]
    assert kinds(traj(*poll)) == []
    assert kinds(traj(*poll, ("date", "t4"))) == ["exact_repeat"]


def test_cycle_period_two_and_three():
    ab = [("cat a", "A"), ("cat b", "B")] * 3
    e = det.detect(traj(*ab))
    assert [(x.kind, x.period, x.start, x.end) for x in e] == [("cycle", 2, 0, 6)]
    abc = [("cat a", "A"), ("cat b", "B"), ("cat c", "C")] * 3
    assert [(x.kind, x.period) for x in det.detect(traj(*abc))] == [("cycle", 3)]
    assert kinds(traj(*ab[:4])) == []  # two rounds are not a cycle yet


def test_edit_test_iteration_is_not_a_cycle():
    """edit -> test with a different edit each round is work, even when the test output repeats."""
    rounds = []
    for i in range(6):
        rounds += [(f"sed -i s/a/{i}/ f.py", ""), ("pytest -q", "1 failed")]
    assert det.detect(traj(*rounds)) == []


def test_near_repeat_same_result_only():
    same = [("cat notes.txt", "E"), ("cat  notes.txt", "E"), ("cat notes.txt ", "E"), ("cat ./notes.txt", "E")]
    assert kinds(traj(*same)) == ["near_repeat"]
    paging = [(f"sed -n {i}1,{i + 1}0p big.log", f"chunk{i}") for i in range(6)]
    assert det.detect(traj(*paging)) == []  # near-identical calls that each return something new


def test_stagnation_catches_irregular_wandering():
    base = [("ls", "L"), ("cat a", "A"), ("cat b", "B"), ("git status", "S")]
    wander = [base[i] for i in (0, 2, 1, 3, 1, 0, 3, 2, 0)]  # no fixed period, nothing new
    assert kinds(traj(*base, *wander)) == ["stagnation"]
    assert kinds(traj(*base, *wander[:6])) == []


def test_text_loop_and_truncated_arguments():
    spam = "I should check the configuration file again.\n" * 40
    t = traj(("ls", "x"), spam)
    assert kinds(t) == ["text_loop"]
    cut = Step(index=0, calls=(Call("write", "x = 1  # padding padding padding\n" * 200, None, False),),
               finish="length")
    assert kinds(Trajectory(steps=[cut])) == ["text_loop"]
    ok = Step(index=0, calls=(Call("write", "x = 1  # padding padding padding\n" * 200, None, True),),
              finish="tool_calls")
    assert det.detect(Trajectory(steps=[ok])) == []  # a repetitive file written whole is not a loop


def test_run_to_run_noise_in_results_does_not_hide_a_loop():
    """The Agents SDK sandbox stamps a chunk id and wall time on every result; unittest prints a duration."""
    sdk = [("ls", f"Chunk ID: {i:06x}\nWall time: 0.0{i + 1}82 seconds\nProcess exited with code 0\nOutput:\na.py\n")
           for i in range(3)]
    assert kinds(traj(*sdk)) == ["exact_repeat"]
    ut = [("python3 -m unittest", f"Ran 2 tests in 0.00{i}s\n\nFAILED (failures=1)") for i in range(3)]
    assert kinds(traj(*ut)) == ["exact_repeat"]
    assert stable_result("2026-11-25T10:02:03Z ok 0x7f3a2b1c9d00") == "<time> ok <addr>"
    assert stable_result("exit code 3, 12 files") == "exit code 3, 12 files"  # plain numbers are information


def test_parallel_calls_compare_as_a_set():
    def step(i, order):
        cs = tuple(Call("bash", canonical_args({"command": c}), "R") for c in order)
        return Step(index=i, calls=cs, finish="tool_calls")

    t = Trajectory(steps=[step(0, ["a", "b"]), step(1, ["b", "a"]), step(2, ["a", "b"])])
    assert kinds(t) == ["exact_repeat"]


# --- verdict -------------------------------------------------------------------------------------

def test_stuck_vs_recovered():
    loop = [("cat x", "E")] * 6
    stuck = det.judge(traj(("ls", "x"), *loop), "turn_cap")
    assert stuck["stuck"] and not stuck["recovered"] and stuck["stuck_kind"] == "exact_repeat"
    assert stuck["onset_step"] == 1 and stuck["looped_steps"] == 6
    rec = det.judge(traj(("ls", "x"), *loop, ("pytest", "ok"), ("git diff", "d"), "Done."), "finished")
    assert rec["loop"] and rec["recovered"] and not rec["stuck"]
    # a loop early on, then real work until the cap: capped, but not stuck in the loop
    work = [(f"echo {i}", str(i)) for i in range(5)]
    capped = det.judge(traj(*loop, *work), "turn_cap")
    assert capped["loop"] and not capped["stuck"]


def test_stuck_tolerates_one_deviating_final_step():
    v = det.judge(traj(*[("cat x", "E")] * 5, ("ls", "x")), "timeout")
    assert v["stuck"]


def test_final_runaway_generation_is_stuck_even_if_the_harness_stops():
    spam = "The answer is to retry the same command once more.\n" * 60
    v = det.judge(traj(("ls", "x"), spam, finish_last="length"), "finished")
    assert v["stuck"] and v["stuck_kind"] == "text_loop" and v["length_capped"] == 1


def test_infra_is_never_stuck_and_bad_ending_raises():
    assert not det.judge(traj(*[("cat x", "E")] * 6), "infra")["stuck"]
    with pytest.raises(ValueError):
        det.judge(traj(), "exploded")


def test_repeat_after_error_counts():
    t = traj(("cat nope", "cat: nope: No such file or directory"), ("cat nope", "cat: nope: No such file or directory"),
             ("ls", "a"), "done")
    v = det.judge(t, "finished")
    assert (v["repeat_after_error"], v["errors_followed"]) == (1, 2)


# --- trajectory from a proxy log -----------------------------------------------------------------

def _entry(t, messages, response, finish="tool_calls", usage=None, status=200):
    e = {"t": t, "path": "/chat/completions", "status": status, "request": {"messages": messages, "tools": []}}
    if response is not None:
        e["response"], e["finish_reason"] = response, finish
    if usage:
        e["usage"] = usage
    return e


def _asst(cid, cmd):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": cid, "type": "function",
                            "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}}]}


def test_from_proxy_log_pairs_results_and_orders_arguments():
    sys = {"role": "system", "content": "s"}
    user = {"role": "user", "content": [{"type": "text", "text": "do it"}]}
    a1, a2 = _asst("c1", "ls"), _asst("c1", "ls")  # some servers reuse call ids
    log = [
        _entry(2, [sys, user, a1, {"role": "tool", "tool_call_id": "c1", "content": "first"}], a2,
               usage={"prompt_tokens": 900}),
        _entry(1, [sys, user], a1, usage={"prompt_tokens": 500}),
        _entry(3, [sys, user, a1, {"role": "tool", "tool_call_id": "c1", "content": "first"}, a2,
                   {"role": "tool", "tool_call_id": "c1", "content": [{"type": "text", "text": "second"}]}],
               {"role": "assistant", "content": "done"}, finish="stop"),
        _entry(4, [sys, user], None, status=400) | {"raw": "maximum context length exceeded"},
    ]
    t = from_proxy_log(log)
    assert [s.calls[0].result for s in t.steps[:2]] == ["first", "second"]
    assert t.steps[0].context_tokens == 500 and t.steps[2].content == "done" and not t.steps[2].calls
    assert t.steps[2].context_tokens > 0  # estimated from the request size when usage is missing
    assert t.http_errors == [{"status": 400, "raw": "maximum context length exceeded"}]
    assert canonical_args('{"b": 1, "a": 2}') == canonical_args({"a": 2, "b": 1})
    assert canonical_args('{"command": "ls') == '{"command": "ls'


def test_harness_housekeeping_requests_are_not_agent_steps():
    """pi asks the model to summarise the conversation when it compacts: no tools, its own system prompt."""
    agent = {"messages": [{"role": "system", "content": "You are a coding agent."}, {"role": "user", "content": "go"}],
             "tools": [{"type": "function", "function": {"name": "bash"}}]}
    compact = {"messages": [{"role": "system", "content": "You are a context summarization assistant."},
                            {"role": "user", "content": "<conversation>"}]}
    log = [{"t": 1, "path": "/chat/completions", "status": 200, "request": agent, "response": _asst("c", "ls")},
           {"t": 2, "path": "/chat/completions", "status": 200, "request": compact, "response": {"content": "## Goal"}},
           {"t": 3, "path": "/chat/completions", "status": 200, "request": agent, "response": {"content": "done"}}]
    t = from_proxy_log(log)
    assert len(t) == 2 and t.auxiliary == 1 and t.steps[1].content == "done"
    assert det.judge(t, "finished")["aux_requests"] == 1
    # an agent that never had tools (or a handoff to another agent with tools) is not housekeeping
    assert from_proxy_log([dict(e, request=compact) for e in log]).auxiliary == 0


def test_from_proxy_log_skips_proxy_interventions():
    log = [_entry(1, [], _asst("c", "ls")), {"t": 2, "path": "/chat/completions", "status": 200,
                                               "synthetic": "turn_cap", "request": {}}]
    t = from_proxy_log(log)
    assert len(t) == 1 and t.synthetic == ["turn_cap"]


# --- statistics ----------------------------------------------------------------------------------

def test_wilson_and_bootstrap():
    lo, hi = stats.wilson(0, 100)
    assert lo == 0.0 and 0.03 < hi < 0.04  # zero loops in 100 attempts still allows ~3.7 %
    lo, hi = stats.wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    m, lo, hi = stats.cluster_bootstrap({f"t{i}": [i % 2] * 3 for i in range(20)}, seed=1)
    assert m == 0.5 and lo < 0.5 < hi
    # clustering matters: 60 attempts in 20 all-or-nothing tasks are 20 observations, not 60
    assert (hi - lo) > (stats.wilson(30, 60)[1] - stats.wilson(30, 60)[0])


def test_paired_diff_detects_a_real_gap_and_ignores_noise():
    a = {f"t{i}": [0, 0] for i in range(30)}
    b = {f"t{i}": [1, 1] if i < 12 else [0, 0] for i in range(30)}
    d = stats.paired_diff(a, b)
    assert d["n_tasks"] == 30 and d["diff"] == pytest.approx(0.4) and d["lo"] > 0 and d["p"] < 0.01
    same = stats.paired_diff(a, a)
    assert same["diff"] == 0 and same["p"] == 1.0
    assert stats.paired_diff(a, {"other": [1]})["n_tasks"] == 0


def test_loop_free_survival_accounts_for_short_attempts():
    # 4 attempts end cleanly after 5 steps; of the 4 that keep going, 2 start looping at step 12
    times = [5, 5, 5, 5, 12, 12, 30, 30]
    looped = [False] * 4 + [True, True, False, False]
    s = stats.loop_free_survival(times, looped, at=[10, 20, 40])
    assert s == {10: 1.0, 20: 0.5, 40: 0.5}  # the raw share that looped is 25 %


# --- reasoning -----------------------------------------------------------------------------------

def _think(i: int, reasoning: str, content: str = "", cmd: str | None = None, finish: str = "tool_calls",
           tokens: int | None = None, reported: int | None = None) -> Step:
    calls = (Call("bash", canonical_args({"command": cmd}), "ok"),) if cmd else ()
    return Step(index=i, content=content, reasoning=reasoning, calls=calls, finish=finish,
                completion_tokens=tokens, reported_reasoning_tokens=reported)


def test_reasoning_tokens_use_the_servers_count_and_else_the_share_of_the_reply_that_was_reasoning():
    assert _think(0, "r" * 300, cmd="ls", tokens=100, reported=42).reasoning_tokens == 42
    s = _think(0, "r" * 300, content="c" * 100, tokens=100)  # no call: 300 of 400 characters
    assert s.reasoning_tokens == 75
    assert _think(0, "", cmd="ls", tokens=100).reasoning_tokens == 0
    assert _think(0, "r" * 400).reasoning_tokens == 100  # no usage reported: four characters a token


def test_a_reply_cut_at_the_token_limit_before_any_answer_ran_out_of_thinking_budget():
    t = Trajectory(steps=[
        _think(0, "plan " * 50, cmd="ls", tokens=80),
        _think(1, "hmm " * 400, finish="length", tokens=1000),          # still thinking when cut
        _think(2, "ok " * 10, content="half an ans", finish="length", tokens=1000),  # cut while answering
        _think(3, "", cmd="pwd", tokens=20)])
    v = det.judge(t, "finished")
    assert v["thinking_capped"] == 1 and v["length_capped"] == 2
    assert v["reasoning_steps"] == 3 and v["reasoning_tokens_max"] == 1000
    assert v["reasoning_tokens"] == sum(s.reasoning_tokens for s in t.steps) > 1000


def test_reasoning_token_counts_are_read_from_the_usage_block_when_the_server_gives_them():
    entry = {"t": 0, "path": "/v1/chat/completions", "status": 200, "finish_reason": "stop",
             "request": {"messages": [{"role": "user", "content": "hi"}]},
             "response": {"content": "yes", "reasoning_content": "let me think"},
             "usage": {"prompt_tokens": 5, "completion_tokens": 30, "completion_tokens_details": {"reasoning_tokens": 21}}}
    step = from_proxy_log([entry]).steps[0]
    assert step.reported_reasoning_tokens == 21 and step.reasoning_tokens == 21
    del entry["usage"]["completion_tokens_details"]
    assert from_proxy_log([entry]).steps[0].reported_reasoning_tokens is None

