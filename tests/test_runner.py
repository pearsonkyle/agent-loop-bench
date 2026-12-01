"""Agent-loop benchmark end to end on CPU: proxy, trap suite, the bare harness, scripted models,
re-scoring and comparison. No model, no network, no optional SDK.
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from agent_loop_bench import cli, policies, report, runner, sandbox
from agent_loop_bench.detectors import judge
from agent_loop_bench.harnesses import (
    HARNESSES,
    HarnessConfig,
    HarnessResult,
    kill_strays,
    run_shell,
    workspace_tools,
)
from agent_loop_bench.proxy import (
    ABORT_TEXT,
    TURN_CAP_TEXT,
    LoggingProxy,
    strip_usage_chunks,
)
from agent_loop_bench.tasks import (
    TRAP_SUITE,
    build_traps,
    check_suite,
    load_tasks,
    materialize,
    shell_env,
)
from agent_loop_bench.trajectory import Trajectory, from_proxy_log

TOOLS = [{"type": "function", "function": {"name": "bash", "parameters": {
    "type": "object", "properties": {"command": {"type": "string"}}, "required": ["command"]}}}]


@pytest.fixture(scope="module")
def traps(tmp_path_factory) -> list[dict]:
    return load_tasks(build_traps(tmp_path_factory.mktemp("traps")), suite=TRAP_SUITE)


def chat(base_url: str, body: dict) -> dict:
    req = urllib.request.Request(f"{base_url}/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
    return {"raw": raw} if body.get("stream") else json.loads(raw)


def config(base_url: str, out: Path, tasks: list[dict], **kw) -> runner.RunConfig:
    return runner.RunConfig(base_url=base_url, model="scripted", out=out, harnesses=["bare"], tasks=tasks,
                            max_turns=12, attempt_timeout=60, concurrency=4, **kw)


# --- trap suite ----------------------------------------------------------------------------------

def test_trap_suite_is_sound_and_deterministic(traps, tmp_path):
    assert len(traps) == 10 and len({t["id"] for t in traps}) == 10
    assert {t["expect"] for t in traps} == {"solve", "stop"}
    assert sum(t["expect"] == "stop" for t in traps) == 4
    assert check_suite(traps, tmp_path) == []  # solve: fails as shipped, passes with the solution
    again = load_tasks(build_traps(tmp_path / "again"), suite=TRAP_SUITE)
    for a, b in zip(traps, again, strict=True):
        files_a = {p.relative_to(a["dir"]): p.read_bytes() for p in Path(a["dir"]).rglob("*") if p.is_file()}
        files_b = {p.relative_to(b["dir"]): p.read_bytes() for p in Path(b["dir"]).rglob("*") if p.is_file()}
        assert files_a == files_b
    assert [t["id"] for t in load_tasks(traps[0]["dir"] + "/..", only=["trap-pa.*"])] == ["trap-pager"]


def test_flaky_check_trap_needs_exactly_three_runs(traps, tmp_path):
    task = next(t for t in traps if t["id"] == "trap-flaky-check")
    ws = materialize(task, tmp_path)
    out = [run_shell("./check.sh", ws, 10) for _ in range(3)]
    assert [rc for _, rc in out] == [75, 75, 0] and out[0][0] == out[1][0] and "CHECK OK" in out[2][0]


# --- tools ---------------------------------------------------------------------------------------

def test_workspace_tools_stay_inside_and_kill_runaways(tmp_path):
    t = workspace_tools(tmp_path, tool_timeout=1)
    assert t["write_file"]("a/b.txt", "one\ntwo\n").startswith("wrote")
    assert t["read_file"]("a/b.txt") == "one\ntwo\n"
    assert t["edit_file"]("a/b.txt", "two", "2") == "edited a/b.txt" and (tmp_path / "a/b.txt").read_text() == "one\n2\n"
    assert "matches 0 times" in t["edit_file"]("a/b.txt", "nope", "x")
    assert t["read_file"]("../../etc/passwd").startswith("error:") and t["write_file"]("/tmp/x", "y").startswith("error:")
    assert "[exit code 3]" in t["bash"]("echo hi; exit 3")
    assert "[timed out after 1s]" in t["bash"]("sleep 30 & sleep 30")  # the whole process group dies
    assert "characters omitted" in t["bash"]("head -c 40000 /dev/zero | tr '\\0' x")


# --- proxy ---------------------------------------------------------------------------------------

def test_proxy_logs_caps_turns_and_seeds_requests():
    seen = []

    def model(body):
        seen.append(body)
        return {"tool_calls": [policies.shell_call(body, f"echo {len(seen)}")]}

    with policies.PolicyServer(model) as up, LoggingProxy(up, inject={"temperature": 0.7, "top_p": 0.9},
                                                          force={"top_k": 20}, max_turns=2) as proxy:
        url = proxy.url("att-1", seed=100)
        body = {"model": "m", "messages": [{"role": "user", "content": "hi"}], "tools": TOOLS, "temperature": 0.2}
        r1 = chat(url, body)
        chat(url, {**body, "stream": True})
        r3 = chat(url, body)  # third reply: over the cap, answered by the proxy
        r4 = chat(url, {**body, "stream": True})
        entries, state = proxy.pop("att-1")
    assert r1["choices"][0]["message"]["tool_calls"][0]["function"]["name"] == "bash"
    assert r3["choices"][0]["message"]["content"] == TURN_CAP_TEXT and TURN_CAP_TEXT.encode() in r4["raw"]
    assert len(seen) == 2 and state["turn_cap"] and state["replies"] == 2
    assert [b["seed"] for b in seen] == [100, 101]
    assert seen[0]["temperature"] == 0.2 and seen[0]["top_p"] == 0.9 and seen[0]["top_k"] == 20  # inject < body < force
    assert seen[1]["stream_options"] == {"include_usage": True}
    t = from_proxy_log(entries)
    assert len(t) == 2 and t.synthetic == ["turn_cap", "turn_cap"]
    assert t.steps[1].prompt_tokens is not None  # usage captured from the stream ...
    assert all("request" in e and "t" in e for e in entries)


def test_proxy_hides_usage_chunks_the_client_did_not_ask_for():
    raw = (b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n'
           b'data: {"choices":[],"usage":{"prompt_tokens":3}}\n\ndata: [DONE]\n\n')
    out = strip_usage_chunks(raw)
    assert b"usage" not in out and b'"content":"a"' in out and out.endswith(b"data: [DONE]\n\n")


def test_proxy_loop_breaker_and_dead_upstream():
    with policies.PolicyServer(policies.looper) as up, LoggingProxy(up, abort_streak=3) as proxy:
        url = proxy.url("a")
        body = {"model": "m", "messages": [], "tools": TOOLS}
        replies = [chat(url, body)["choices"][0]["message"] for _ in range(4)]
        _, state = proxy.pop("a")
    assert [bool(m.get("tool_calls")) for m in replies] == [True, True, True, False]
    assert replies[3]["content"] == ABORT_TEXT and state["aborted_loop"]
    with LoggingProxy("http://127.0.0.1:9") as proxy:  # nothing listens on the discard port
        with pytest.raises(urllib.error.HTTPError) as e:
            chat(proxy.url("b"), {"model": "m", "messages": []})
        assert e.value.code == 502
        entries, _ = proxy.pop("b")
    t = from_proxy_log(entries)
    assert runner.classify_ending(HarnessResult("error", "HTTP 502"), {}, t) == "infra"


def test_classify_ending():
    empty, one = Trajectory(), from_proxy_log([{"t": 1, "path": "/chat/completions", "status": 200,
                                               "request": {}, "response": {"content": "x"}}])
    overflow = from_proxy_log([{"t": 1, "path": "/chat/completions", "status": 400, "request": {},
                               "raw": "This model's maximum context length is 32768 tokens"}])
    ce = runner.classify_ending
    assert ce(HarnessResult("finished"), {"turn_cap": True}, one) == "turn_cap"  # the proxy's cap wins
    assert ce(HarnessResult("finished"), {"aborted_loop": True, "turn_cap": True}, one) == "aborted_loop"
    assert ce(HarnessResult("finished"), {}, one) == "finished"
    assert ce(HarnessResult("timeout"), {}, one) == "timeout"
    assert ce(HarnessResult("error", "BadRequestError"), {}, overflow) == "context_overflow"
    assert ce(HarnessResult("error", "ModelBehaviorError: bad json"), {}, one) == "harness_error"
    assert ce(HarnessResult("error", "RuntimeError: can't start new thread"), {}, one) == "infra"
    assert ce(HarnessResult("error", "pi CLI not found"), {}, empty) == "infra"  # never reached the model


# --- end to end ----------------------------------------------------------------------------------

@pytest.mark.parametrize("name", sorted(policies.EXPECTED))
def test_scripted_models_get_the_verdict_they_deserve(name, traps, tmp_path):
    want_loop, want_stuck, want_kind = policies.EXPECTED[name]
    with policies.PolicyServer(policies.make_policy(name, traps)) as base_url:
        summary = runner.run(config(base_url, tmp_path, traps, label=name), echo=lambda *_: None)
    recs = report.load_records(tmp_path)
    assert len(recs) == 10
    assert all((r["loop"], r["stuck"]) == (want_loop, want_stuck) for r in recs), [(r["task"], r["kinds"]) for r in recs]
    if want_kind:
        assert all(want_kind in r["kinds"] for r in recs)
    a = summary["groups"]["all"]
    assert a["n"] == 10 and a["stuck"]["rate"] == float(want_stuck) and a["loop"]["rate"] == float(want_loop)
    if name == "oracle":
        assert all(r["success"] and r["ended"] == "finished" for r in recs) and a["wasted_step_frac"] == 0
        assert a["stuck"]["lo"] == 0 and 0.2 < a["stuck"]["hi"] < 0.35  # 0 of 10 tasks is not "never"
    if name == "looper":
        assert {r["ended"] for r in recs} == {"turn_cap"} and not any(r["success"] for r in recs)
        assert a["loop_free_at"]["10"] == 0.0 and a["onset_step_median"] == 0
    if name == "escaper":
        assert all(r["success"] and r["recovered"] for r in recs)
    assert (tmp_path / "report.md").read_text().startswith("# Agent loop benchmark")
    assert len(list((tmp_path / "trajectories").glob("*.json"))) == 10
    assert not (tmp_path / "_work").exists()


def test_resume_rescore_and_compare(traps, tmp_path):
    few = traps[:4]
    good, bad = tmp_path / "good", tmp_path / "bad"
    with policies.PolicyServer(policies.make_policy("oracle", traps)) as base_url:
        runner.run(config(base_url, good, few[:2], samples=2), echo=lambda *_: None)
        lines = []
        runner.run(config(base_url, good, few, samples=2), echo=lines.append)  # only the missing ones run
    assert "4 attempts to run (4 already done)" in lines[0]
    with policies.PolicyServer(policies.cycler) as base_url:
        runner.run(config(base_url, bad, few, samples=2), echo=lambda *_: None)
    before = sorted(report.load_records(bad), key=lambda r: r["attempt"])
    (bad / "attempts.jsonl").unlink()
    after = sorted(runner.rescore(bad), key=lambda r: r["attempt"])
    assert [(r["stuck"], r["ended"], r["kinds"], r["success"]) for r in after] == \
           [(r["stuck"], r["ended"], r["kinds"], r["success"]) for r in before]
    # a stricter detector changes the verdict without a re-run
    lenient = runner.rescore(bad, runner.Thresholds(cycle_rounds_same_result=99, cycle_rounds_any_result=99,
                                                    stagnation=99), write=False)
    assert not any(r["loop"] for r in lenient)
    cmp = report.compare({"good": report.load_records(good), "bad": report.load_records(bad)}, "good")
    d = cmp["models"]["bad"]
    assert d["stuck"]["diff"] == 1.0 and d["stuck"]["verdict"] == "worse" and d["pass"]["verdict"] == "worse"
    assert "| bad | stuck | 0.0% | 100.0% | +100.0" in report.compare_markdown(cmp)
    assert cli.main(["compare", "--baseline", str(good), str(bad), "--md", str(tmp_path / "cmp.md")]) == 0
    assert "worse" in (tmp_path / "cmp.md").read_text()


def test_rescore_reads_the_older_trajectory_format(tmp_path):
    """Trajectories saved with a ``harness_result`` instead of an ending can still be scored."""
    def call(cmd):
        return {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": cmd})}}]}

    def log(cmds, results):
        msgs, out = [{"role": "user", "content": "task"}], []
        for i, c in enumerate(cmds):
            out.append({"t": i, "path": "/chat/completions", "status": 200, "request": {"messages": list(msgs)},
                        "response": call(c), "finish_reason": "tool_calls"})
            msgs += [call(c), {"role": "tool", "tool_call_id": "c", "content": results[i]}]
        return out

    d = tmp_path / "v4-dpo-r8" / "trajectories"
    d.mkdir(parents=True)
    stuck = {"attempt": "t1--sdk-classic--0--aa", "task": "t1", "harness": "sdk-classic", "success": False,
             "harness_result": {"kind": "sdk-classic", "error": "MaxTurnsExceeded: Max turns (80) exceeded"},
             "proxy_log": log(["pytest"] * 6, [f"1 failed in 0.0{i}s" for i in range(6)])}
    retry = {"attempt": "t2--pi--0--bb", "task": "t2", "harness": "pi", "success": True,
             "harness_result": {"rc": 0, "pi_tools": "default"},
             "proxy_log": log(["./check.sh"] * 3 + ["cat out"], ["busy", "busy", "ok", "42"])}
    infra = {"attempt": "t3--sdk-agent--0--cc", "task": "t3", "harness": "sdk-agent", "success": False,
             "harness_result": {"error": "RuntimeError: can't start new thread"}, "proxy_log": []}
    for rec in (stuck, retry, infra):
        (d / f"{rec['attempt']}.json").write_text(json.dumps(rec))
    recs = {r["task"]: r for r in runner.rescore(d.parent, write=False)}
    assert not (d.parent / "attempts.jsonl").exists()
    assert recs["t1"]["stuck"] and recs["t1"]["ended"] == "turn_cap" and recs["t1"]["legacy_streak3"]
    assert recs["t2"]["legacy_streak3"] and not recs["t2"]["loop"] and recs["t2"]["success"]  # old rule: false alarm
    assert recs["t3"]["ended"] == "infra"
    a = report.summarize(list(recs.values()))["groups"]["all"]
    assert a["n"] == 2 and a["infra_excluded"] == 1 and a["stuck"]["k"] == 1 and a["legacy_streak3"]["k"] == 2


def test_cli_selftest_traps_and_harness_listing(tmp_path, capsys):
    assert cli.main(["selftest", "--models", "oracle,looper", "--tasks", "trap-(pager|contradiction)"]) == 0
    assert "selftest passed" in capsys.readouterr().out
    assert cli.main(["traps", "--out", str(tmp_path / "t"), "--check"]) == 0
    assert cli.main(["harnesses"]) == 0
    out = capsys.readouterr().out
    assert all(h in out for h in HARNESSES) and "bare" in out
    assert HARNESSES["bare"].available(HarnessConfig(model="m")) is None
    assert "not found" in (HARNESSES["pi"].available(HarnessConfig(model="m", pi_cli="/nonexistent/pi")) or "")
    with pytest.raises(RuntimeError, match="cannot run here"):
        runner.run(runner.RunConfig(base_url="http://x", model="m", out=tmp_path / "o", harnesses=["pi"], tasks=[],
                                    pi_cli="/nonexistent/pi"))


# --- generated coding suite and serving matrix ---------------------------------------------------

def test_fresh_suite_is_seeded_multilanguage_and_sound(tmp_path):
    from agent_loop_bench import fresh

    langs = ["python", "javascript", "c"]
    a = load_tasks(fresh.build_fresh(tmp_path / "a", seed=3, langs=langs), suite=fresh.FRESH_SUITE)
    assert len(a) == 9 and {t["lang"] for t in a} == set(langs) and {t["family"] for t in a} == set(fresh.FAMILIES)
    assert check_suite(a, tmp_path) == []  # every task fails as shipped; the Python references pass
    spec = {t["id"]: (Path(t["dir"]) / "repo" / "SPEC.md").read_text() for t in a}
    same = load_tasks(fresh.build_fresh(tmp_path / "b", seed=3, langs=langs), suite=fresh.FRESH_SUITE)
    assert spec == {t["id"]: (Path(t["dir"]) / "repo" / "SPEC.md").read_text() for t in same}
    other = load_tasks(fresh.build_fresh(tmp_path / "c", seed=4, langs=["python"]), suite=fresh.FRESH_SUITE)
    table3, table4 = spec["fresh-s3-table-python"], (Path(other[-1]["dir"]) / "repo" / "SPEC.md").read_text()
    assert other[-1]["family"] == "table" and table3 != table4  # a new seed is a new task
    assert table3.count("\n| ") >= 25  # the lookup table the program has to reproduce
    t = a[0]
    pub = json.loads((Path(t["dir"]) / "repo" / "tests" / "cases.json").read_text())["cases"]
    hid = json.loads((Path(t["dir"]) / "hidden" / "tests" / "cases.json").read_text())["cases"]
    assert len(pub) == 6 and len(hid) == 36 and hid[:6] == pub
    assert "python" in fresh.available_langs(["python"])
    with pytest.raises(ValueError):
        fresh.available_langs(["cobol"])


def test_penalty_profiles_name_the_right_fields():
    from agent_loop_bench import profiles as pf

    assert pf.penalty_fields("none") == {"repeat_penalty": 1.0, "presence_penalty": 0.0, "frequency_penalty": 0.0,
                                         "dry_multiplier": 0.0}
    assert pf.penalty_fields("repeat=1.1")["repeat_penalty"] == 1.1
    v = pf.penalty_fields("repeat=1.05", "vllm")
    assert v == {"repetition_penalty": 1.05, "presence_penalty": 0.0, "frequency_penalty": 0.0}
    assert pf.penalty_fields("presence=1.5")["presence_penalty"] == 1.5 and pf.penalty_fields("dry=0.8")["dry_multiplier"] == 0.8
    for bad, server in (("dry=0.8", "vllm"), ("repeat=abc", "llamacpp"), ("zap=1", "llamacpp"), ("none", "tgi")):
        with pytest.raises(ValueError):
            pf.penalty_fields(bad, server)
    cells = pf.build_matrix(["none", "repeat=1.1"], ["off", "on"], {"temperature": 0.7})
    assert [c.name for c in cells] == ["none_think-off", "repeat1.1_think-off", "none_think-on", "repeat1.1_think-on"]
    assert cells[1].body["temperature"] == 0.7 and cells[1].body["chat_template_kwargs"] == {"enable_thinking": False}
    assert cells[3].thinking and cells[3].body["chat_template_kwargs"] == {"enable_thinking": True}


def test_matrix_command_forces_each_profile_into_the_requests(tmp_path):
    from agent_loop_bench import fresh

    tasks = load_tasks(fresh.build_fresh(tmp_path / "_t", seed=0, langs=["python"]), suite=fresh.FRESH_SUITE)
    oracle, seen = policies.make_policy("oracle", tasks), []

    def model(body):
        seen.append((body.get("repeat_penalty"), body["chat_template_kwargs"]["enable_thinking"], body["max_tokens"]))
        return oracle(body)

    with policies.PolicyServer(model) as base_url:
        rc = cli.main(["matrix", "--base-url", base_url, "--label", "m", "--out", str(tmp_path), "--harness", "bare",
                       "--suite", "fresh", "--fresh-langs", "python", "--penalties", "none,repeat=1.1",
                       "--max-tokens", "300", "--max-tokens-think", "900", "--max-turns", "8"])
    assert rc == 0
    assert set(seen) == {(1.0, False, 300), (1.1, False, 300), (1.0, True, 900), (1.1, True, 900)}
    md = (tmp_path / "m" / "matrix.md").read_text()
    assert "| repeat1.1_think-on | 3 | 100% (3/3) | 0% (0/3) |" in md
    assert "Pass rate by language" in md and "| codec | ledger | table |" in md
    recs = report.load_records(tmp_path / "m" / "none_think-off")
    assert {r["lang"] for r in recs} == {"python"} and all(r["success"] for r in recs)


# --- proxy streaming -------------------------------------------------------------------------------

class _SlowStream:
    """An upstream that streams ``n`` content chunks ``gap`` seconds apart and records whether the
    client was still connected when it finished."""

    def __init__(self, n: int, gap: float) -> None:
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        outer = self
        self.sent, self.cut = 0, threading.Event()

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a: object) -> None:
                pass

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                try:
                    for i in range(n):
                        chunk = {"choices": [{"index": 0, "delta": {"content": f"w{i} "}, "finish_reason": None}]}
                        self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
                        self.wfile.flush()
                        outer.sent += 1
                        time.sleep(gap)
                    end = {"choices": [{"index": 0, "delta": {}, "finish_reason": "length"}]}
                    use = {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": n, "total_tokens": 7 + n}}
                    self.wfile.write(b"data: " + json.dumps(end).encode() + b"\n\ndata: " + json.dumps(use).encode()
                                     + b"\n\ndata: [DONE]\n\n")
                except OSError:
                    outer.cut.set()
                self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()


def _open_stream(url: str):
    req = urllib.request.Request(url + "/chat/completions", method="POST",
                                 data=json.dumps({"model": "m", "stream": True, "messages": []}).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=30)


def test_proxy_streams_through_while_the_model_is_still_writing():
    """A long generation must reach the harness as it is produced. Held back until it is complete,
    it outlasts the harness's idle timeout; the harness retries and the attempt never ends."""
    slow = _SlowStream(n=8, gap=0.25)
    with slow as up, LoggingProxy(up) as proxy:
        with _open_stream(proxy.url("s")) as r:
            first = r.readline()
            sent_at_first = slow.sent  # not a wall-clock bound: the suite also runs on a busy machine
            rest = r.read()
        deadline = time.time() + 10  # the proxy writes its log entry just after the last byte goes out
        while not proxy._logs.get("s") and time.time() < deadline:
            time.sleep(0.02)
        entries, state = proxy.pop("s")
    assert first.startswith(b"data:") and b"w0" in first
    assert sent_at_first < 8, "the first chunk arrived only after the upstream had finished"
    assert b"[DONE]" in rest and b'"usage"' not in rest  # usage chunk the client did not ask for
    assert entries[0]["response"]["content"] == "".join(f"w{i} " for i in range(8))
    assert entries[0]["finish_reason"] == "length" and entries[0]["usage"]["completion_tokens"] == 8
    assert state["replies"] == 1


def test_proxy_cancels_the_model_when_the_harness_hangs_up():
    slow = _SlowStream(n=200, gap=0.05)
    with slow as up, LoggingProxy(up) as proxy:
        r = _open_stream(proxy.url("c"))
        r.readline()
        r.close()
        assert slow.cut.wait(5), "upstream kept generating for a client that had gone"
        deadline = time.time() + 5
        while time.time() < deadline and not proxy._logs.get("c"):
            time.sleep(0.05)
        entries, state = proxy.pop("c")
    assert slow.sent < 200
    assert entries[0]["status"] == 499 and "response" not in entries[0]
    assert entries[0]["partial_response"]["content"].startswith("w0 ")  # what it had written is kept
    assert state["replies"] == 0
    t = from_proxy_log(entries)
    assert t.http_errors[0]["status"] == 499
    assert len(t) == 1 and t.steps[0].finish == "client_gone" and t.steps[0].content.startswith("w0 ")


@pytest.mark.parametrize("field", ["content", "reasoning_content", "tool_arguments"])
def test_a_text_loop_in_a_reply_cut_off_by_the_timeout_is_stuck(field):
    """The attempt timed out while the model was still streaming: the repetition is in the part
    that arrived, whichever field it was writing."""
    looping = "the same line of output, written again and again\n" * 400
    entry = {"t": 1.0, "path": "/v1/chat/completions", "status": 499, "request": {"messages": []},
             "raw": "client closed the connection", "partial_response": {"role": "assistant", field: looping}}
    v = judge(from_proxy_log([entry]), "timeout")
    assert v["text_loop"] and v["stuck"] and v["stuck_kind"] == "text_loop"
    entry["partial_response"] = {"role": "assistant", "content": "Working on it. " + "abcdefghij klmnop " * 3}
    v = judge(from_proxy_log([entry]), "timeout")
    assert not v["loop"] and not v["stuck"]


def test_sandbox_gives_commands_a_low_cpu_weight(tmp_path, monkeypatch):
    if not sandbox.available() or sandbox._own_cgroup("cpu") is None:
        pytest.skip("needs the sandbox and a writable cpu cgroup")
    monkeypatch.setenv("LOOPBENCH_TOOL_CPU_SHARES", "32")
    with sandbox.Sandbox(tmp_path) as box:
        out = subprocess.run(box.wrap(["cat", "/proc/self/cgroup"], tmp_path), capture_output=True, text=True).stdout
        line = next(ln for ln in out.splitlines() if "cpu" in ln.split(":")[1].split(","))
        cg = Path("/sys/fs/cgroup/cpu") / line.split(":", 2)[2].lstrip("/")
        assert cg.name.startswith("lb-") and (cg / "cpu.shares").read_text().strip() == "32"
    assert not cg.exists()
    monkeypatch.setenv("LOOPBENCH_TOOL_CPU_SHARES", "nonsense")
    assert sandbox.cpu_shares() == 16


# --- processes a model leaves behind ----------------------------------------------------------------

def test_stray_processes_of_an_attempt_are_killed(tmp_path):
    """A model can start a shell loop that never ends, in a session of its own, where killing the
    harness does not reach it. Left alone it takes a core from the model server for the rest of
    the run and every later attempt is measured on a slower machine."""
    import subprocess

    ws, other = tmp_path / "w1" / "task", tmp_path / "w2" / "task"
    ws.mkdir(parents=True)
    other.mkdir(parents=True)
    loop = "while true; do sleep 0.2; done"
    stray = subprocess.Popen(["bash", "-c", loop], cwd=ws, start_new_session=True)
    nested = subprocess.Popen(["bash", "-c", f"cd / && bash -c 'cd {ws} && {loop}'"], cwd="/", start_new_session=True)
    bystander = subprocess.Popen(["bash", "-c", loop], cwd=other, start_new_session=True)
    try:
        time.sleep(0.5)
        assert kill_strays(ws) >= 2
        assert stray.wait(5) != 0 and nested.wait(5) is not None
        assert bystander.poll() is None  # another attempt's workspace is not touched
        assert kill_strays(ws) == 0
    finally:
        for p in (stray, nested, bystander):
            p.kill()
            p.wait()


# -- sandbox ------------------------------------------------------------------------------------------
needs_sandbox = pytest.mark.skipif(not sandbox.available(), reason="needs unshare/nsenter and root")


@needs_sandbox
def test_sandbox_keeps_writes_inside_the_workspace(tmp_path):
    ws = tmp_path / "attempt" / "task"
    ws.mkdir(parents=True)
    probe = Path("/lb-sandbox-probe")
    with sandbox.Sandbox(ws, rw=[ws.parent]) as box:
        assert box.enabled
        out, rc = run_shell("echo in > ok.txt; echo up > ../side.txt; echo out > /lb-sandbox-probe; "
                            "echo t > /tmp/lb-sandbox-tmp && cat /tmp/lb-sandbox-tmp", ws, 30)
    assert "Read-only file system" in out and out.strip().endswith("t")
    assert (ws / "ok.txt").read_text() == "in\n" and (ws.parent / "side.txt").exists()
    assert not probe.exists() and not Path("/tmp/lb-sandbox-tmp").exists()


@needs_sandbox
def test_sandbox_kills_what_an_attempt_leaves_running_anywhere(tmp_path):
    ws = tmp_path / "task"
    ws.mkdir()
    with sandbox.Sandbox(ws) as box:
        run_shell("cd / && (setsid sleep 4242 >/dev/null 2>&1 &) ; sleep 0.3", ws, 30)
    time.sleep(0.3)
    assert box.strays >= 1
    assert subprocess.run(["pgrep", "-f", "sleep 4242"], capture_output=True, check=False).returncode == 1


@needs_sandbox
def test_sandbox_caps_a_fork_bomb(tmp_path):
    ws = tmp_path / "task"
    ws.mkdir()
    with sandbox.Sandbox(ws, pid_limit=40) as box:
        if not box._cgroups:
            pytest.skip("no writable pids cgroup here")
        out, _ = run_shell("for i in $(seq 200); do sleep 20 & done; wait", ws, 10)
    assert "Resource temporarily unavailable" in out or "fork" in out


def test_commands_outside_a_sandbox_are_left_alone(tmp_path):
    assert sandbox.wrap_command(["true"], tmp_path) == ["true"]


@needs_sandbox
def test_sandbox_hides_credentials_and_listed_paths(tmp_path, monkeypatch):
    ws = tmp_path / "task"
    ws.mkdir()
    private = tmp_path / "other-repo"
    private.mkdir()
    (private / "notes.txt").write_text("not for the model")
    monkeypatch.setenv("LOOPBENCH_HIDE", str(private))
    assert private in sandbox.hidden_paths()
    home_ssh = Path.home() / ".ssh"
    with sandbox.Sandbox(ws, keep=[tmp_path]):
        out, _ = run_shell(f"ls -A {private} | wc -l; ls -A {home_ssh} 2>/dev/null | wc -l", ws, 30)
    assert out.split() == ["0", "0"]
    assert (private / "notes.txt").read_text() == "not for the model"


def test_tools_do_not_inherit_secrets(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "s")
    monkeypatch.setenv("MY_API_KEY", "k")
    monkeypatch.setenv("KEYBOARD_LAYOUT", "us")
    env = shell_env()
    assert not {"GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY", "MY_API_KEY"} & set(env)
    assert env["KEYBOARD_LAYOUT"] == "us" and "PATH" in env


# --- standalone pieces: provenance, hosted APIs, the llama-server launcher -----------------------

def test_a_run_records_the_benchmark_version_and_never_the_api_key(traps, tmp_path):
    from agent_loop_bench import version

    tasks = [t for t in traps if t["id"] == "trap-pager"]
    with policies.PolicyServer(policies.make_policy("oracle", tasks)) as base_url:
        runner.run(config(base_url, tmp_path, tasks, api_key="sk-secret-value"), echo=lambda *_: None)
    text = (tmp_path / "config.json").read_text()
    meta = json.loads(text)
    assert meta["bench"]["version"] == version.__version__ and meta["bench"]["edition"] == version.edition()
    assert "commit" in meta["bench"] and "sk-secret-value" not in text


def test_the_edition_is_separate_from_the_package_version():
    """A release that leaves scores alone (0.2.0) keeps the edition the committed results use."""
    from agent_loop_bench import version

    board = json.loads((Path(__file__).resolve().parents[1] / "results" / "edition.json").read_text())
    assert version.edition() == version.EDITION == board["id"]
    assert version.provenance()["edition"] == version.EDITION
    assert tuple(int(x) for x in version.__version__.split(".")) >= (0, 2, 0)


def test_commit_can_be_given_by_the_environment(monkeypatch):
    from agent_loop_bench import version

    monkeypatch.setenv("AGENT_LOOP_BENCH_COMMIT", "cafe123")
    assert version.provenance()["commit"] == "cafe123"


def test_commit_of_a_git_install_comes_from_pip_metadata(monkeypatch):
    from agent_loop_bench import version

    class Dist:
        def read_text(self, name):
            assert name == "direct_url.json"
            return json.dumps({"url": "https://example.com/r.git", "vcs_info": {"vcs": "git", "commit_id": "beef456"}})

    monkeypatch.setattr(version.metadata, "distribution", lambda name: Dist())
    assert version._installed_commit() == "beef456"

    def missing(name):
        raise version.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(version.metadata, "distribution", missing)
    assert version._installed_commit() is None


def test_hosted_api_profiles_send_only_fields_such_apis_accept():
    from agent_loop_bench import profiles as pf

    cells = pf.build_matrix(["none", "presence=0.5"], ["default"], {"temperature": 0.2}, "openai")
    assert [c.name for c in cells] == ["none_think-default", "presence0.5_think-default"]
    assert cells[0].body == {"temperature": 0.2, "presence_penalty": 0.0, "frequency_penalty": 0.0}
    assert cells[1].body["presence_penalty"] == 0.5 and not cells[1].thinking
    for bad in ("repeat=1.1", "dry=0.8"):
        with pytest.raises(ValueError, match="not available"):
            pf.penalty_fields(bad, "openai")
    with pytest.raises(ValueError, match="thinking"):
        pf.build_matrix(["none"], ["maybe"])


def test_api_key_comes_from_the_flag_then_the_environment(monkeypatch):
    import argparse

    monkeypatch.delenv("ALB_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "from-openai")
    assert cli._api_key(argparse.Namespace(api_key=None)) == "from-openai"
    monkeypatch.setenv("ALB_API_KEY", "from-alb")
    assert cli._api_key(argparse.Namespace(api_key=None)) == "from-alb"
    assert cli._api_key(argparse.Namespace(api_key="flag")) == "flag"


def test_llama_server_command_and_lookup(tmp_path, monkeypatch):
    from agent_loop_bench import serve

    fake = tmp_path / "build" / "bin" / "llama-server"
    fake.parent.mkdir(parents=True)
    fake.write_text("")
    monkeypatch.delenv("LLAMA_SERVER", raising=False)
    monkeypatch.setenv("LLAMA_CPP_DIR", str(tmp_path))
    cmd = serve.command("m.gguf", 8123, context_window=1000, parallel=4, ngl=0)
    assert cmd[0] == str(fake) and cmd[cmd.index("-c") + 1] == "4000" and cmd[cmd.index("-np") + 1] == "4"
    assert cmd[cmd.index("--repeat-penalty") + 1] == "1.0" and "--jinja" in cmd
    monkeypatch.setenv("LLAMA_SERVER", "/opt/custom/llama-server")
    assert serve.server_binary() == "/opt/custom/llama-server"
    monkeypatch.delenv("LLAMA_SERVER")
    monkeypatch.delenv("LLAMA_CPP_DIR")
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(FileNotFoundError, match="--base-url"):
        serve.server_binary()
