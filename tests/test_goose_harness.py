"""The goose adapter: environment it runs in, and how it reads the ending."""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

from agent_loop_bench.harnesses import HARNESSES, HarnessConfig, run_goose


def _fake_cli(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_goose.py"
    script.write_text("import json, os, sys\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return f"{sys.executable} {script}"


def _text(message_id: str, text: str, role: str = "assistant") -> str:
    return json.dumps({"type": "message", "message": {
        "id": message_id, "role": role, "content": [{"type": "text", "text": text}]}})


def test_registered():
    assert "goose" in HARNESSES
    assert HARNESSES["goose"].mcp is False


def test_points_goose_at_the_local_endpoint_and_nothing_else(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, (
        "json.dump({'argv': sys.argv[1:], 'home': os.environ['HOME'],"
        " 'env': {k: v for k, v in os.environ.items() if k.startswith(('GOOSE_', 'OPENAI_'))},"
        " 'proxies': [k for k in os.environ if 'PROXY' in k.upper()]}, open('seen.json', 'w'))\n"
    )))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")
    cfg = HarnessConfig(model="m.gguf", context_window=8192, max_tokens=512)
    res = run_goose("do it", ws, "http://127.0.0.1:9/v1", cfg)
    assert res.exit == "finished"
    seen = json.loads((ws / "seen.json").read_text())
    env = seen["env"]
    assert env["OPENAI_HOST"] == "http://127.0.0.1:9"
    assert env["OPENAI_BASE_PATH"] == "v1/chat/completions"
    assert env["GOOSE_PROVIDER"] == "openai" and env["GOOSE_MODEL"] == "m.gguf"
    assert env["GOOSE_MODE"] == "auto"  # unattended: nothing may stop to ask
    assert env["GOOSE_CONTEXT_LIMIT"] == "8192" and env["GOOSE_MAX_TOKENS"] == "512"
    # the naming request would be counted as a turn
    assert env["GOOSE_DISABLE_SESSION_NAMING"] == "true"
    assert env["GOOSE_TELEMETRY_ENABLED"] == "false" and env["GOOSE_DISABLE_KEYRING"] == "1"
    argv = seen["argv"]
    assert argv[0] == "run" and "--no-session" in argv
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert argv[-2:] == ["-t", "do it"]
    assert seen["proxies"] == []
    assert not Path(seen["home"]).exists()


def test_final_text_joins_the_chunks_of_the_last_assistant_message(tmp_path, monkeypatch):
    lines = ["goose is ready", _text("a", "thinking"), _text("b", "Fixed "), _text("b", "calc.py."),
             _text("c", "tool output", role="user")]
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, f"print({chr(10).join(lines)!r})\n"))
    res = run_goose("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "finished"
    assert res.final == "Fixed calc.py."


def test_an_error_event_is_an_error(tmp_path, monkeypatch):
    line = json.dumps({"type": "error", "error": "provider boom"})
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, f"print({line!r})\n"))
    res = run_goose("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "error"
    assert "boom" in res.detail


def test_crash_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("GOOSE_CLI", _fake_cli(tmp_path, "sys.exit(3)\n"))
    res = run_goose("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "error"
