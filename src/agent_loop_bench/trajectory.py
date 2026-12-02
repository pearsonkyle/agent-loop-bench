"""Harness-agnostic view of one agent attempt.

Every harness (pi, the OpenAI Agents SDK, mini-swe-agent, the built-in bare loop) talks to the
model over ``/v1/chat/completions`` through :mod:`agent_loop_bench.proxy`, which logs
each request and the reply the model gave. :func:`from_proxy_log` turns that log into a list of
:class:`Step` objects: what the model said, which tools it called, and what each call returned
(read back from the next request, where the harness reports it). The detectors only ever see
this structure, so one definition of "loop" applies to every harness and every model.

A saved attempt (``trajectories/*.json``) keeps the raw ``proxy_log``, so a run can be re-scored
after a detector changes.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

_WS = re.compile(r"\s+")
# Parts of a tool result that change between two runs of the same command without carrying any
# information: the OpenAI Agents SDK sandbox stamps a chunk id and a wall time on every result,
# test runners print how long they took. Left in, they make a repeated result look new.
_VOLATILE = [
    (re.compile(r"(?m)^Chunk ID: \S+$"), "Chunk ID: <id>"),
    (re.compile(r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?"), "<time>"),
    (re.compile(r"\b\d{1,2}:\d{2}:\d{2}(?:[.,]\d+)?\b"), "<time>"),
    (re.compile(r"(?i)\b\d+(?:\.\d+)?\s?(?:ms|msec|milliseconds?|s|secs?|seconds?|minutes?)\b"), "<duration>"),
    (re.compile(r"\b0x[0-9a-fA-F]{6,}\b"), "<addr>"),
]


def text_of(content: Any) -> str:
    """Message content as plain text (a string, a list of content parts, or None)."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for p in content:
            if isinstance(p, dict):
                parts.append(str(p.get("text") or p.get("content") or ""))
            else:
                parts.append(str(p))
        return "\n".join(parts)
    return str(content)


def canonical_args(raw: Any) -> str:
    """Tool arguments in a canonical form: parsed JSON re-serialised with sorted keys.

    Arguments that are not valid JSON (a truncated or malformed call) are kept as stripped text,
    so two identical malformed calls still compare equal.
    """
    if isinstance(raw, dict | list):
        return json.dumps(raw, sort_keys=True, ensure_ascii=False)
    s = "" if raw is None else str(raw)
    try:
        return json.dumps(json.loads(s), sort_keys=True, ensure_ascii=False)
    except (ValueError, TypeError):
        return s.strip()


def stable_result(text: str) -> str:
    """A tool result with its run-to-run noise (durations, timestamps, chunk ids, addresses) masked."""
    for rx, repl in _VOLATILE:
        text = rx.sub(repl, text)
    return text


def _digest(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:16]


@dataclass(frozen=True)
class Call:
    """One tool call and, when the harness reported it back, its result."""

    name: str
    args: str  # canonical_args()
    result: str | None = None
    valid_json: bool = True

    @property
    def key(self) -> str:
        return f"{self.name} {self.args}"

    @property
    def result_sig(self) -> str | None:
        return None if self.result is None else _digest(stable_result(self.result))


CUT_OFF = "client_gone"  # ``Step.finish`` of a reply whose stream was closed before it ended


@dataclass(frozen=True)
class Step:
    """One model response."""

    index: int
    content: str = ""
    reasoning: str = ""
    calls: tuple[Call, ...] = ()
    finish: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    request_chars: int = 0
    cut_off_text: str = ""  # tool-call arguments of a reply the stream was cut in the middle of
    reported_reasoning_tokens: int | None = None  # usage.completion_tokens_details.reasoning_tokens

    @property
    def reasoning_tokens(self) -> int:
        """Tokens of this reply spent on reasoning: the server's own count when it reports one
        (OpenAI-style ``completion_tokens_details``), else the reply's output tokens split by how
        many of its characters were reasoning (llama.cpp reports one total), else four characters
        a token."""
        if self.reported_reasoning_tokens is not None:
            return self.reported_reasoning_tokens
        if not self.reasoning:
            return 0
        if not self.completion_tokens:
            return len(self.reasoning) // 4
        rest = len(self.content) + len(self.cut_off_text) + sum(len(c.name) + len(c.args) for c in self.calls)
        return round(self.completion_tokens * len(self.reasoning) / (len(self.reasoning) + rest))

    @property
    def thinking_capped(self) -> bool:
        """The reply hit the output-token limit while the model was still reasoning: it used the
        whole budget and produced neither an answer nor a tool call."""
        return self.finish == "length" and bool(self.reasoning) and not self.calls and not self.content.strip()

    @property
    def key(self) -> str:
        """Identity of what the model did: the set of calls, or the text when it called nothing."""
        if self.calls:
            return " || ".join(sorted(c.key for c in self.calls))
        return "#text " + _digest(_WS.sub(" ", self.content).strip())

    @property
    def result_sig(self) -> str | None:
        """Identity of what came back; None while any result is unknown (e.g. the last step)."""
        if not self.calls:
            return ""
        sigs = [c.result_sig for c in sorted(self.calls, key=lambda c: c.key)]
        if any(s is None for s in sigs):
            return None
        return _digest("|".join(s or "" for s in sigs))

    @property
    def context_tokens(self) -> int:
        """Prompt size of the request behind this step (reported, else estimated at 4 chars/token)."""
        return self.prompt_tokens if self.prompt_tokens else self.request_chars // 4


@dataclass
class Trajectory:
    steps: list[Step] = field(default_factory=list)
    http_errors: list[dict] = field(default_factory=list)  # {"status", "raw"} of non-200 replies
    synthetic: list[str] = field(default_factory=list)  # proxy interventions: "turn_cap", ...
    auxiliary: int = 0  # harness housekeeping requests (context compaction, titles), not agent steps

    def __len__(self) -> int:
        return len(self.steps)


def _tool_results(messages: list[dict], want: list[dict]) -> dict[int, str]:
    """Results for the tool calls ``want`` (an assistant message's tool_calls) in ``messages``.

    The harness's next request ends with ``... assistant(tool_calls), tool, tool, ...``; take the
    last assistant message whose calls match by name and arguments, then pair the tool messages
    that follow it by ``tool_call_id`` (falling back to position).
    """
    sig = [((c.get("function") or {}).get("name"), canonical_args((c.get("function") or {}).get("arguments")))
           for c in want]
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("role") != "assistant" or not m.get("tool_calls"):
            continue
        have = [((c.get("function") or {}).get("name"), canonical_args((c.get("function") or {}).get("arguments")))
                for c in m["tool_calls"]]
        if have != sig:
            continue
        tools = []
        for t in messages[i + 1:]:
            if t.get("role") != "tool":
                break
            tools.append(t)
        by_id = {t.get("tool_call_id"): text_of(t.get("content")) for t in tools if t.get("tool_call_id")}
        out: dict[int, str] = {}
        for k, c in enumerate(m["tool_calls"]):
            if c.get("id") in by_id:
                out[k] = by_id[c.get("id")]
            elif k < len(tools) and len(by_id) < len(tools):
                out[k] = text_of(tools[k].get("content"))
        return out
    return {}


def _system_text(request: dict) -> str:
    msgs = request.get("messages") or []
    return text_of(msgs[0].get("content")) if msgs and msgs[0].get("role") in ("system", "developer") else ""


def _is_auxiliary(entry: dict, agent_request: dict) -> bool:
    """A request the harness makes for itself rather than as a step of the agent: it carries no
    tools and a different system prompt from the agent's (pi's context compaction is one). Its
    reply is not something the agent did, so it must not count as a step or end a loop."""
    req = entry.get("request") or {}
    if not agent_request or not agent_request.get("tools") or req.get("tools"):
        return False
    return _system_text(req) != _system_text(agent_request)


def from_proxy_log(entries: list[dict]) -> Trajectory:
    """Build a :class:`Trajectory` from the proxy's log of one attempt."""
    traj = Trajectory()
    chat = [e for e in entries if str(e.get("path", "")).endswith("/chat/completions")]
    chat.sort(key=lambda e: e.get("t", 0))
    agent_request: dict = {}
    for n, e in enumerate(chat):
        if e.get("synthetic"):
            traj.synthetic.append(str(e["synthetic"]))
            continue
        resp = e.get("response")
        if e.get("status") != 200 or not isinstance(resp, dict):
            traj.http_errors.append({"status": e.get("status"), "raw": str(e.get("raw", ""))[-2000:]})
            part = e.get("partial_response")
            if isinstance(part, dict) and not _is_auxiliary(e, agent_request):
                texts = [text_of(part.get(k)) for k in ("content", "reasoning_content", "tool_arguments")]
                if any(texts):  # a reply cut off mid-stream still shows what the model was writing
                    traj.steps.append(Step(index=len(traj.steps), content=texts[0], reasoning=texts[1],
                                           cut_off_text=texts[2], finish=CUT_OFF))
            continue
        if _is_auxiliary(e, agent_request):
            traj.auxiliary += 1
            continue
        agent_request = agent_request or (e.get("request") or {})
        raw_calls = resp.get("tool_calls") or []
        results: dict[int, str] = {}
        if raw_calls:
            for later in chat[n + 1:]:  # normally the very next request; skip retries / other agents
                results = _tool_results((later.get("request") or {}).get("messages") or [], raw_calls)
                if results:
                    break
        calls = []
        for k, c in enumerate(raw_calls):
            fn = c.get("function") or {}
            raw = fn.get("arguments")
            try:
                valid = isinstance(json.loads(raw) if isinstance(raw, str) else raw, dict)
            except (ValueError, TypeError):
                valid = False
            calls.append(Call(name=str(fn.get("name") or ""), args=canonical_args(raw),
                              result=results.get(k), valid_json=valid))
        usage = e.get("usage") or {}
        reported = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
        req = e.get("request") or {}
        chars = sum(len(text_of(m.get("content"))) + len(json.dumps(m.get("tool_calls") or ""))
                    for m in req.get("messages") or []) + len(json.dumps(req.get("tools") or ""))
        traj.steps.append(Step(
            index=len(traj.steps), content=text_of(resp.get("content")),
            reasoning=text_of(resp.get("reasoning_content") or resp.get("reasoning")),
            calls=tuple(calls), finish=e.get("finish_reason"),
            prompt_tokens=usage.get("prompt_tokens"), completion_tokens=usage.get("completion_tokens"),
            request_chars=chars, reported_reasoning_tokens=reported if isinstance(reported, int) else None))
    return traj
