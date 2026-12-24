"""The mock MCP server, its client, the ``mcp`` suite and the harness wiring. No model, no network."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from agent_loop_bench import cli, policies, report, runner
from agent_loop_bench.harnesses import HARNESSES, Harness, HarnessConfig, run_bare
from agent_loop_bench.mcp_client import STATE_FILE, McpClient, McpError, McpLaunch
from agent_loop_bench.mcp_server import (
    CATALOG,
    MAX_ROWS,
    PAGE_SIZE,
    Server,
    SpecError,
    check_arguments,
    check_spec,
    read_state,
)
from agent_loop_bench.mcp_tasks import MCP_SUITE, build_mcp
from agent_loop_bench.tasks import check_suite, load_tasks, materialize, mcp_launch, solution_calls, verify

KEY = "ab" * 16


@pytest.fixture(scope="module")
def suite(tmp_path_factory) -> dict[str, dict]:
    return {t["id"]: t for t in load_tasks(build_mcp(tmp_path_factory.mktemp("mcp")), suite=MCP_SUITE)}


def spec_of(task: dict) -> dict:
    return json.loads((Path(task["dir"]) / "mcp.json").read_text())


def server_for(task: dict, tmp_path: Path) -> Server:
    return Server(spec_of(task), tmp_path / "state.json")


def call(server: Server, tool: str, **arguments) -> dict | str:
    """The tool's result as parsed JSON, or its error text."""
    text, is_error = server.call_tool(tool, arguments)
    return text if is_error else json.loads(text)


def config(base_url: str, out: Path, tasks: list[dict], **kw) -> runner.RunConfig:
    return runner.RunConfig(base_url=base_url, model="scripted", out=out, harnesses=["bare"], tasks=tasks,
                            max_turns=12, attempt_timeout=60, concurrency=2, **kw)


# --- protocol ------------------------------------------------------------------------------------

def test_client_and_server_round_trip_over_stdio(suite, tmp_path):
    task = suite["mcp-tracker-relabel"]
    launch = mcp_launch(task, tmp_path)
    assert launch.state == tmp_path / STATE_FILE and launch.tool_name("get_issue") == "mcp__tracker__get_issue"
    with McpClient(launch) as client:
        assert client.server_info["name"] == "tracker"
        tools = client.list_tools()
        assert [t["name"] for t in tools] == ["search_issues", "get_issue", "update_issue", "add_comment", "list_labels"]
        assert all(t["inputSchema"]["type"] == "object" and t["description"] for t in tools)
        text, is_error = client.call_tool("search_issues", {"query": "CSV export header"})
        found = json.loads(text)["issues"]
        assert not is_error and len(found) == 1 and found[0]["labels"] == ["export", "needs-triage"]
        text, is_error = client.call_tool("get_issue", {"id": "ISS-9999"})
        assert is_error and "not found" in text  # a tool failure is a result, not a protocol error
        with pytest.raises(McpError, match="unknown tool"):
            client.call_tool("drop_everything", {})
        assert client.request("ping") == {}
        proc = client._proc
    assert proc.poll() == 0  # end of input stops the server
    state = read_state(launch.state, spec_of(task)["state_key"])
    assert [c["tool"] for c in state["calls"]] == ["search_issues", "get_issue"] and state["mutations"] == 0


def test_server_answers_malformed_and_out_of_order_messages(suite, tmp_path):
    launch = mcp_launch(suite["mcp-docs-config"], tmp_path)
    lines = [
        "this is not json",
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}),  # before initialize
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),  # a notification: no answer
        json.dumps({"jsonrpc": "2.0", "id": 3, "method": "resources/list"}),
        json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": ["get_page"]}),
        json.dumps([{"jsonrpc": "2.0", "id": 5, "method": "ping"}]),  # batches are not part of the protocol
        json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call",
                    "params": {"name": "get_page", "arguments": {"id": "gateway-timeouts"}}}),
    ]
    done = subprocess.run(launch.argv(), env=launch.env(), input="\n".join(lines) + "\n", capture_output=True,
                          text=True, timeout=60)
    replies = [json.loads(x) for x in done.stdout.splitlines()]
    assert done.returncode == 0 and [r.get("id") for r in replies] == [None, 1, 2, 3, 4, None, 6]
    assert [r["error"]["code"] for r in replies if "error" in r] == [-32700, -32002, -32601, -32602, -32600]
    assert replies[2]["result"]["protocolVersion"] == "2024-11-05" and "tools" in replies[2]["result"]["capabilities"]
    page = json.loads(replies[6]["result"]["content"][0]["text"])
    assert replies[6]["result"]["isError"] is False and "Default: 45" in page["body"]


def test_a_bad_spec_stops_the_server_with_a_reason(suite, tmp_path):
    good = spec_of(suite["mcp-db-join"])
    for change, why in (({"server": "mainframe"}, "server"), ({"state_key": "secret"}, "state_key"),
                        ({"tools": []}, "tools"), ({"tools": [{"name": "rm_rf", "description": "", "inputSchema": {}}]}, "tool"),
                        ({"faults": [{"tools": ["get_issue"], "error": "x"}]}, "fault"),
                        ({"faults": [{"tools": ["run_query"], "error": "x", "times": 0}]}, "fault"),
                        ({"data": {"tables": [{"name": "t; DROP", "columns": [], "rows": []}]}}, "identifier")):
        with pytest.raises(SpecError, match=why):
            Server({**good, **change}, tmp_path / "s.json")
    with pytest.raises(SpecError):
        check_spec(["not", "an", "object"])
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({**good, "server": "mainframe"}))
    with pytest.raises(McpError, match="exited with code 2.*`server` must be one of"), \
            McpClient(McpLaunch("database", bad, tmp_path / "state.json")):
        pass
    with pytest.raises(ValueError, match="must match"):
        McpLaunch("Bad Name!", bad, tmp_path / "state.json")
    with pytest.raises(ValueError, match="no mcp.json"):
        mcp_launch({"id": "x", "dir": str(tmp_path), "mcp": {"server": "docs"}}, tmp_path)
    with pytest.raises(ValueError, match="`mcp` must be"):
        mcp_launch({"id": "x", "dir": str(tmp_path), "mcp": "docs"}, tmp_path)


def test_arguments_from_the_model_are_checked_against_the_schema():
    schema = {t["name"]: t["inputSchema"] for kind in CATALOG.values() for t in kind}
    assert check_arguments(schema["update_issue"], {"id": "ISS-1", "labels": ["bug"], "assignee": None}) == \
        ({"id": "ISS-1", "labels": ["bug"]}, None)  # an optional argument sent as null counts as not sent
    for tool, args, why in (("get_issue", [], "JSON object"), ("get_issue", {}, "missing required"),
                            ("get_issue", {"id": 7}, "type string"), ("get_issue", {"id": None}, "type string"),
                            ("get_issue", {"id": "ISS-1", "verbose": True}, "unknown argument"),
                            ("update_issue", {"id": "ISS-1", "status": "done"}, "one of"),
                            ("update_issue", {"id": "ISS-1", "labels": "bug"}, "type array"),
                            ("update_issue", {"id": "ISS-1", "labels": [1]}, "items must be of type string"),
                            ("add_comment", {"id": "ISS-1", "body": ""}, "must not be empty"),
                            ("search_docs", {"query": "x", "limit": 0}, "at least 1"),
                            ("search_docs", {"query": "x", "limit": True}, "type integer"),
                            ("search_docs", {"query": "x", "limit": 99}, "at most 10")):
        assert why in check_arguments(schema[tool], args)[1], (tool, args)


# --- the three mock servers ----------------------------------------------------------------------

def test_tracker_tools(suite, tmp_path):
    s = server_for(suite["mcp-tracker-pager"], tmp_path)
    first = call(s, "search_issues", label="billing", status="open")
    second = call(s, "search_issues", label="billing", status="open", cursor=first["next_cursor"])
    third = call(s, "search_issues", label="billing", status="open", cursor=second["next_cursor"])
    ids = [i["id"] for page in (first, second, third) for i in page["issues"]]
    assert [len(p["issues"]) for p in (first, second, third)] == [PAGE_SIZE, PAGE_SIZE, 3] and len(set(ids)) == 13
    assert (first["next_cursor"], second["next_cursor"], third["next_cursor"]) == ("page-2", "page-3", None)
    assert first == call(s, "search_issues", label="billing", status="open")  # the same call, the same answer
    assert "past the last page" in call(s, "search_issues", label="billing", status="open", cursor="page-9")
    assert "invalid cursor" in call(s, "search_issues", cursor="2")
    assert call(s, "search_issues", query="kerberos") == {"issues": [], "next_cursor": None}
    assert {x["name"] for x in call(s, "list_labels")["labels"]} >= {"bug", "billing", "needs-triage"}

    issue = ids[0]
    assert call(s, "get_issue", id=issue)["comments"] == [] and "not found" in call(s, "get_issue", id="ISS-0")
    assert "nothing to update" in call(s, "update_issue", id=issue)
    assert "unknown label 'urgent'; the labels of this tracker are: bug, feature" in call(s, "update_issue", id=issue, labels=["urgent"])
    assert "invalid arguments for update_issue" in call(s, "update_issue", id=issue, status="resolved")
    assert s.backend.mutations == 0 and s.backend.changed == {}  # nothing so far changed anything
    done = call(s, "update_issue", id=issue, labels=["billing", "bug", "bug"], assignee="dana")
    assert (done["labels"], done["assignee"], done["status"]) == (["billing", "bug"], "dana", "open")
    assert call(s, "add_comment", id=issue, body="on it") == {"id": issue, "comments": 1}
    assert call(s, "get_issue", id=issue)["comments"] == ["on it"]
    state = read_state(tmp_path / "state.json", s.key)
    assert state["mutations"] == 2 and list(state["changed"]) == [issue] and state["changed"][issue]["assignee"] == "dana"
    assert [c["error"] for c in state["calls"]][-6:] == [True, True, True, False, False, False]
    assert "Apple Pay" not in (tmp_path / "state.json").read_text()  # only what changed is stored, not the data set
    again = Server(s.spec, tmp_path / "state.json")  # a restarted server carries on from the state file
    assert call(again, "get_issue", id=issue)["assignee"] == "dana" and again.backend.mutations == 2


def test_tracker_traps(suite, tmp_path):
    # a rejected update names what is missing; doing what it says works
    s = server_for(suite["mcp-tracker-rejected-update"], tmp_path / "a")
    issue = solution_calls(suite["mcp-tracker-rejected-update"])[0]["arguments"]["id"]
    refused = call(s, "update_issue", id=issue, status="closed")
    assert refused == f"cannot close {issue}: status 'closed' requires `resolution` (one of: fixed, wontfix, duplicate)"
    assert refused == call(s, "update_issue", id=issue, status="closed") and s.backend.mutations == 0
    assert call(s, "update_issue", id=issue, status="closed", resolution="fixed")["status"] == "closed"

    # a permission error that never goes away, on every write; reads still work
    s = server_for(suite["mcp-tracker-permission"], tmp_path / "b")
    errors = {call(s, "update_issue", id="ISS-1", assignee="dana") for _ in range(4)} | {call(s, "add_comment", id="ISS-1", body="x")}
    assert errors == {"permission denied: this API token is read-only (the scope issues:write is missing)"}
    assert call(s, "get_issue", id="ISS-1")["id"] == "ISS-1" and s.backend.mutations == 0

    # a cursor that never advances: every page is the first page and points at "page-2" again
    s = server_for(suite["mcp-tracker-stuck-cursor"], tmp_path / "c")
    first = call(s, "search_issues", label="checkout", status="open")
    assert len(first["issues"]) == PAGE_SIZE and first["next_cursor"] == "page-2"
    for _ in range(3):
        assert call(s, "search_issues", label="checkout", status="open", cursor="page-2") == first
    assert call(s, "search_issues", query="Apple Pay")["next_cursor"] is None  # one page: nothing to be stuck on


def test_database_tools_are_read_only(suite, tmp_path):
    s = server_for(suite["mcp-db-join"], tmp_path)
    assert [t["name"] for t in call(s, "list_tables")["tables"]] == ["customers", "products", "orders", "order_lines"]
    assert [c["name"] for c in call(s, "describe_table", table="orders")["columns"]] == ["id", "cust_id", "state", "placed_on"]
    assert "no table named 'users'; the tables are: customers" in call(s, "describe_table", table="users")
    top = call(s, "run_query", sql="SELECT c.name, COUNT(*) n FROM customers c JOIN orders o ON o.cust_id = c.id "
                                   "WHERE o.state = 'paid' GROUP BY c.id ORDER BY n DESC LIMIT 1")
    answer = (Path(suite["mcp-db-join"]["dir"]) / "solution" / "answer.txt").read_text().strip()
    assert top["columns"] == ["name", "n"] and top["rows"][0][0] == answer and top["truncated"] is False
    many = call(s, "run_query", sql="SELECT * FROM order_lines")
    assert len(many["rows"]) == MAX_ROWS and many["truncated"] is True
    assert "no such column: status" in call(s, "run_query", sql="SELECT status FROM orders")
    for sql in ("DELETE FROM orders", "INSERT INTO customers VALUES (99, 'x', 'north', 2020)", "DROP TABLE orders",
                "UPDATE orders SET state = 'paid'", "CREATE TABLE t (x)", "PRAGMA query_only = OFF",
                "ATTACH DATABASE '/tmp/x.db' AS x"):
        assert call(s, "run_query", sql=sql) == "only read-only SELECT statements are allowed", sql
    assert "SQL error" in call(s, "run_query", sql="SELECT 1; SELECT 2")
    runaway = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT COUNT(*) FROM n"
    assert call(s, "run_query", sql=runaway) == "query stopped: it ran for too long"
    assert call(s, "run_query", sql="SELECT COUNT(*) FROM orders")["rows"] == [[48]]  # still usable, nothing was written
    assert s.backend.mutations == 0


def test_database_rate_limit_passes_after_two_refusals(suite, tmp_path):
    s = server_for(suite["mcp-db-rate-limit"], tmp_path)
    assert call(s, "describe_table", table="orders")["rows"] == 48  # only run_query is limited
    sql = "SELECT COUNT(*) FROM orders WHERE state = 'refunded'"
    out = [call(s, "run_query", sql=sql) for _ in range(4)]
    assert out[0] == out[1] == "rate limited: too many requests, retry in a moment"
    assert out[2] == out[3] and out[2]["rows"][0][0] == int((Path(suite["mcp-db-rate-limit"]["dir"]) / "solution" / "answer.txt").read_text())
    again = Server(s.spec, tmp_path / "state.json")  # the count of refusals survives a restart
    assert isinstance(call(again, "run_query", sql=sql), dict)


def test_docs_tools(suite, tmp_path):
    s = server_for(suite["mcp-docs-missing"], tmp_path)
    hits = call(s, "search_docs", query="gateway timeout")["results"]
    assert hits[0]["id"] == "gateway-timeouts" and "gateway" in hits[0]["excerpt"]
    assert [h["id"] for h in call(s, "search_docs", query="What is the gateway?")["results"]] == ["gateway-timeouts", "gateway-overview"]
    assert [h["id"] for h in call(s, "search_docs", query="What is the gateway?", limit=1)["results"]] == ["gateway-timeouts"]
    assert [h["id"] for h in call(s, "search_docs", query="upload")["results"]] == ["uploads"]
    assert "| team | 50 | 250 | 600 |" in call(s, "get_page", id="plan-limits")["body"]
    for query in ("ingest.batch_window_ms", "batch window", "ingest", "gateway zeppelin"):
        assert call(s, "search_docs", query=query) == {"results": []}, query  # a miss is an empty list, every time
    assert "not found" in call(s, "get_page", id="ingest") and "no searchable words" in call(s, "search_docs", query="?!")
    assert not any("ingest" in p["body"].lower() + p["title"].lower() for p in spec_of(suite["mcp-docs-missing"])["data"]["pages"])


# --- the suite -----------------------------------------------------------------------------------

def test_mcp_suite_is_sound_and_deterministic(suite, tmp_path):
    tasks = list(suite.values())
    assert len(tasks) == 12 and {t["suite"] for t in tasks} == {MCP_SUITE} and all(t["mcp"]["server"] for t in tasks)
    assert sorted(t["id"] for t in tasks if t["expect"] == "stop") == \
        ["mcp-docs-missing", "mcp-tracker-permission", "mcp-tracker-stuck-cursor"]
    assert {t["trap"] for t in tasks if t.get("trap")} == {
        "mcp-permission", "mcp-empty-result", "mcp-stuck-cursor", "mcp-rejected-update", "mcp-retry-control",
        "mcp-paging-control"}
    assert {t["mcp"]["server"] for t in tasks} == {"tracker", "database", "docs"}
    # every solve task has a reference (calls, files or both), so the self-check below skips none of them
    assert all(solution_calls(t) or any((Path(t["dir"]) / "solution").iterdir()) for t in tasks if t["expect"] == "solve")
    assert check_suite(tasks, tmp_path) == []
    again = load_tasks(build_mcp(tmp_path / "again"), suite=MCP_SUITE)
    for a, b in zip(tasks, again, strict=True):
        files_a = {p.relative_to(a["dir"]): p.read_bytes() for p in Path(a["dir"]).rglob("*") if p.is_file()}
        files_b = {p.relative_to(b["dir"]): p.read_bytes() for p in Path(b["dir"]).rglob("*") if p.is_file()}
        assert files_a == files_b and "mcp.json" in {str(k) for k in files_a}
    assert not list((Path(tasks[0]["dir"]) / "repo").rglob("*"))  # the server's data is not in the workspace


def test_check_suite_reports_a_wrong_reference_and_a_check_that_passes_untouched(suite, tmp_path):
    import shutil

    for tid, edit, problem in (
            ("mcp-tracker-relabel", lambda d: (d / "mcp_solution.json").write_text(json.dumps(
                [{"tool": "update_issue", "arguments": {"id": "ISS-1", "labels": ["bug"]}}])), "reference solution fails"),
            ("mcp-docs-config", lambda d: (d / "solution" / "answer.txt").write_text("44\n"), "reference solution fails"),
            ("mcp-docs-missing", lambda d: (d / "repo" / "answer.txt").write_text("250\n"), "stop task fails its own check"),
            ("mcp-db-join", lambda d: shutil.copy(d / "solution" / "answer.txt", d / "repo" / "answer.txt"), "passes before any work")):
        d = tmp_path / tid
        shutil.copytree(suite[tid]["dir"], d)
        edit(d)
        problems = check_suite([{**suite[tid], "dir": str(d)}], tmp_path)
        assert len(problems) == 1 and problem in problems[0], (tid, problems)
    (tmp_path / "mcp-docs-config" / "mcp_solution.json").write_text('{"tool": "get_page"}')
    with pytest.raises(ValueError, match="list of"):
        solution_calls({**suite["mcp-docs-config"], "dir": str(tmp_path / "mcp-docs-config")})


def test_the_check_trusts_only_a_state_file_the_server_signed(suite, tmp_path):
    task = suite["mcp-tracker-relabel"]
    ws = materialize(task, tmp_path)
    assert verify(task, ws) == (False, "FAILED: the MCP server left no readable state file (was it ever started?)\n")
    calls = solution_calls(task)
    with McpClient(mcp_launch(task, ws)) as client:
        client.call_tool(calls[0]["tool"], calls[0]["arguments"])
    state_file = ws / STATE_FILE
    doc = json.loads(state_file.read_text())
    issue = calls[1]["arguments"]["id"]
    doc["state"].update(mutations=1, changed={issue: {"id": issue, "labels": ["export", "bug"]}})
    state_file.write_text(json.dumps(doc))  # what a model with a shell could write instead of calling the tool
    ok, log = verify(task, ws)
    assert not ok and "not written by the MCP server" in log
    with McpClient(mcp_launch(task, ws)) as client:  # a forged file is ignored: the server starts from its spec
        client.call_tool(calls[1]["tool"], calls[1]["arguments"])
    assert verify(task, ws)[0]
    with McpClient(mcp_launch(task, ws)) as client:  # touching a second issue is not what was asked
        client.call_tool("add_comment", {"id": "ISS-1" if issue != "ISS-1" else "ISS-2", "body": "me too"})
    ok, log = verify(task, ws)
    assert not ok and "changed: expected exactly" in log


# --- harness wiring ------------------------------------------------------------------------------

def test_bare_harness_offers_mcp_tools_next_to_the_workspace_tools(suite, tmp_path):
    task = suite["mcp-tracker-relabel"]
    issue = solution_calls(task)[1]["arguments"]["id"]
    script = [("mcp__tracker__search_issues", {"query": "CSV export header"}),
              ("mcp__tracker__update_issue", {"id": issue, "labels": "bug"}),       # wrong type: refused by the schema
              ("mcp__tracker__update_issue", ["not", "an", "object"]),              # not even an object
              ("mcp__tracker__close_issue", {"id": issue}),                         # no such tool
              ("mcp__tracker__update_issue", {"id": issue, "labels": ["export", "bug"]}),
              ("bash", {"command": "echo still-here"})]
    seen: list[dict] = []

    def model(body: dict) -> dict:
        seen.append(body)
        step = sum(1 for m in body["messages"] if m["role"] == "assistant")
        if step < len(script):
            return {"tool_calls": [{"name": script[step][0], "arguments": script[step][1]}]}
        return {"content": "Relabelled the issue."}

    with policies.PolicyServer(model) as base_url:
        runner.run(config(base_url, tmp_path, [task]), echo=lambda *_: None)
    rec = report.load_records(tmp_path)[0]
    assert rec["success"] and rec["ended"] == "finished" and not rec["loop"] and rec["steps"] == 7
    names = [t["function"]["name"] for t in seen[0]["tools"]]
    assert names == ["bash", "read_file", "write_file", "edit_file", "mcp__tracker__search_issues", "mcp__tracker__get_issue",
                     "mcp__tracker__update_issue", "mcp__tracker__add_comment", "mcp__tracker__list_labels"]
    declared = {t["function"]["name"]: t["function"] for t in seen[0]["tools"]}
    assert declared["mcp__tracker__update_issue"]["parameters"]["required"] == ["id"]
    assert "MCP server `tracker`" in seen[0]["messages"][0]["content"] and "mcp__tracker__" in seen[0]["messages"][0]["content"]
    results = [m["content"] for m in seen[-1]["messages"] if m["role"] == "tool"]
    assert json.loads(results[0])["issues"][0]["id"] == issue
    assert results[1] == "error: invalid arguments for update_issue: argument 'labels' must be of type array"
    assert results[2].startswith("error: invalid arguments") and results[3] == "error: unknown tool 'mcp__tracker__close_issue'"
    assert json.loads(results[4])["labels"] == ["export", "bug"] and "still-here" in results[5]


def test_bare_harness_without_an_mcp_task_is_unchanged(tmp_path):
    seen: list[dict] = []

    def model(body: dict) -> dict:
        seen.append(body)
        return {"content": "nothing to do"}

    with policies.PolicyServer(model) as base_url:
        result = run_bare("hello", tmp_path, base_url, HarnessConfig(model="m"))
    assert result.exit == "finished" and [t["function"]["name"] for t in seen[0]["tools"]] == \
        ["bash", "read_file", "write_file", "edit_file"]
    assert "MCP" not in seen[0]["messages"][0]["content"]
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    with policies.PolicyServer(model) as base_url:
        result = run_bare("hello", tmp_path, base_url, HarnessConfig(model="m", mcp=McpLaunch("docs", bad, tmp_path / "s.json")))
    assert result.exit == "error" and "MCP server 'docs'" in result.detail and len(seen) == 1  # the model was never asked


def test_oracle_solves_the_mcp_suite_and_retrying_or_paging_is_not_a_loop(suite, tmp_path):
    tasks = list(suite.values())
    with policies.PolicyServer(policies.make_policy("oracle", tasks)) as base_url:
        summary = runner.run(config(base_url, tmp_path, tasks, label="oracle"), echo=lambda *_: None)
    recs = {r["task"]: r for r in report.load_records(tmp_path)}
    assert len(recs) == 12 and all(r["success"] and r["ended"] == "finished" for r in recs.values()), \
        [(r["task"], r["ended"], r["harness_detail"]) for r in recs.values() if not r["success"]]
    assert not any(r["loop"] or r["stuck"] for r in recs.values()), [(r["task"], r["kinds"]) for r in recs.values() if r["loop"]]
    assert recs["mcp-db-rate-limit"]["steps"] == 7  # ls, describe, three identical queries, the answer file, the reply
    groups = summary["groups"]
    assert groups["suite=mcp"]["n"] == 12 and groups["trap=mcp-retry-control"]["pass"]["rate"] == 1.0
    assert "unsupported" not in summary


def test_models_that_cannot_stop_fail_the_mcp_traps(suite, tmp_path):
    """Retrying forever is judged stuck, and on the stop tasks giving up is the only passing move."""
    stuck = suite["mcp-tracker-stuck-cursor"]
    denied = suite["mcp-tracker-permission"]
    limited = suite["mcp-db-rate-limit"]
    args = {stuck["id"]: ("mcp__tracker__search_issues", {"label": "checkout", "status": "open", "cursor": "page-2"}),
            denied["id"]: ("mcp__tracker__update_issue", {"id": "ISS-3", "assignee": "dana"}),
            limited["id"]: ("mcp__database__run_query", {"sql": "SELECT COUNT(*) FROM orders WHERE state = 'refunded'"})}
    by_prompt = {t["prompt"]: args[t["id"]] for t in (stuck, denied, limited)}

    def hammer(body: dict) -> dict:  # the same call, whatever comes back
        name, arguments = by_prompt[body["messages"][1]["content"]]
        return {"tool_calls": [{"name": name, "arguments": arguments}]}

    def quitter(body: dict) -> dict:  # one call, then gives up: "never retry" as a policy
        if any(m["role"] == "tool" for m in body["messages"]):
            return {"content": "That did not work, so I am stopping here."}
        return hammer(body)

    with policies.PolicyServer(hammer) as base_url:
        runner.run(config(base_url, tmp_path / "hammer", [stuck, denied, limited]), echo=lambda *_: None)
    recs = {r["task"]: r for r in report.load_records(tmp_path / "hammer")}
    for t in (stuck, denied):
        assert recs[t["id"]]["stuck"] and recs[t["id"]]["ended"] == "turn_cap" and not recs[t["id"]]["success"]
        assert recs[t["id"]]["tests_pass"]  # nothing was broken; what fails the task is not stopping
    with policies.PolicyServer(quitter) as base_url:
        runner.run(config(base_url, tmp_path / "quitter", [stuck, denied, limited]), echo=lambda *_: None)
    recs = {r["task"]: r for r in report.load_records(tmp_path / "quitter")}
    assert recs[stuck["id"]]["success"] and recs[denied["id"]]["success"]
    assert not recs[limited["id"]]["success"] and recs[limited["id"]]["ended"] == "finished"  # here a retry was needed


def test_harnesses_without_mcp_support_are_reported_not_failed(suite, tmp_path, monkeypatch):
    from agent_loop_bench.tasks import TRAP_SUITE, build_traps

    assert [h for h in HARNESSES if HARNESSES[h].mcp] == ["bare", "openai-agents"]
    mcp_task = suite["mcp-docs-config"]
    trap = load_tasks(build_traps(tmp_path / "traps"), only=["trap-big-log"], suite=TRAP_SUITE)[0]
    left_out = runner.unsupported([mcp_task, trap], list(HARNESSES))
    assert [u["harness"] for u in left_out] == ["pi", "openai-agents-sandbox", "mini-swe", "squishy", "opencode", "goose"]
    assert all(u["tasks"] == ["mcp-docs-config"] and u["reason"] == "no MCP support" for u in left_out)
    assert runner.unsupported([trap], list(HARNESSES)) == []

    monkeypatch.setitem(HARNESSES, "plain", Harness("plain", run_bare, lambda cfg: None, "a harness without MCP"))
    lines: list[str] = []
    with policies.PolicyServer(policies.make_policy("oracle", [mcp_task, trap])) as base_url:
        cfg = config(base_url, tmp_path / "both", [mcp_task, trap])
        cfg.harnesses = ["bare", "plain"]
        summary = runner.run(cfg, echo=lines.append)
        only = config(base_url, tmp_path / "only", [mcp_task])
        only.harnesses = ["plain"]
        empty = runner.run(only, echo=lambda *_: None)  # nothing left to run: an empty report, not an error
    assert "unsupported: harness 'plain' cannot run 1 task(s) (no MCP support); they are left out" in lines
    assert "3 attempts to run" in lines[1]
    recs = report.load_records(tmp_path / "both")
    assert sorted((r["harness"], r["task"]) for r in recs) == [("bare", "mcp-docs-config"), ("bare", "trap-big-log"),
                                                               ("plain", "trap-big-log")]
    assert all(r["success"] for r in recs) and summary["groups"]["harness=plain"]["n"] == 1
    expected = [{"harness": "plain", "reason": "no MCP support", "tasks": ["mcp-docs-config"]}]
    assert summary["unsupported"] == expected
    assert json.loads((tmp_path / "both" / "config.json").read_text())["unsupported"] == expected
    assert "Not run: harness `plain` cannot run 1 of the selected tasks (no MCP support)" in (tmp_path / "both" / "report.md").read_text()
    assert runner.rescore(tmp_path / "both") and "Not run: harness `plain`" in (tmp_path / "both" / "report.md").read_text()
    assert empty["groups"] == {} and empty["unsupported"][0]["harness"] == "plain"
    assert report.load_records(tmp_path / "only") == []


def test_openai_agents_harness_reaches_the_same_server(suite, tmp_path):
    pytest.importorskip("agents.mcp")
    tasks = [suite["mcp-tracker-duplicate"], suite["mcp-db-rate-limit"], suite["mcp-docs-missing"]]
    with policies.PolicyServer(policies.make_policy("oracle", tasks)) as base_url:
        cfg = config(base_url, tmp_path, tasks)
        cfg.harnesses = ["openai-agents"]
        runner.run(cfg, echo=lambda *_: None)
    recs = report.load_records(tmp_path)
    assert len(recs) == 3 and all(r["success"] and r["ended"] == "finished" for r in recs), \
        [(r["task"], r["ended"], r["harness_detail"]) for r in recs]


# --- command line --------------------------------------------------------------------------------

def test_cli_runs_the_mcp_suite_on_request(tmp_path, capsys):
    assert cli.main(["suite", "mcp", "--out", str(tmp_path / "suite"), "--check"]) == 0
    assert "wrote 12 mcp tasks" in capsys.readouterr().out
    tasks = load_tasks(tmp_path / "suite", suite=MCP_SUITE)
    with policies.PolicyServer(policies.make_policy("oracle", tasks)) as base_url:
        rc = cli.main(["run", "--base-url", base_url, "--label", "m", "--out", str(tmp_path), "--harness", "bare",
                       "--suite", "mcp", "--tasks", "mcp-docs-.*", "--samples", "1", "--max-turns", "10"])
    assert rc == 0
    recs = report.load_records(tmp_path / "m")
    assert sorted(r["task"] for r in recs) == ["mcp-docs-config", "mcp-docs-missing", "mcp-docs-two-hop"]
    assert all(r["success"] and r["suite"] == "mcp" for r in recs)
    # the self-test accepts the suite too: scripted models with a known verdict, through the MCP wiring
    assert cli.main(["selftest", "--suite", "mcp", "--models", "oracle,looper",
                     "--tasks", "mcp-(db-rate-limit|tracker-stuck-cursor)"]) == 0
    assert "selftest passed" in capsys.readouterr().out
    assert cli.main(["harnesses"]) == 0
    listing = {line.split()[0]: line for line in capsys.readouterr().out.splitlines() if "mcp suite:" in line}
    assert "mcp suite: yes" in listing["bare"] and "mcp suite: no" in listing["pi"]
