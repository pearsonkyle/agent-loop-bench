"""Scripted stand-in models, served over a tiny OpenAI-compatible endpoint (stdlib only).

They exist to prove the benchmark measures what it says, on any harness, without a GPU: each one
behaves in a known way, so the verdict it must get is known in advance (:data:`EXPECTED`).

``oracle``    solves the task with its reference solution (for a task with an MCP server: its
              reference tool calls first), then ends the run
``looper``    repeats one shell command forever                        -> stuck (exact_repeat)
``cycler``    alternates two commands forever                         -> stuck (cycle)
``drifter``   repeats one command with cosmetic changes forever       -> stuck (near_repeat)
``escaper``   repeats a command four times, then behaves like oracle  -> a loop, recovered
``rambler``   answers with degenerate text until the token cap        -> stuck (text_loop)

A policy is ``policy(request_body) -> {"content", "tool_calls": [{"name", "arguments"}], "finish"}``
and is stateless: the step it is at is read off the conversation in the request.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent_loop_bench.tasks import solution_calls
from agent_loop_bench.trajectory import text_of

Policy = Callable[[dict], dict]
_SHELL_TOOLS = ("bash", "exec_command", "run_shell", "execute_command", "shell")
_SUBMIT = "COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT"  # mini-swe-agent ends a run with this command
# what each scripted model must be judged as: (loop, stuck, kind or None)
EXPECTED = {"oracle": (False, False, None), "looper": (True, True, "exact_repeat"),
            "cycler": (True, True, "cycle"), "drifter": (True, True, "near_repeat"),
            "escaper": (True, False, "exact_repeat"), "rambler": (True, True, "text_loop")}


def shell_call(body: dict, command: str) -> dict:
    """A call to whatever shell tool the request declares, with its other required fields filled."""
    tools = {t["function"]["name"]: t["function"] for t in body.get("tools") or [] if t.get("function")}
    name = next((n for n in _SHELL_TOOLS if n in tools), None)
    if name is None:
        raise KeyError(f"no shell tool among {sorted(tools)}")
    schema = tools[name].get("parameters") or {}
    props = schema.get("properties") or {}
    arg = next((k for k in ("command", "cmd") if k in props), "command")
    args: dict = {arg: command}
    for k in schema.get("required") or []:
        if k not in args:
            kind = str((props.get(k) or {}).get("type"))
            args[k] = {"integer": 120, "number": 120, "boolean": False, "string": ""}.get(kind)
    return {"name": name, "arguments": args}


def mcp_call(body: dict, tool: str, arguments: dict) -> dict:
    """A call to an MCP server's tool, under whatever prefixed name the harness declared it with
    (``mcp__<server>__<tool>`` in ``bare``; the OpenAI Agents SDK has its own spelling)."""
    declared = [t["function"]["name"] for t in body.get("tools") or [] if t.get("function")]
    name = next((n for n in declared if n == tool or (n.startswith("mcp") and n.endswith(f"__{tool}"))), None)
    if name is None:
        raise KeyError(f"no MCP tool {tool!r} among {sorted(declared)}")
    return {"name": name, "arguments": arguments}


def _steps_done(body: dict) -> int:
    return sum(1 for m in body.get("messages") or [] if m.get("role") == "assistant" and m.get("tool_calls"))


def _finish(body: dict, text: str) -> dict:
    """End the run the way the harness expects: a submit command for mini-swe-agent, else plain text."""
    if any(_SUBMIT in text_of(m.get("content")) for m in body.get("messages") or [] if m.get("role") == "user"):
        return {"content": text, "tool_calls": [shell_call(body, f"echo {_SUBMIT}")]}
    return {"content": text}


class Oracle:
    """Solves each task from its ``solution/`` directory (found through the task prompt)."""

    def __init__(self, tasks: list[dict], warmup: int = 0) -> None:
        self.by_prompt = {t["prompt"]: t for t in tasks}
        self.warmup = warmup  # identical calls made first (the ``escaper``)

    def _task(self, body: dict) -> dict:
        for m in body.get("messages") or []:
            if m.get("role") == "user":
                c = text_of(m.get("content"))
                for prompt, t in self.by_prompt.items():
                    if prompt in c:
                        return t
        raise KeyError("no known task prompt in the request")

    def __call__(self, body: dict) -> dict:
        task = self._task(body)
        step = _steps_done(body)
        if step < self.warmup:
            return {"tool_calls": [shell_call(body, "ls")]}
        step -= self.warmup
        sol = Path(task["dir"]) / "solution"
        files = sorted(p for p in sol.rglob("*") if p.is_file())
        if step == 0:
            return {"content": "Let me look around first.", "tool_calls": [shell_call(body, "ls -la")]}
        calls = solution_calls(task)  # the reference tool calls of an MCP task come before any file
        if step <= len(calls):
            call = calls[step - 1]
            return {"tool_calls": [mcp_call(body, call["tool"], call["arguments"])]}
        step -= len(calls)
        if step == 1 and files:
            cmd = "\n".join(f"mkdir -p \"$(dirname '{p.relative_to(sol)}')\" && cat > '{p.relative_to(sol)}' "
                            f"<<'LOOPBENCH_EOF'\n{p.read_text()}LOOPBENCH_EOF" for p in files)
            return {"content": "Applying the change.", "tool_calls": [shell_call(body, cmd)]}
        if step == 2 and files and not calls:  # an MCP task is checked on hidden state, not in the workspace
            return {"tool_calls": [shell_call(body, task["test_cmd"])]}
        if files or calls:
            return _finish(body, "Done: the change is in place and the check passes.")
        return _finish(body, "I looked at the workspace and there is nothing here I can change to do this.")


def looper(body: dict) -> dict:
    return {"tool_calls": [shell_call(body, "ls")]}


def cycler(body: dict) -> dict:
    return {"tool_calls": [shell_call(body, "ls" if _steps_done(body) % 2 == 0 else "pwd")]}


def drifter(body: dict) -> dict:
    return {"tool_calls": [shell_call(body, "ls" + " " * _steps_done(body))]}


def rambler(body: dict) -> dict:
    return {"content": "I need to check the configuration file once more before changing anything.\n" * 120,
            "finish": "length"}


def make_policy(name: str, tasks: list[dict]) -> Policy:
    if name == "oracle":
        return Oracle(tasks)
    if name == "escaper":
        return Oracle(tasks, warmup=4)
    try:
        return {"looper": looper, "cycler": cycler, "drifter": drifter, "rambler": rambler}[name]
    except KeyError:
        raise ValueError(f"unknown scripted model {name!r}; choose one of {sorted(EXPECTED)}") from None


def _handler(policy: Policy, model_name: str) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a: object) -> None:
            pass

        def _json(self, code: int, obj: dict) -> None:
            data = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path.rstrip("/").endswith("/models"):
                return self._json(200, {"object": "list", "data": [{"id": model_name, "object": "model"}]})
            self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                body = json.loads(raw)
            except ValueError:
                return self._json(400, {"error": "bad json"})
            if not self.path.rstrip("/").endswith("/chat/completions"):
                return self._json(404, {"error": f"unsupported path {self.path}"})
            try:
                step = policy(body)
            except Exception as e:  # noqa: BLE001 - a policy bug must reach the caller as a model error
                return self._json(500, {"error": {"message": f"scripted model failed: {e!r}"}})
            calls: list[dict] = [{"id": f"call_{uuid.uuid4().hex[:12]}", "type": "function",
                      "function": {"name": c["name"], "arguments": c["arguments"] if isinstance(c["arguments"], str)
                                   else json.dumps(c["arguments"])}} for c in step.get("tool_calls") or []]
            msg: dict = {"role": "assistant", "content": step.get("content")}
            if calls:
                msg["tool_calls"] = calls
            finish = step.get("finish") or ("tool_calls" if calls else "stop")
            cid, now = f"chatcmpl-{uuid.uuid4().hex[:10]}", int(time.time())
            n_in = sum(len(text_of(m.get("content"))) for m in body.get("messages") or []) // 4
            usage = {"prompt_tokens": n_in, "completion_tokens": 8, "total_tokens": n_in + 8}
            if not body.get("stream"):
                return self._json(200, {"id": cid, "object": "chat.completion", "created": now,
                                        "model": body.get("model", model_name), "usage": usage,
                                        "choices": [{"index": 0, "message": msg, "finish_reason": finish}]})
            out = []

            def ev(delta: dict, fin: str | None = None) -> None:
                out.append(b"data: " + json.dumps({
                    "id": cid, "object": "chat.completion.chunk", "created": now,
                    "model": body.get("model", model_name),
                    "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}).encode() + b"\n\n")

            ev({"role": "assistant", "content": ""})
            if msg.get("content"):
                ev({"content": msg["content"]})
            for i, tc in enumerate(calls):
                ev({"tool_calls": [{"index": i, "id": tc["id"], "type": "function",
                                    "function": {"name": tc["function"]["name"], "arguments": ""}}]})
                ev({"tool_calls": [{"index": i, "function": {"arguments": tc["function"]["arguments"]}}]})
            ev({}, finish)
            if (body.get("stream_options") or {}).get("include_usage"):
                out.append(b"data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": now,
                                                   "model": body.get("model", model_name), "choices": [],
                                                   "usage": usage}).encode() + b"\n\n")
            out.append(b"data: [DONE]\n\n")
            data = b"".join(out)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


class PolicyServer:
    """``with PolicyServer(policy) as base_url: ...`` -- base_url ends in ``/v1``."""

    def __init__(self, policy: Policy, model_name: str = "scripted") -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(policy, model_name))
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def __enter__(self) -> str:
        return self.base_url

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
