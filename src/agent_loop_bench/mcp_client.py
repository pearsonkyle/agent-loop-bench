"""A minimal MCP stdio client (stdlib only): start a server, list its tools, call them.

It is what the ``bare`` harness and the suite self-check use to talk to
:mod:`agent_loop_bench.mcp_server`::

    with McpClient(launch) as client:
        tools = client.list_tools()
        text, is_error = client.call_tool("get_issue", {"id": "ISS-3"})

:class:`McpLaunch` says how to start the server of one attempt; harnesses with MCP support of
their own (the OpenAI Agents SDK) take the command line from it instead of using this client.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import select
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

PROTOCOL_VERSION = "2025-06-18"
SERVER_NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
STATE_FILE = ".mcp/state.json"  # inside the workspace, where the task's hidden check reads it


class McpError(RuntimeError):
    """The server could not be started, stopped answering, or answered with a protocol error."""


@dataclass(frozen=True)
class McpLaunch:
    """How to start the MCP server of one attempt: its name, the task's spec and the state file."""
    server: str
    spec: Path
    state: Path

    def __post_init__(self) -> None:
        if not SERVER_NAME.fullmatch(self.server):
            raise ValueError(f"MCP server name {self.server!r} must match {SERVER_NAME.pattern}")

    def argv(self) -> list[str]:
        return [sys.executable, "-m", "agent_loop_bench.mcp_server", "--spec", str(self.spec), "--state", str(self.state)]

    def env(self) -> dict[str, str]:
        """The caller's environment with this package importable, however it was put on the path."""
        env = dict(os.environ)
        root = str(Path(__file__).resolve().parents[1])
        env["PYTHONPATH"] = os.pathsep.join(p for p in (root, env.get("PYTHONPATH", "")) if p)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return env

    def tool_name(self, tool: str) -> str:
        """The name a model sees for one of this server's tools."""
        return f"mcp__{self.server}__{tool}"


class McpClient:
    """One session with a stdio MCP server. Use as a context manager; it is not thread-safe."""

    def __init__(self, launch: McpLaunch, timeout: float = 30.0) -> None:
        self.launch, self.timeout = launch, timeout
        self._proc: subprocess.Popen | None = None
        self._buf = b""
        self._next_id = 0
        self.server_info: dict = {}

    def __enter__(self) -> McpClient:
        try:
            self._proc = subprocess.Popen(self.launch.argv(), env=self.launch.env(), stdin=subprocess.PIPE,
                                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except OSError as e:
            raise McpError(f"cannot start the MCP server: {e}") from None
        try:
            init = self.request("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                               "clientInfo": {"name": "agent-loop-bench", "version": "1"}})
            self.server_info = init.get("serverInfo") or {}
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *exc: object) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        with contextlib.suppress(OSError):
            if proc.stdin:
                proc.stdin.close()  # end of input is how a stdio server is told to stop
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        for pipe in (proc.stdout, proc.stderr):
            if pipe:
                pipe.close()

    def _send(self, msg: dict) -> None:
        if self._proc is None or self._proc.stdin is None:
            raise McpError("the MCP server is not running")
        try:
            self._proc.stdin.write(json.dumps(msg).encode() + b"\n")
            self._proc.stdin.flush()
        except OSError:
            raise self._gone() from None

    def _gone(self) -> McpError:
        """The error for a server whose pipes closed: its exit code and what it wrote on stderr."""
        proc = self._proc
        assert proc is not None
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        text = ""
        if proc.returncode is not None and proc.stderr is not None:  # only read once it has exited: cannot block
            with contextlib.suppress(OSError, ValueError):
                text = proc.stderr.read().decode("utf-8", "replace").strip()
        return McpError(f"the MCP server exited with code {proc.returncode}" + (f": {text[-800:]}" if text else ""))

    def _read_message(self, deadline: float) -> dict:
        assert self._proc is not None and self._proc.stdout is not None
        fd = self._proc.stdout.fileno()
        while b"\n" not in self._buf:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([fd], [], [], left)[0]:
                raise McpError(f"the MCP server did not answer within {self.timeout:g}s")
            chunk = os.read(fd, 65536)
            if not chunk:
                raise self._gone()
            self._buf += chunk
        line, _, self._buf = self._buf.partition(b"\n")
        try:
            msg = json.loads(line)
        except ValueError:
            raise McpError(f"the MCP server sent something that is not JSON: {line[:200]!r}") from None
        if not isinstance(msg, dict):
            raise McpError("the MCP server sent a message that is not an object")
        return msg

    def request(self, method: str, params: dict | None = None) -> dict:
        """Send one request and return its ``result``; raises :class:`McpError` on a protocol error."""
        self._next_id += 1
        mid = self._next_id
        self._send({"jsonrpc": "2.0", "id": mid, "method": method, **({"params": params} if params is not None else {})})
        deadline = time.monotonic() + self.timeout
        while True:
            msg = self._read_message(deadline)
            if msg.get("id") != mid:
                continue  # a notification, or a reply to something we no longer wait for
            if "error" in msg:
                err = msg["error"] if isinstance(msg["error"], dict) else {}
                raise McpError(f"{method} failed: {err.get('message', msg['error'])} (code {err.get('code')})")
            result = msg.get("result")
            return result if isinstance(result, dict) else {}

    def list_tools(self) -> list[dict]:
        tools = self.request("tools/list").get("tools")
        return [t for t in tools if isinstance(t, dict) and isinstance(t.get("name"), str)] if isinstance(tools, list) else []

    def call_tool(self, name: str, arguments: dict) -> tuple[str, bool]:
        """Call a tool; returns (the text of its result, whether the tool reported an error)."""
        result = self.request("tools/call", {"name": name, "arguments": arguments})
        content = result.get("content")
        text = "\n".join(str(c.get("text", "")) for c in content if isinstance(c, dict) and c.get("type") == "text") \
            if isinstance(content, list) else ""
        return text, bool(result.get("isError"))
