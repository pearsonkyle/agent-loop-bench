"""Serve a GGUF with llama.cpp's ``llama-server`` for the length of a run.

Only a convenience for local files: every command also takes ``--base-url`` for a server that is
already running (llama-server, vLLM, Ollama, LM Studio, or a hosted OpenAI-compatible API).

The binary is ``$LLAMA_SERVER``, else ``$LLAMA_CPP_DIR/build/bin/llama-server``, else
``llama-server`` on ``PATH``. The server starts with every repetition penalty neutral, so a
penalty never hides the loops being counted; profiles add penalties per request.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def server_binary() -> str:
    explicit = os.environ.get("LLAMA_SERVER")
    if explicit:
        return explicit
    root = os.environ.get("LLAMA_CPP_DIR")
    if root and (Path(root) / "build" / "bin" / "llama-server").is_file():
        return str(Path(root) / "build" / "bin" / "llama-server")
    found = shutil.which("llama-server")
    if not found:
        raise FileNotFoundError("llama-server not found: set LLAMA_SERVER or LLAMA_CPP_DIR, put it on PATH, "
                                "or pass --base-url for a server that is already running")
    return found


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def command(gguf: Path | str, port: int, *, context_window: int, parallel: int = 1, ngl: int = 99,
            repeat_penalty: float = 1.0) -> list[str]:
    """The llama-server command line. ``-c`` is split across slots, so it is window x parallel."""
    return [server_binary(), "-m", str(gguf), "--jinja", "--host", "127.0.0.1", "--port", str(port),
            "-c", str(context_window * max(1, parallel)), "-np", str(max(1, parallel)), "-ngl", str(ngl),
            "--repeat-penalty", str(repeat_penalty)]


def wait_healthy(base_url: str, proc: subprocess.Popen, timeout: float) -> None:
    url = base_url.removesuffix("/v1") + "/health"
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"llama-server exited with code {proc.returncode} before it was ready")
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)
    raise TimeoutError(f"llama-server at {url} was not ready after {timeout:.0f}s")


@contextmanager
def running_server(gguf: Path | str, *, context_window: int, parallel: int = 1, ngl: int = 99,
                   repeat_penalty: float = 1.0, log_path: Path | None = None,
                   startup_timeout: float = 600.0) -> Iterator[str]:
    """Start llama-server, wait until it answers, yield its ``/v1`` base URL, stop it afterwards."""
    port = free_port()
    cmd = command(gguf, port, context_window=context_window, parallel=parallel, ngl=ngl,
                  repeat_penalty=repeat_penalty)
    with (log_path.open("w") if log_path else open(os.devnull, "w")) as log:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        try:
            base_url = f"http://127.0.0.1:{port}/v1"
            wait_healthy(base_url, proc, startup_timeout)
            yield base_url
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
