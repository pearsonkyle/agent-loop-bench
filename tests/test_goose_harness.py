"""The goose adapter: environment it runs in, the command line, and how it reads the ending."""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

from agent_loop_bench.harnesses import HARNESSES, HarnessConfig, run_goose

URL = "http://127.0.0.1:9/v1"


def _fake_cli(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_goose.py"
    script.write_text("import json, os, sys\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return f"{sys.executable} {script}"


def _msg(role: str, *content: dict) -> str:
    return json.dumps({"type": "message", "message": {"id": "x", "role": role, "content": list(content)}})


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


TOOL_REQUEST = {"type": "toolRequest", "id": "c1", "toolCall": {"status": "success",
                                                                "value": {"name": "shell", "arguments": {}}}}
TOOL_RESPONSE = {"type": "toolResponse", "id": "c1", "toolResult": {"status": "success"}}
COMPLETE = json.dumps({"type": "complete", "total_tokens": 30})


def _printing(tmp_path: Path, monkeypatch, *lines: str, code: int = 0) -> None:
    body = "".join(f"print({line!r})\n" for line in lines) + f"sys.exit({code})\n"
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, body))


def test_registered_without_mcp():
    assert "goose" in HARNESSES
    assert HARNESSES["goose"].mcp is False


def test_points_goose_at_the_local_endpoint_and_runs_unattended(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, (
        "json.dump({'argv': sys.argv[1:], 'home': os.environ['HOME'],"
        " 'env': {k: v for k, v in os.environ.items() if k.startswith(('GOOSE_', 'OPENAI_'))},"
        " 'proxies': [k for k in os.environ if 'PROXY' in k.upper()]}, open('seen.json', 'w'))\n"
    )))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")
    cfg = HarnessConfig(model="m.gguf", api_key="k", max_turns=7, context_window=8192, max_tokens=512)
    res = run_goose("do it", ws, URL, cfg)
    assert res.exit == "finished"
    seen = json.loads((ws / "seen.json").read_text())
    env = seen["env"]
    assert env["GOOSE_PROVIDER"] == "openai" and env["GOOSE_MODEL"] == "m.gguf"
    # goose appends v1/chat/completions to OPENAI_HOST itself
    assert env["OPENAI_HOST"] == "http://127.0.0.1:9" and env["OPENAI_BASE_PATH"] == "v1/chat/completions"
    assert env["OPENAI_API_KEY"] == "k"
    assert env["GOOSE_MODE"] == "auto"  # nothing may stop to ask
    assert env["GOOSE_CONTEXT_LIMIT"] == "8192" and env["GOOSE_MAX_TOKENS"] == "512"
    # The session-naming request is tool-less and would count as a turn (as opencode's title agent would).
    assert env["GOOSE_DISABLE_SESSION_NAMING"] == "true"
    assert env["GOOSE_DISABLE_KEYRING"] == "true" and env["GOOSE_TELEMETRY_ENABLED"] == "false"
    argv = seen["argv"]
    assert argv[0] == "run"
    assert "--no-session" in argv and "--no-profile" in argv
    assert argv[argv.index("--with-builtin") + 1] == "developer"
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert argv[argv.index("--max-turns") + 1] == "9"  # the proxy's cap ends the run first
    assert "--max-tool-repetitions" not in argv  # goose's loop guard stays off: loops are what we measure
    assert argv[argv.index("-t") + 1] == "do it"
    assert seen["proxies"] == []  # the endpoint is local; the sandbox may hide the CA bundle
    assert not Path(seen["home"]).exists()  # per-attempt HOME, removed afterwards


def test_final_text_is_the_last_assistant_text(tmp_path, monkeypatch):
    _printing(tmp_path, monkeypatch, "goose is ready",
              _msg("assistant", _text("Let me look."), TOOL_REQUEST), _msg("user", TOOL_RESPONSE),
              _msg("assistant", _text("Fixed calc.py.")), COMPLETE)
    res = run_goose("x", tmp_path, URL, HarnessConfig(model="m"))
    assert res.exit == "finished"
    assert res.final == "Fixed calc.py."


def test_ending_on_an_unanswered_tool_call_is_the_turn_cap(tmp_path, monkeypatch):
    # goose exits 0 at --max-turns, right after the request it no longer runs
    _printing(tmp_path, monkeypatch, _msg("assistant", TOOL_REQUEST), _msg("user", TOOL_RESPONSE),
              _msg("assistant", TOOL_REQUEST), COMPLETE)
    res = run_goose("x", tmp_path, URL, HarnessConfig(model="m"))
    assert res.exit == "turn_cap"


def test_an_error_event_is_an_error(tmp_path, monkeypatch):
    _printing(tmp_path, monkeypatch, json.dumps({"type": "error", "error": "provider said no"}), code=1)
    res = run_goose("x", tmp_path, URL, HarnessConfig(model="m"))
    assert res.exit == "error"
    assert "provider said no" in res.detail


def test_crash_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, "sys.stderr.write('boom'); sys.exit(3)\n"))
    res = run_goose("x", tmp_path, URL, HarnessConfig(model="m"))
    assert res.exit == "error"
    assert "boom" in res.detail


def test_missing_cli_is_reported(monkeypatch, tmp_path):
    monkeypatch.delenv("GOOSE_CLI", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert HARNESSES["goose"].available(HarnessConfig(model="m")) is not None


def test_streamed_chunks_of_one_message_are_joined(tmp_path, monkeypatch):
    _printing(tmp_path, monkeypatch, _msg("assistant", _text("Fixed ")), _msg("assistant", _text("calc.py.")), COMPLETE)
    res = run_goose("x", tmp_path, URL, HarnessConfig(model="m"))
    assert res.final == "Fixed calc.py."


def test_goose_install_stays_visible_in_sandbox(tmp_path, monkeypatch):
    # The attempt sandbox hides /tmp; a goose binary installed there must stay readable.
    binary = tmp_path / "bin" / "goose"
    binary.parent.mkdir()
    binary.write_text("")
    monkeypatch.setenv("GOOSE_CLI", str(binary))
    from agent_loop_bench.harnesses import readonly_paths
    assert binary.parent.resolve() in readonly_paths(HarnessConfig(model="m"))
