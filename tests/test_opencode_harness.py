"""The OpenCode adapter: config it writes, environment it runs in, and how it reads the ending."""
from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

from agent_loop_bench.harnesses import HARNESSES, HarnessConfig, run_opencode


def _fake_cli(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_opencode.py"
    script.write_text("import json, os, sys\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return f"{sys.executable} {script}"


def _event(kind: str, **part) -> str:
    return json.dumps({"type": kind, "part": part})


def test_registered():
    assert "opencode" in HARNESSES
    assert HARNESSES["opencode"].mcp is False


def test_writes_a_local_provider_and_disables_network_side_trips(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("OPENCODE_CLI", _fake_cli(tmp_path, (
        "cfg = json.load(open(os.environ['OPENCODE_CONFIG']))\n"
        "json.dump({'argv': sys.argv[1:], 'cfg': cfg, 'home': os.environ['HOME'],"
        " 'env': {k: v for k, v in os.environ.items() if k.startswith('OPENCODE_DISABLE')},"
        " 'proxies': [k for k in os.environ if 'PROXY' in k.upper()]}, open('seen.json', 'w'))\n"
    )))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")
    cfg = HarnessConfig(model="m.gguf", context_window=8192, max_tokens=512)
    res = run_opencode("do it", ws, "http://127.0.0.1:9/v1", cfg)
    assert res.exit == "finished"
    seen = json.loads((ws / "seen.json").read_text())
    provider = seen["cfg"]["provider"]["loopbench"]
    assert provider["options"]["baseURL"] == "http://127.0.0.1:9/v1"
    model = provider["models"]["model"]
    assert model["id"] == "m.gguf"
    assert model["limit"] == {"context": 8192, "output": 512}
    assert seen["cfg"]["permission"]["bash"] == "allow"
    assert seen["cfg"]["agent"]["title"]["disable"] is True
    argv = seen["argv"]
    assert argv[argv.index("-m") + 1] == "loopbench/model"
    assert "--auto" in argv and argv[argv.index("--format") + 1] == "json"
    assert argv[-1] == "do it"
    # models.opencode.ai is fetched at startup unless disabled; offline it hangs the run.
    assert seen["env"]["OPENCODE_DISABLE_MODELS_FETCH"] == "1"
    assert seen["env"]["OPENCODE_DISABLE_AUTOUPDATE"] == "1"
    assert seen["proxies"] == []
    assert not Path(seen["home"]).exists()


def test_final_text_is_the_last_text_part(tmp_path, monkeypatch):
    lines = [_event("text", text="thinking aloud"), _event("step_finish", reason="tool-calls"),
             _event("text", text="Fixed calc.py."), _event("step_finish", reason="stop")]
    monkeypatch.setenv("OPENCODE_CLI", _fake_cli(tmp_path, f"print({chr(10).join(lines)!r})\n"))
    res = run_opencode("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "finished"
    assert res.final == "Fixed calc.py."


def test_a_session_error_is_an_error(tmp_path, monkeypatch):
    line = json.dumps({"type": "error", "error": {"name": "APIError", "data": {"message": "boom"}}})
    monkeypatch.setenv("OPENCODE_CLI", _fake_cli(tmp_path, f"print({line!r})\n"))
    res = run_opencode("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "error"
    assert "boom" in res.detail


def test_crash_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENCODE_CLI", _fake_cli(tmp_path, "sys.exit(3)\n"))
    res = run_opencode("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "error"
