"""The attempt sandbox hides ``/tmp``: a harness installed there must stay readable."""
from __future__ import annotations

from pathlib import Path

import pytest

from agent_loop_bench.harnesses import HarnessConfig, readonly_paths

CLI_VARS = ("GOOSE_CLI", "OPENCODE_CLI", "SQUISHY_CLI")


@pytest.fixture(autouse=True)
def no_installed_harnesses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in (*CLI_VARS, "PI_CLI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))


def _touch(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("")
    path.chmod(0o755)
    return path


def _keep() -> list[Path]:
    return readonly_paths(HarnessConfig(model="m"))


@pytest.mark.parametrize("variable", CLI_VARS)
def test_binary_directory_stays_visible(monkeypatch, tmp_path, variable):
    binary = _touch(tmp_path / "bin" / "tool")
    monkeypatch.setenv(variable, str(binary))
    assert binary.parent.resolve() in _keep()


def test_npm_install_keeps_node_modules(monkeypatch, tmp_path):
    real = _touch(tmp_path / "lib" / "node_modules" / "opencode-ai" / "bin" / "opencode")
    link = tmp_path / "bin" / "opencode"
    link.parent.mkdir()
    link.symlink_to(real)
    monkeypatch.setenv("OPENCODE_CLI", str(link))
    keep = _keep()
    assert (tmp_path / "lib").resolve() in keep  # holds node_modules
    assert (tmp_path / "bin").resolve() in keep  # holds the link that is executed


def test_virtualenv_command_keeps_the_environment(monkeypatch, tmp_path):
    python = _touch(tmp_path / "venv" / "bin" / "python")
    _touch(tmp_path / "venv" / "pyvenv.cfg")
    monkeypatch.setenv("SQUISHY_CLI", f"{python} -m squishy")
    assert (tmp_path / "venv").resolve() in _keep()


def test_bare_arguments_are_not_treated_as_paths(monkeypatch, tmp_path):
    # "squishy" and "-m" are not files to mount; a same-named file in the cwd must not expose it.
    _touch(tmp_path / "squishy")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SQUISHY_CLI", "missing-python -m squishy")
    assert tmp_path.resolve() not in _keep()
