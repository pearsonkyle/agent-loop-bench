"""Logging proxy between an agent harness and the model server.

Each attempt gets its own base URL (``/a/<attempt>/v1``), so the log of an attempt is exactly what
the harness sent and what the model answered, whatever the harness is. On top of logging the proxy
gives every harness the same rules, which is what makes their numbers comparable:

* **turn cap** -- after ``max_turns`` model replies the proxy answers with a plain closing message
  instead of asking the model (pi has no turn limit of its own; the SDKs count turns differently);
* **loop breaker** (optional) -- after ``abort_streak`` identical replies in a row it does the same,
  so a model that is plainly stuck does not burn the rest of its turns;
* **sampling** -- ``inject`` fills request fields the harness left unset, ``force`` overrides them,
  and an attempt's ``seed`` gives each of its requests a reproducible seed;
* **token usage** -- asked for on streamed requests too, and recorded per reply.

Streamed replies are passed on event by event while they are logged. A reply held back until the
model had finished would outlast the harness's idle timeout on a long generation (16k tokens take
half an hour on a CPU): the harness hangs up and retries, and the attempt never ends. When the
harness does hang up, the upstream request is closed so the server stops generating for nobody.

The log entry format is documented in :mod:`agent_loop_bench.trajectory`.
"""
from __future__ import annotations

import collections
import contextlib
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from agent_loop_bench.trajectory import canonical_args

_ROUTE = re.compile(r"^/a/([\w.-]+)/v1(/.*)$")
TURN_CAP_TEXT = "[loopbench] Turn limit reached. Stopping here."
CLIENT_GONE = 499  # the harness closed the connection before the reply was complete
PARTIAL_KEEP = 200_000  # characters of a cut-off reply kept per field
ABORT_TEXT = "[loopbench] The same action was repeated without progress. Stopping here."


def assemble_sse(raw: bytes) -> tuple[dict, str | None, dict | None]:
    """Rebuild (assistant message, finish_reason, usage) from a chat.completions SSE stream."""
    content: list[str] = []
    reasoning: list[str] = []
    calls: dict[int, dict] = {}
    finish, usage = None, None
    for line in raw.decode("utf-8", "replace").splitlines():
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except ValueError:
            continue
        if chunk.get("usage"):
            usage = chunk["usage"]
        for c in chunk.get("choices") or []:
            d = c.get("delta") or {}
            if d.get("content"):
                content.append(d["content"])
            for rk in ("reasoning_content", "reasoning"):
                if d.get(rk):
                    reasoning.append(d[rk])
            for tc in d.get("tool_calls") or []:
                slot = calls.setdefault(tc.get("index", 0), {"id": None, "type": "function",
                                                              "function": {"name": "", "arguments": ""}})
                if tc.get("id"):
                    slot["id"] = tc["id"]
                f = tc.get("function") or {}
                if f.get("name"):
                    slot["function"]["name"] += f["name"]
                if f.get("arguments"):
                    slot["function"]["arguments"] += f["arguments"]
            if c.get("finish_reason"):
                finish = c["finish_reason"]
    msg: dict[str, Any] = {"role": "assistant", "content": "".join(content) if content else None}
    if calls:
        msg["tool_calls"] = [calls[k] for k in sorted(calls)]
    if reasoning:
        msg["reasoning_content"] = "".join(reasoning)
    return msg, finish, usage


def partial_message(raw: bytes, keep: int = PARTIAL_KEEP) -> dict:
    """What the model had written when the stream was cut: content, reasoning and tool-call
    arguments so far, each trimmed to its last ``keep`` characters. A reply that runs until the
    attempt times out is where a text loop shows, so it must not be thrown away."""
    msg, _, _ = assemble_sse(raw)
    out: dict[str, Any] = {"role": "assistant", "content": (msg.get("content") or "")[-keep:]}
    if msg.get("reasoning_content"):
        out["reasoning_content"] = msg["reasoning_content"][-keep:]
    args = "\n".join((c.get("function") or {}).get("arguments") or "" for c in msg.get("tool_calls") or [])
    if args:
        out["tool_arguments"] = args[-keep:]
    return out


def response_message(body: dict) -> tuple[dict, str | None, dict | None]:
    """(assistant message, finish_reason, usage) from a non-streamed chat.completions body."""
    ch = (body.get("choices") or [{}])[0]
    m = dict(ch.get("message") or {})
    out: dict[str, Any] = {"role": "assistant", "content": m.get("content")}
    if m.get("tool_calls"):
        out["tool_calls"] = [{"id": t.get("id"), "type": "function",
                              "function": {"name": (t.get("function") or {}).get("name"),
                                           "arguments": (t.get("function") or {}).get("arguments")}}
                             for t in m["tool_calls"]]
    r = m.get("reasoning_content") or m.get("reasoning")
    if r:
        out["reasoning_content"] = r
    return out, ch.get("finish_reason"), body.get("usage")


def strip_usage_chunks(raw: bytes) -> bytes:
    """Drop usage-only SSE events (``choices: []``) the client did not ask for."""
    out = []
    for event in raw.split(b"\n\n"):
        line = event.strip()
        if line.startswith(b"data:") and line[5:].strip() != b"[DONE]":
            try:
                chunk = json.loads(line[5:])
            except ValueError:
                chunk = None
            if isinstance(chunk, dict) and chunk.get("usage") and not chunk.get("choices"):
                continue
        out.append(event)
    return b"\n\n".join(out)


def _usage_only(event: bytes) -> bool:
    line = event.strip()
    if not line.startswith(b"data:") or line[5:].strip() == b"[DONE]":
        return False
    try:
        chunk = json.loads(line[5:])
    except ValueError:
        return False
    return isinstance(chunk, dict) and bool(chunk.get("usage")) and not chunk.get("choices")


def sse_events(lines: Iterable[bytes]) -> Iterator[bytes]:
    """Group the lines of an SSE body into events, each ending with its blank line."""
    buf: list[bytes] = []
    for line in lines:
        buf.append(line)
        if not line.strip():
            if len(buf) > 1:
                yield b"".join(buf)
            buf = []
    if any(part.strip() for part in buf):
        yield b"".join(buf) + b"\n\n"


def synthetic_reply(body: dict, text: str) -> tuple[bytes, str]:
    """A closing assistant message (no tool call) in the shape the request asked for."""
    cid, model, now = "chatcmpl-loopbench", body.get("model", "loopbench"), int(time.time())
    if not body.get("stream"):
        return json.dumps({
            "id": cid, "object": "chat.completion", "created": now, "model": model,
            "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}}).encode(), "application/json"

    def ev(delta: dict, fin: str | None = None) -> bytes:
        return b"data: " + json.dumps({"id": cid, "object": "chat.completion.chunk", "created": now, "model": model,
                                       "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}).encode() + b"\n\n"

    return (ev({"role": "assistant", "content": ""}) + ev({"content": text}) + ev({}, "stop")
            + b"data: [DONE]\n\n"), "text/event-stream"


def _reply_key(msg: dict) -> str | None:
    calls = msg.get("tool_calls") or []
    if not calls:
        return None
    return " || ".join(sorted(f"{(c.get('function') or {}).get('name')} "
                              f"{canonical_args((c.get('function') or {}).get('arguments'))}" for c in calls))


class LoggingProxy:
    """``with LoggingProxy(upstream) as proxy: harness(base_url=proxy.url(attempt_id))``."""

    def __init__(self, upstream: str, *, api_key: str | None = None, inject: dict | None = None,
                 force: dict | None = None, max_turns: int = 0, abort_streak: int = 0,
                 timeout: float = 600.0, include_usage: bool = True) -> None:
        self.upstream = upstream.rstrip("/")
        self.api_key = api_key
        self.inject, self.force = dict(inject or {}), dict(force or {})
        self.max_turns, self.abort_streak = max_turns, abort_streak
        self.timeout, self.include_usage = timeout, include_usage
        self._lock = threading.Lock()
        self._logs: dict[str, list[dict]] = collections.defaultdict(list)
        self._state: dict[str, dict] = collections.defaultdict(
            lambda: {"replies": 0, "last_key": None, "streak": 0, "turn_cap": False, "aborted_loop": False,
                     "seed": None})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    # -- public ---------------------------------------------------------------------------------
    def url(self, attempt: str, seed: int | None = None) -> str:
        """Base URL for one attempt. With ``seed``, request i of the attempt is sent with seed + i
        (unless the harness set one), so a sampled run can be repeated."""
        if seed is not None:
            with self._lock:
                self._state[attempt]["seed"] = seed
        return f"http://127.0.0.1:{self.port}/a/{attempt}/v1"

    def pop(self, attempt: str) -> tuple[list[dict], dict]:
        """(log entries, state) of an attempt; the attempt is forgotten."""
        with self._lock:
            return self._logs.pop(attempt, []), dict(self._state.pop(attempt, {}))

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def __enter__(self) -> LoggingProxy:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- internals ------------------------------------------------------------------------------
    def _intervention(self, attempt: str) -> str | None:
        """Which closing message to send instead of asking the model, if any. Caller holds the lock."""
        st = self._state[attempt]
        if st["aborted_loop"] or (self.abort_streak and st["streak"] >= self.abort_streak):
            st["aborted_loop"] = True
            return "aborted_loop"
        if self.max_turns and st["replies"] >= self.max_turns:
            st["turn_cap"] = True
            return "turn_cap"
        return None

    def _record_reply(self, attempt: str, msg: dict) -> None:
        """Caller holds the lock."""
        st = self._state[attempt]
        st["replies"] += 1
        key = _reply_key(msg)
        st["streak"] = st["streak"] + 1 if (key is not None and key == st["last_key"]) else (1 if key else 0)
        st["last_key"] = key

    def _request(self, method: str, rest: str, body: bytes | None, auth: str) -> urllib.request.Request:
        req = urllib.request.Request(self.upstream + rest, data=body, method=method)
        req.add_header("Content-Type", "application/json")
        key = self.api_key or auth
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        return req

    def _forward(self, method: str, rest: str, body: bytes | None, auth: str) -> tuple[int, bytes, str]:
        req = self._request(method, rest, body, auth)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, r.read(), r.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            return e.code, e.read(), "application/json"
        except (urllib.error.URLError, OSError) as e:  # server down / timed out: an infra failure
            return 502, json.dumps({"error": {"message": f"loopbench proxy: upstream unreachable: {e}"}}).encode(), \
                "application/json"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        proxy = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a: object) -> None:
                pass

            def _reply(self, code: int, data: bytes, ctype: str = "application/json") -> None:
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _relay(self, rest: str, payload: bytes, keep_usage: bool) -> tuple[int, bytes, str, bool]:
                """Forward a streamed request and pass the reply on as it arrives.

                Returns (status, the complete upstream body, content type, sent): ``sent`` is False
                when nothing has gone to the client yet and the caller still has to reply. Status
                is CLIENT_GONE when the client closed the connection part-way."""
                req = proxy._request("POST", rest, payload, self._auth())
                raw: list[bytes] = []
                try:
                    with urllib.request.urlopen(req, timeout=proxy.timeout) as r:
                        ctype = r.headers.get("Content-Type", "application/json")
                        if "text/event-stream" not in ctype:
                            return r.status, r.read(), ctype, False
                        self.send_response(200)
                        self.send_header("Content-Type", ctype)
                        self.send_header("Cache-Control", "no-cache")
                        self.send_header("Transfer-Encoding", "chunked")
                        self.end_headers()
                        try:
                            for event in sse_events(r):
                                raw.append(event)
                                if keep_usage or not _usage_only(event):
                                    self.wfile.write(b"%x\r\n%s\r\n" % (len(event), event))
                                    self.wfile.flush()
                        except (urllib.error.URLError, http.client.HTTPException, TimeoutError):
                            pass  # upstream died mid-reply: end the stream, log what arrived
                        self.wfile.write(b"0\r\n\r\n")
                        self.wfile.flush()
                        return 200, b"".join(raw), ctype, True
                except urllib.error.HTTPError as e:
                    return e.code, e.read(), "application/json", False
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    self.close_connection = True
                    return CLIENT_GONE, b"".join(raw), "text/event-stream", True
                except (urllib.error.URLError, OSError) as e:
                    msg = json.dumps({"error": {"message": f"loopbench proxy: upstream unreachable: {e}"}})
                    return 502, msg.encode(), "application/json", False

            def _auth(self) -> str:
                return (self.headers.get("Authorization") or "").removeprefix("Bearer ").strip()

            def do_GET(self) -> None:
                m = _ROUTE.match(self.path)
                if not m:
                    return self._reply(404, b"{}")
                self._reply(*proxy._forward("GET", m.group(2), None, self._auth()))

            def do_POST(self) -> None:
                m = _ROUTE.match(self.path)
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                if not m:
                    return self._reply(404, b"{}")
                attempt, rest = m.group(1), m.group(2)
                try:
                    body = json.loads(raw)
                except ValueError:
                    return self._reply(400, b'{"error":"bad json"}')
                is_chat = rest.endswith("/chat/completions")
                t0 = time.time()
                if is_chat:
                    with proxy._lock:
                        why = proxy._intervention(attempt)
                        index = proxy._state[attempt]["replies"]
                        seed = proxy._state[attempt]["seed"]
                    if why:
                        data, ctype = synthetic_reply(body, TURN_CAP_TEXT if why == "turn_cap" else ABORT_TEXT)
                        with proxy._lock:
                            proxy._logs[attempt].append({"t": t0, "dt": 0.0, "path": rest, "status": 200,
                                                         "synthetic": why, "request": {}})
                        return self._reply(200, data, ctype)
                fwd = dict(body)
                asked_usage = bool((body.get("stream_options") or {}).get("include_usage"))
                if is_chat:
                    for k, v in proxy.inject.items():
                        fwd.setdefault(k, v)
                    fwd.update(proxy.force)
                    if seed is not None and "seed" not in fwd:
                        fwd["seed"] = seed + index
                    if proxy.include_usage and body.get("stream") and not asked_usage:
                        fwd["stream_options"] = {**(body.get("stream_options") or {}), "include_usage": True}
                sent = False
                if is_chat and body.get("stream"):
                    code, data, ctype, sent = self._relay(rest, json.dumps(fwd).encode(), asked_usage)
                else:
                    code, data, ctype = proxy._forward("POST", rest, json.dumps(fwd).encode(), self._auth())
                entry: dict[str, Any] = {"t": t0, "dt": round(time.time() - t0, 3), "path": rest, "status": code,
                                         "request": body}
                if code == 200 and is_chat:
                    try:
                        if body.get("stream"):
                            msg, finish, usage = assemble_sse(data)
                            if not asked_usage:
                                data = strip_usage_chunks(data)
                        else:
                            msg, finish, usage = response_message(json.loads(data))
                        entry.update(response=msg, finish_reason=finish, usage=usage)
                    except (ValueError, KeyError, TypeError, AttributeError) as e:
                        entry["parse_error"] = repr(e)
                        entry["raw"] = data[-4000:].decode("utf-8", "replace")
                elif code == CLIENT_GONE:
                    entry["raw"] = f"client closed the connection after {len(data)} bytes of the reply"
                    with contextlib.suppress(ValueError, KeyError, TypeError, AttributeError):
                        entry["partial_response"] = partial_message(data)
                else:
                    entry["raw"] = data[-4000:].decode("utf-8", "replace")
                with proxy._lock:
                    proxy._logs[attempt].append(entry)
                    if "response" in entry:
                        proxy._record_reply(attempt, entry["response"])
                if not sent:
                    self._reply(code, data, ctype)

        return Handler
