"""The squishy adapter: how it starts the CLI and how it reads the ending."""
from __future__ import annotations

import stat
import sys
from pathlib import Path

from agent_loop_bench.harnesses import HARNESSES, HarnessConfig, run_squishy


def _fake_cli(tmp_path: Path, body: str) -> str:
    script = tmp_path / "fake_squishy.py"
    script.write_text("import json, os, sys\n" + body)
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return f"{sys.executable} {script}"


def test_registered_without_mcp():
    assert "squishy" in HARNESSES
    assert HARNESSES["squishy"].mcp is False


def test_passes_endpoint_budget_and_prompt(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("SQUISHY_CLI", _fake_cli(tmp_path, (
        "json.dump({'argv': sys.argv[1:], 'home': os.environ['HOME'],"
        " 'proxies': [k for k in os.environ if 'PROXY' in k.upper()]}, open('seen.json', 'w'))\n"
    )))
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:1")
    cfg = HarnessConfig(model="m", max_turns=7, context_window=8192, max_tokens=512)
    res = run_squishy("do it", ws, "http://127.0.0.1:9/v1", cfg)
    assert res.exit == "finished"
    import json
    seen = json.loads((ws / "seen.json").read_text())
    argv = seen["argv"]
    assert argv[argv.index("--base-url") + 1] == "http://127.0.0.1:9/v1"
    assert argv[argv.index("--max-turns") + 1] == "9"  # the proxy's cap ends the run first
    assert argv[argv.index("--context-window") + 1] == "8192"
    assert argv[argv.index("--max-tokens") + 1] == "512"
    assert argv[-2:] == ["-m", "do it"]
    assert "--no-sessions" in argv and "--yolo" in argv
    assert seen["proxies"] == []  # the endpoint is local; the sandbox may hide the CA bundle
    assert not Path(seen["home"]).exists()  # per-attempt HOME, removed afterwards


def test_turn_cap_is_reported_as_such(tmp_path, monkeypatch):
    monkeypatch.setenv("SQUISHY_CLI", _fake_cli(tmp_path, "print('! max turns (9) reached')\n"))
    res = run_squishy("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "turn_cap"


def test_crash_is_an_error(tmp_path, monkeypatch):
    monkeypatch.setenv("SQUISHY_CLI", _fake_cli(tmp_path, "sys.exit(3)\n"))
    res = run_squishy("x", tmp_path, "http://127.0.0.1:9/v1", HarnessConfig(model="m"))
    assert res.exit == "error"
