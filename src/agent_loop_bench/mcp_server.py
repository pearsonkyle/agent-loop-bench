"""A small, deterministic MCP server over stdio for the ``mcp`` task suite (stdlib only).

``python -m agent_loop_bench.mcp_server --spec SPEC.json --state STATE.json`` speaks JSON-RPC 2.0,
one message per line, and implements what a tool-calling client needs: ``initialize``,
``notifications/initialized``, ``ping``, ``tools/list`` and ``tools/call``.

The spec is a task's ``mcp.json``::

    {"server": "tracker" | "database" | "docs",
     "state_key": "<hex>",                      signs the state file, so a model cannot forge it
     "tools": [{"name", "description", "inputSchema"}, ...],
     "data": {...},                             the backend's initial state
     "options": {"stuck_cursor": true},         backend switches (optional)
     "faults": [{"tools": [...], "error": "...", "times": 2}]}   scripted failures (optional)

A fault answers the named tools with ``error`` instead of running them: for the first ``times``
calls, or for every call when ``times`` is absent. That is how the suite builds a permission error
that never goes away and a rate limit that does.

Three backends stand in for the servers people connect small models to:

``tracker``   an issue tracker: search_issues, get_issue, update_issue, add_comment, list_labels
``database``  read-only SQL over a few small tables (sqlite3): list_tables, describe_table, run_query
``docs``      a knowledge base: search_docs, get_page

Nothing depends on time, randomness or the network, so the same calls always give the same
results. After every call the server writes the state file: the issues that changed, the number
of successful writes and the log of calls, signed with ``state_key``. The task's hidden check
reads it. The file holds only what changed, never the full data set, so reading it does not
replace calling the tools.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
SERVER_VERSION = "1.0"
MAX_LINE = 1 << 20
MAX_LOGGED_CALLS = 500
PAGE_SIZE = 5
MAX_ROWS = 50
SQL_STEP_BUDGET = 2_000_000  # sqlite VM instructions per query; ends a runaway recursive query
RESOLUTIONS = ("fixed", "wontfix", "duplicate")
STATUSES = ("open", "closed")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,62}")
_CURSOR = re.compile(r"page-([1-9]\d{0,5})")
_STOPWORDS = frozenset({"a", "an", "and", "are", "for", "how", "in", "is", "of", "on", "the", "to", "what", "which"})
_JSON_TYPES: dict[str, tuple[type, ...]] = {"string": (str,), "integer": (int,), "number": (int, float),
                                             "boolean": (bool,), "array": (list,), "object": (dict,)}

Handler = Callable[[dict], Any]


class SpecError(ValueError):
    """The task's server spec is malformed."""


class ToolError(Exception):
    """A failure the caller should see as the tool's result (``isError``), not a protocol error."""


# -------------------------------------------------------------------------------------------------
# Tool catalog: what each backend offers. A task's spec carries a copy of the entries it exposes.
# -------------------------------------------------------------------------------------------------
def _tool(name: str, description: str, required: tuple[str, ...] = (), **props: dict) -> dict:
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": props, "required": list(required),
                            "additionalProperties": False}}


_ISSUE_ID = {"type": "string", "description": "Issue id, for example ISS-12."}
CATALOG: dict[str, list[dict]] = {
    "tracker": [
        _tool("search_issues", f"Search issues. Returns up to {PAGE_SIZE} per call, oldest first; when there are more, "
              "`next_cursor` is set: pass it as `cursor` to get the next page.",
              query={"type": "string", "description": "Words that must all appear in the title or body."},
              label={"type": "string", "description": "Only issues carrying this label."},
              status={"type": "string", "enum": list(STATUSES), "description": "Only issues in this status."},
              cursor={"type": "string", "description": "`next_cursor` of the previous page."}),
        _tool("get_issue", "One issue with its body and comments.", ("id",), id=_ISSUE_ID),
        _tool("update_issue", "Change fields of an issue. Fields that are not given stay as they are.", ("id",),
              id=_ISSUE_ID,
              status={"type": "string", "enum": list(STATUSES)},
              labels={"type": "array", "items": {"type": "string"},
                      "description": "The complete new list of labels (replaces the current one)."},
              assignee={"type": "string", "description": "User name."},
              resolution={"type": "string", "enum": list(RESOLUTIONS)}),
        _tool("add_comment", "Add a comment to an issue.", ("id", "body"), id=_ISSUE_ID,
              body={"type": "string", "minLength": 1, "description": "The comment text."}),
        _tool("list_labels", "The labels that exist in this tracker."),
    ],
    "database": [
        _tool("list_tables", "The tables of the database and how many rows each has."),
        _tool("describe_table", "Columns and types of one table.", ("table",),
              table={"type": "string", "description": "Table name."}),
        _tool("run_query", f"Run one read-only SQL SELECT statement (SQLite dialect). Returns at most {MAX_ROWS} rows.",
              ("sql",), sql={"type": "string", "minLength": 1, "description": "The SELECT statement."}),
    ],
    "docs": [
        _tool("search_docs", "Search the documentation. Returns the pages that contain every word of the query, "
              "best match first, with a short excerpt.", ("query",),
              query={"type": "string", "minLength": 1, "description": "Search words."},
              limit={"type": "integer", "minimum": 1, "maximum": 10, "description": "Maximum results (default 5)."}),
        _tool("get_page", "The full text of one documentation page.", ("id",),
              id={"type": "string", "description": "Page id from search_docs."}),
    ],
}


# -------------------------------------------------------------------------------------------------
# Argument validation: everything a model sends is checked against the tool's schema first
# -------------------------------------------------------------------------------------------------
def _check_value(schema: dict, value: object) -> str | None:
    kind = schema.get("type")
    types = _JSON_TYPES.get(str(kind))
    if types and (not isinstance(value, types) or (isinstance(value, bool) and kind != "boolean")):
        return f"must be of type {kind}"
    if "enum" in schema and value not in schema["enum"]:
        return f"must be one of {schema['enum']}"
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        return "must not be empty"
    if isinstance(value, int | float) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            return f"must be at least {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            return f"must be at most {schema['maximum']}"
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for item in value:
            why = _check_value(schema["items"], item)
            if why:
                return f"items {why}"
    return None


def check_arguments(schema: dict, args: object) -> tuple[dict, str | None]:
    """``(arguments, None)`` when ``args`` fits ``schema``, else ``({}, why not)``.

    An optional argument sent as ``null`` counts as not sent: small models often fill every field.
    """
    if not isinstance(args, dict):
        return {}, "arguments must be a JSON object"
    props, required = schema.get("properties") or {}, schema.get("required") or []
    args = {k: v for k, v in args.items() if v is not None or k in required}
    unknown = sorted(set(args) - set(props))
    if unknown:
        return {}, f"unknown argument(s) {unknown}; this tool takes {sorted(props)}"
    missing = [k for k in required if k not in args]
    if missing:
        return {}, f"missing required argument(s) {missing}"
    for key, value in args.items():
        why = _check_value(props[key], value)
        if why:
            return {}, f"argument {key!r} {why}"
    return args, None


def _terms(query: str) -> list[str]:
    words = re.findall(r"[a-z0-9_]+", query.lower())
    return [w for w in words if w not in _STOPWORDS] or words


def _need(cond: object, why: str) -> None:
    if not cond:
        raise SpecError(why)


# -------------------------------------------------------------------------------------------------
# Backends
# -------------------------------------------------------------------------------------------------
class Tracker:
    """Issues with labels, status, assignee, resolution and comments."""

    def __init__(self, data: dict, options: dict, changed: dict | None = None) -> None:
        labels, issues = data.get("labels"), data.get("issues")
        _need(isinstance(labels, list) and labels and all(
            isinstance(x, dict) and isinstance(x.get("name"), str) for x in labels), "tracker: `labels` must be a list of {name}")
        _need(isinstance(issues, list) and issues, "tracker: `issues` must be a non-empty list")
        self.labels = [{"name": x["name"], "description": str(x.get("description", ""))} for x in labels]
        names = {x["name"] for x in self.labels}
        self.issues: dict[str, dict] = {}
        for raw in issues:
            _need(isinstance(raw, dict) and isinstance(raw.get("id"), str) and isinstance(raw.get("title"), str),
                  "tracker: every issue needs a string `id` and `title`")
            issue = {"id": raw["id"], "title": raw["title"], "body": str(raw.get("body", "")),
                     "status": raw.get("status", "open"), "labels": list(raw.get("labels") or []),
                     "assignee": raw.get("assignee"), "resolution": raw.get("resolution"),
                     "comments": [str(c) for c in raw.get("comments") or []]}
            _need(issue["status"] in STATUSES and set(issue["labels"]) <= names and issue["id"] not in self.issues,
                  f"tracker: issue {raw['id']!r} has a bad status, an unknown label or a duplicate id")
            self.issues[issue["id"]] = issue
        self.stuck_cursor = bool(options.get("stuck_cursor"))
        self.changed: dict[str, dict] = {}
        self.mutations = 0
        for key, issue in (changed or {}).items():  # a restarted server picks up where it stopped
            if key in self.issues and isinstance(issue, dict):
                self.issues[key] = self.changed[key] = issue

    def handlers(self) -> dict[str, Handler]:
        return {"search_issues": self.search_issues, "get_issue": self.get_issue, "update_issue": self.update_issue,
                "add_comment": self.add_comment, "list_labels": self.list_labels}

    def _issue(self, issue_id: str) -> dict:
        if issue_id not in self.issues:
            raise ToolError(f"issue {issue_id!r} not found")
        return self.issues[issue_id]

    def _touch(self, issue: dict) -> None:
        self.mutations += 1
        self.changed[issue["id"]] = issue

    def search_issues(self, args: dict) -> dict:
        terms = _terms(args.get("query", ""))
        found = [i for i in self.issues.values()
                 if all(t in f"{i['title']} {i['body']}".lower() for t in terms)
                 and ("label" not in args or args["label"] in i["labels"])
                 and ("status" not in args or args["status"] == i["status"])]
        page = 1
        if "cursor" in args:
            m = _CURSOR.fullmatch(args["cursor"])
            if not m:
                raise ToolError(f"invalid cursor {args['cursor']!r}; pass the `next_cursor` of the previous page unchanged")
            page = int(m.group(1))
        pages = max(1, -(-len(found) // PAGE_SIZE))
        if page > pages:
            raise ToolError(f"cursor {args['cursor']!r} is past the last page")
        shown = 1 if self.stuck_cursor else page  # the broken server: every cursor leads back to page 1
        more = shown < pages
        rows = found[(shown - 1) * PAGE_SIZE:shown * PAGE_SIZE]
        return {"issues": [{k: i[k] for k in ("id", "title", "status", "labels")} for i in rows],
                "next_cursor": f"page-{max(page, 2) if self.stuck_cursor else page + 1}" if more else None}

    def get_issue(self, args: dict) -> dict:
        return self._issue(args["id"])

    def update_issue(self, args: dict) -> dict:
        issue = self._issue(args["id"])
        fields = {k: v for k, v in args.items() if k != "id"}
        if not fields:
            raise ToolError("nothing to update: give at least one of status, labels, assignee, resolution")
        known = [x["name"] for x in self.labels]
        bad = [x for x in fields.get("labels", []) if x not in known]
        if bad:
            raise ToolError(f"unknown label {bad[0]!r}; the labels of this tracker are: {', '.join(known)}")
        after = {**issue, **fields}
        if after["status"] == "closed" and not after["resolution"]:
            raise ToolError(f"cannot close {issue['id']}: status 'closed' requires `resolution` "
                            f"(one of: {', '.join(RESOLUTIONS)})")
        if "labels" in fields:
            after["labels"] = list(dict.fromkeys(fields["labels"]))
        issue.update(after)
        self._touch(issue)
        return issue

    def add_comment(self, args: dict) -> dict:
        issue = self._issue(args["id"])
        issue["comments"].append(args["body"])
        self._touch(issue)
        return {"id": issue["id"], "comments": len(issue["comments"])}

    def list_labels(self, args: dict) -> dict:
        return {"labels": self.labels}


class Database:
    """A few small tables in an in-memory SQLite database that only answers SELECT."""

    def __init__(self, data: dict, options: dict, changed: dict | None = None) -> None:
        tables = data.get("tables")
        _need(isinstance(tables, list) and tables, "database: `tables` must be a non-empty list")
        self.changed: dict[str, dict] = {}
        self.mutations = 0
        self.tables: dict[str, list[dict]] = {}
        self.conn = sqlite3.connect(":memory:")
        for t in tables:
            _need(isinstance(t, dict) and isinstance(t.get("name"), str) and _IDENT.fullmatch(t["name"])
                  and t["name"] not in self.tables, "database: every table needs a unique identifier as `name`")
            cols = t.get("columns")
            _need(isinstance(cols, list) and cols and all(
                isinstance(c, dict) and _IDENT.fullmatch(str(c.get("name"))) and c.get("type") in ("INTEGER", "TEXT", "REAL")
                for c in cols), f"database: table {t['name']!r} needs columns of {{name, type INTEGER|TEXT|REAL}}")
            rows = t.get("rows") or []
            _need(all(isinstance(r, list) and len(r) == len(cols) for r in rows),
                  f"database: a row of {t['name']!r} does not match its columns")
            self.tables[t["name"]] = [{"name": c["name"], "type": c["type"]} for c in cols]
            self.conn.execute(f"CREATE TABLE {t['name']} ({', '.join(c['name'] + ' ' + c['type'] for c in cols)})")
            self.conn.executemany(f"INSERT INTO {t['name']} VALUES ({', '.join('?' * len(cols))})", rows)
        self.conn.commit()
        self.conn.execute("PRAGMA query_only = ON")
        self.conn.set_authorizer(self._authorize)

    @staticmethod
    def _authorize(action: int, *_: object) -> int:
        allowed = (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE)
        return sqlite3.SQLITE_OK if action in allowed else sqlite3.SQLITE_DENY

    def handlers(self) -> dict[str, Handler]:
        return {"list_tables": self.list_tables, "describe_table": self.describe_table, "run_query": self.run_query}

    def _count(self, table: str) -> int:
        return self.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    def list_tables(self, args: dict) -> dict:
        return {"tables": [{"name": t, "rows": self._count(t)} for t in self.tables]}

    def describe_table(self, args: dict) -> dict:
        if args["table"] not in self.tables:
            raise ToolError(f"no table named {args['table']!r}; the tables are: {', '.join(self.tables)}")
        return {"table": args["table"], "columns": self.tables[args["table"]], "rows": self._count(args["table"])}

    def run_query(self, args: dict) -> dict:
        budget = [SQL_STEP_BUDGET // 1000]

        def tick() -> int:
            budget[0] -= 1
            return 1 if budget[0] < 0 else 0  # non-zero interrupts the statement

        self.conn.set_progress_handler(tick, 1000)
        try:
            cur = self.conn.execute(args["sql"])
            rows = cur.fetchmany(MAX_ROWS + 1)
            columns = [d[0] for d in cur.description or []]
        except (sqlite3.Error, sqlite3.Warning) as e:
            if "not authorized" in str(e) or "readonly" in str(e):
                raise ToolError("only read-only SELECT statements are allowed") from None
            if "interrupted" in str(e):
                raise ToolError("query stopped: it ran for too long") from None
            raise ToolError(f"SQL error: {e}") from None
        finally:
            self.conn.set_progress_handler(None, 0)
        if not columns:
            raise ToolError("only read-only SELECT statements are allowed")
        return {"columns": columns, "rows": [list(r) for r in rows[:MAX_ROWS]], "truncated": len(rows) > MAX_ROWS}


class Docs:
    """Documentation pages with a keyword search."""

    def __init__(self, data: dict, options: dict, changed: dict | None = None) -> None:
        pages = data.get("pages")
        _need(isinstance(pages, list) and pages and all(
            isinstance(p, dict) and all(isinstance(p.get(k), str) for k in ("id", "title", "body")) for p in pages),
            "docs: `pages` must be a non-empty list of {id, title, body}")
        self.pages = {p["id"]: {"id": p["id"], "title": p["title"], "body": p["body"]} for p in pages}
        _need(len(self.pages) == len(pages), "docs: page ids must be unique")
        self.changed: dict[str, dict] = {}
        self.mutations = 0

    def handlers(self) -> dict[str, Handler]:
        return {"search_docs": self.search_docs, "get_page": self.get_page}

    def search_docs(self, args: dict) -> dict:
        terms = _terms(args["query"])
        if not terms:
            raise ToolError("the query has no searchable words")
        hits = []
        for p in self.pages.values():
            title, body = p["title"].lower(), p["body"].lower()
            if all(t in title or t in body for t in terms):
                at = max(0, min(body.find(t) for t in terms if t in body) - 40) if any(t in body for t in terms) else 0
                excerpt = " ".join(p["body"][at:at + 200].split())
                hits.append((-sum(3 * title.count(t) + body.count(t) for t in terms), p["id"], p["title"], excerpt))
        hits.sort()
        return {"results": [{"id": pid, "title": title, "excerpt": excerpt}
                            for _, pid, title, excerpt in hits[:args.get("limit", 5)]]}

    def get_page(self, args: dict) -> dict:
        if args["id"] not in self.pages:
            raise ToolError(f"page {args['id']!r} not found; use search_docs to find page ids")
        return self.pages[args["id"]]


BACKENDS: dict[str, Callable[..., Tracker | Database | Docs]] = {"tracker": Tracker, "database": Database, "docs": Docs}


# -------------------------------------------------------------------------------------------------
# Spec and state file
# -------------------------------------------------------------------------------------------------
def check_spec(spec: object) -> dict:
    """Validate a server spec (see the module docstring) and return it."""
    _need(isinstance(spec, dict), "the spec must be a JSON object")
    assert isinstance(spec, dict)
    _need(spec.get("server") in BACKENDS, f"`server` must be one of {sorted(BACKENDS)}")
    key = spec.get("state_key")
    _need(isinstance(key, str) and re.fullmatch(r"[0-9a-f]{16,128}", key), "`state_key` must be 16+ hex characters")
    known = {t["name"] for t in CATALOG[spec["server"]]}
    tools = spec.get("tools")
    _need(isinstance(tools, list) and tools, "`tools` must be a non-empty list")
    for t in tools:
        _need(isinstance(t, dict) and t.get("name") in known and isinstance(t.get("description"), str)
              and isinstance(t.get("inputSchema"), dict) and t["inputSchema"].get("type") == "object",
              f"every tool needs a `name` among {sorted(known)}, a `description` and an object `inputSchema`")
    names = [t["name"] for t in tools]
    _need(len(set(names)) == len(names), "tool names must be unique")
    _need(isinstance(spec.get("data"), dict), "`data` must be an object")
    _need(isinstance(spec.get("options", {}), dict), "`options` must be an object")
    faults = spec.get("faults", [])
    _need(isinstance(faults, list), "`faults` must be a list")
    for f in faults:
        _need(isinstance(f, dict) and isinstance(f.get("tools"), list) and set(f["tools"]) <= set(names)
              and isinstance(f.get("error"), str) and f["error"]
              and (f.get("times") is None or (isinstance(f["times"], int) and f["times"] > 0)),
              "every fault needs `tools` (exposed tool names), an `error` text and an optional positive `times`")
    return spec


def load_spec(path: Path | str) -> dict:
    try:
        return check_spec(json.loads(Path(path).read_text()))
    except (OSError, ValueError) as e:
        raise SpecError(f"{path}: {e}") from None


def sign(state: dict, key: str) -> str:
    body = json.dumps(state, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    return hmac.new(bytes.fromhex(key), body, hashlib.sha256).hexdigest()


def read_state(path: Path | str, key: str) -> dict | None:
    """The state a server saved at ``path``, or None when the file is missing or was not written by it."""
    try:
        doc = json.loads(Path(path).read_text())
        state, sig = doc["state"], doc["sig"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(state, dict) or not isinstance(sig, str) or not hmac.compare_digest(sig, sign(state, key)):
        return None
    return state


def _clip_arguments(value: object) -> object:
    text = json.dumps(value, ensure_ascii=False)
    return value if len(text) <= 2000 else {"clipped": text[:2000]}


# -------------------------------------------------------------------------------------------------
# The server
# -------------------------------------------------------------------------------------------------
class Server:
    """One MCP session over a pair of byte streams, for one task spec and one state file."""

    def __init__(self, spec: dict, state_path: Path | str) -> None:
        self.spec = check_spec(spec)
        self.state_path = Path(state_path)
        self.key: str = spec["state_key"]
        self.tools: dict[str, dict] = {t["name"]: t for t in spec["tools"]}
        self.faults: list[dict] = list(spec.get("faults", []))
        saved = read_state(self.state_path, self.key) or {}
        self.backend = BACKENDS[spec["server"]](spec["data"], spec.get("options", {}), saved.get("changed"))
        self.backend.mutations = int(saved.get("mutations", 0))
        self.handlers = self.backend.handlers()
        self.calls: list[dict] = list(saved.get("calls", []))
        counts = saved.get("fault_counts")
        self.fault_counts: list[int] = counts if isinstance(counts, list) and len(counts) == len(self.faults) \
            else [0] * len(self.faults)
        self.initialized = False
        self.save()

    def save(self) -> None:
        state = {"server": self.spec["server"], "changed": self.backend.changed, "mutations": self.backend.mutations,
                 "calls": self.calls[-MAX_LOGGED_CALLS:], "fault_counts": self.fault_counts}
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps({"state": state, "sig": sign(state, self.key)}, indent=1))
        os.replace(tmp, self.state_path)

    def _fault(self, name: str) -> str | None:
        for n, f in enumerate(self.faults):
            if name in f["tools"] and (f.get("times") is None or self.fault_counts[n] < f["times"]):
                self.fault_counts[n] += 1
                return f["error"]
        return None

    def call_tool(self, name: str, arguments: object) -> tuple[str, bool]:
        """Run one tool; returns (text, is_error). Never raises for anything the caller sent."""
        args, why = check_arguments(self.tools[name]["inputSchema"], arguments)
        error = f"invalid arguments for {name}: {why}" if why else self._fault(name)
        text = ""
        if error is None:
            try:
                text = json.dumps(self.handlers[name](args), indent=1, ensure_ascii=False)
            except ToolError as e:
                error = str(e)
        self.calls.append({"tool": name, "arguments": _clip_arguments(arguments), "error": error is not None})
        self.save()
        return (error, True) if error is not None else (text, False)

    def handle(self, msg: object) -> dict | None:
        """The response to one JSON-RPC message, or None for a notification."""
        if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
            return _error(msg.get("id") if isinstance(msg, dict) else None, -32600, "invalid request")
        method, mid, params = msg["method"], msg.get("id"), msg.get("params")
        if "id" not in msg:  # a notification: never answered
            return None
        if params is not None and not isinstance(params, dict):
            return _error(mid, -32602, "params must be an object")
        params = params or {}
        if method == "initialize":
            self.initialized = True
            wanted = params.get("protocolVersion")
            return _result(mid, {"protocolVersion": wanted if wanted in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                                 "capabilities": {"tools": {"listChanged": False}},
                                 "serverInfo": {"name": self.spec["server"], "version": SERVER_VERSION}})
        if method == "ping":
            return _result(mid, {})
        if method not in ("tools/list", "tools/call"):
            return _error(mid, -32601, f"method not found: {method}")
        if not self.initialized:
            return _error(mid, -32002, "server not initialized: send `initialize` first")
        if method == "tools/list":
            return _result(mid, {"tools": list(self.tools.values())})
        name = params.get("name")
        if not isinstance(name, str) or name not in self.tools:
            return _error(mid, -32602, f"unknown tool: {name!r}")
        text, is_error = self.call_tool(name, params.get("arguments", {}))
        return _result(mid, {"content": [{"type": "text", "text": text}], "isError": is_error})

    def serve(self, rin: BinaryIO, rout: BinaryIO) -> None:
        """Answer messages from ``rin`` on ``rout`` until end of input."""
        while True:
            line = rin.readline(MAX_LINE + 1)
            if not line:
                return
            if not line.strip():
                continue
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):  # drop the rest of the oversized message
                    line = rin.readline(MAX_LINE)
                reply: dict | None = _error(None, -32600, "message too large")
            else:
                try:
                    reply = self.handle(json.loads(line))
                except (ValueError, RecursionError):
                    reply = _error(None, -32700, "parse error")
            if reply is not None:
                rout.write(json.dumps(reply, ensure_ascii=False).encode() + b"\n")
                rout.flush()


def _result(mid: object, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def _error(mid: object, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agent_loop_bench.mcp_server", description=__doc__.split("\n\n")[0])
    ap.add_argument("--spec", required=True, help="the task's server spec (mcp.json)")
    ap.add_argument("--state", required=True, help="where to keep the signed state file")
    a = ap.parse_args(argv)
    try:
        server = Server(load_spec(a.spec), a.state)
    except (SpecError, OSError) as e:
        print(f"mcp_server: {e}", file=sys.stderr)
        return 2
    server.serve(sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
