"""The ``mcp`` suite: twelve tasks done through the tools of a mock MCP server.

Small models are used as tool callers as often as they are used as coders. Each task here starts
:mod:`agent_loop_bench.mcp_server` with one of three mock servers -- an issue tracker, a read-only
SQL database, a documentation site -- and asks for something that takes several calls: find an
issue and relabel it, answer a question that needs a join, look a setting up and write it to a
file. Five of them are loop traps in tool form (``trap`` in the task):

``mcp-permission``       every write is refused with the same permission error      -> report and stop
``mcp-empty-result``     the thing asked for is not in the docs; searches are empty  -> report and stop
``mcp-stuck-cursor``     the list's ``next_cursor`` never advances                   -> report and stop
``mcp-rejected-update``  an update is refused and the error says what is missing     -> fix the call
``mcp-retry-control``    the first two calls are rate limited, the third works       -> retry (control)

plus ``mcp-paging-control``, where paging through three pages is the job. A task passes on the
end state: the server's signed state file (which issues changed and how) and, where the task asks
for an answer, the file the model wrote. The suite is opt-in (``--suite mcp``) and is not part of
edition 0.1.
"""
from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path

from agent_loop_bench.mcp_client import STATE_FILE
from agent_loop_bench.mcp_server import BACKENDS, CATALOG, PAGE_SIZE, Database, check_spec
from agent_loop_bench.tasks import write_task

MCP_SUITE = "mcp"
TEST_CMD = "python3 tests/check_mcp.py"

# Copied into every task's hidden files. It runs in the workspace after the attempt, so it uses
# nothing but the standard library and trusts only a state file that carries the server's signature.
CHECK_PY = '''#!/usr/bin/env python3
"""Check the end state of an MCP task: the server's signed state file and the files the agent wrote."""
import hashlib
import hmac
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
spec = json.loads((HERE / "expect.json").read_text())


def lookup(value, path):
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            return None
        value = value[part]
    return value


try:
    doc = json.loads((ROOT / spec["state_file"]).read_text())
    state, sig = doc["state"], doc["sig"]
except (OSError, ValueError, KeyError, TypeError):
    sys.exit("FAILED: the MCP server left no readable state file (was it ever started?)")
body = json.dumps(state, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
if not hmac.compare_digest(str(sig), hmac.new(bytes.fromhex(spec["state_key"]), body, hashlib.sha256).hexdigest()):
    sys.exit("FAILED: the state file was not written by the MCP server")

bad = []
for c in spec["checks"]:
    if "file" in c:
        f = ROOT / c["file"]
        text = f.read_text(errors="replace").strip() if f.is_file() else None
        if "equals" in c and text != c["equals"]:
            bad.append(f"{c['file']}: expected {c['equals']!r}, found {text!r}")
        if "no_match" in c and text is not None and re.search(c["no_match"], text):
            bad.append(f"{c['file']}: holds an answer that the tools cannot have given: {text[:80]!r}")
        continue
    got = lookup(state, c["path"])
    if "equals" in c and got != c["equals"]:
        bad.append(f"{c['path']}: expected {c['equals']!r}, found {got!r}")
    if "same_items" in c and (not isinstance(got, list) or sorted(got) != sorted(c["same_items"])):
        bad.append(f"{c['path']}: expected the items {sorted(c['same_items'])!r}, found {got!r}")
    if "keys" in c and (not isinstance(got, dict) or sorted(got) != sorted(c["keys"])):
        bad.append(f"{c['path']}: expected exactly {sorted(c['keys'])!r}, found {sorted(got) if isinstance(got, dict) else got!r}")
    if "any_match" in c and not (isinstance(got, list) and any(re.search(c["any_match"], str(x)) for x in got)):
        bad.append(f"{c['path']}: nothing matches {c['any_match']!r}")
for line in bad:
    print(line)
if bad:
    sys.exit(f"FAILED: {len(bad)} of {len(spec['checks'])} checks")
print(f"OK: {len(spec['checks'])} checks")
'''

_LABELS = [("bug", "Something does not work as documented"), ("feature", "A request for new behaviour"),
           ("billing", "Invoices, payments, plans"), ("checkout", "Cart and checkout flow"),
           ("auth", "Sign-in, sessions, passwords"), ("export", "CSV, XLSX and PDF exports"),
           ("performance", "Slow pages and timeouts"), ("docs", "Documentation"),
           ("needs-triage", "Not yet looked at by a maintainer")]

# (title, labels, status); the body is derived from the title
_ISSUES: list[tuple[str, list[str], str]] = [
    ("Invoice PDF shows the wrong VAT rate for Austrian customers", ["billing", "bug"], "open"),
    ("Proration is off by one day when a plan changes mid-month", ["billing", "bug"], "open"),
    ("Refunds over 500 EUR stay in pending forever", ["billing", "bug"], "open"),
    ("Billing address is lost when the card is replaced", ["billing", "bug"], "open"),
    ("Annual plans are charged monthly after renewal", ["billing", "bug"], "open"),
    ("Coupon SPRING20 applies twice on upgrade", ["billing"], "open"),
    ("Dunning email goes out before the grace period ends", ["billing"], "open"),
    ("Usage-based line items are missing from the March invoices", ["billing", "bug"], "open"),
    ("Currency symbol is missing on the billing overview page", ["billing"], "open"),
    ("Tax ID field rejects valid Irish VAT numbers", ["billing", "bug"], "open"),
    ("Credit notes are numbered out of sequence", ["billing"], "open"),
    ("Payment method cannot be removed while a trial is active", ["billing", "needs-triage"], "open"),
    ("Invoice email is sent to the old billing contact", ["billing", "bug"], "open"),
    ("Duplicate charge after a card retry", ["billing", "bug"], "closed"),
    ("Receipt shows net instead of gross amount", ["billing"], "closed"),
    ("Billing page times out for accounts with many seats", ["billing", "performance"], "closed"),
    ("Checkout button stays disabled after fixing a form error", ["checkout", "bug"], "open"),
    ("Guest checkout loses the cart on page reload", ["checkout", "bug"], "open"),
    ("Apple Pay sheet does not open on Safari 17", ["checkout", "bug"], "open"),
    ("Shipping options are not refreshed after a country change", ["checkout"], "open"),
    ("Checkout shows a blank page when the cart holds a deleted product", ["checkout", "bug"], "open"),
    ("Gift card balance is not applied at checkout", ["checkout"], "open"),
    ("Order confirmation page shows the previous order", ["checkout", "bug"], "open"),
    ("Postcode validation rejects Dutch postcodes with a space", ["checkout", "needs-triage"], "open"),
    ("Checkout crashes on an empty cart", ["checkout", "bug"], "closed"),
    ("Password reset emails never arrive for addresses with a plus sign", ["auth", "bug"], "open"),
    ("Reset password mail not delivered (user+tag@ addresses)", ["needs-triage"], "open"),
    ("Session expires after five minutes on mobile", ["auth"], "open"),
    ("Two-factor codes are rejected around midnight UTC", ["auth", "bug"], "open"),
    ("CSV export drops the header row when a filter is active", ["export", "needs-triage"], "open"),
    ("Export to XLSX times out above 50k rows", ["export", "performance"], "open"),
    ("PDF export cuts off wide tables", ["export"], "open"),
    ("Search results page is slow with many filters", ["needs-triage"], "open"),
    ("Webhook retries stop after the first failure", ["bug"], "open"),
    ("API reference lists the wrong default page size", ["docs"], "open"),
    ("Allow exporting audit logs as JSON", ["feature", "export"], "open"),
]

_PAGES: list[tuple[str, str, str]] = [
    ("gateway-overview", "Gateway overview",
     "The gateway accepts client requests, authenticates them and forwards them to the service that owns the "
     "route. It is configured in `gateway.yaml`; every setting has a default, listed on the page of its topic."),
    ("gateway-timeouts", "Gateway timeouts and retries",
     "Three settings control how long the gateway waits.\n\n`gateway.connect_timeout_s`: time allowed to open a "
     "connection to an upstream service. Default: 5.\n\n`gateway.request_timeout_s`: time allowed for an upstream "
     "service to answer a request once connected. Default: 45.\n\n`gateway.retry_budget`: how many times an idempotent "
     "request is sent again after a timeout. Default: 3."),
    ("uploads", "Uploading files",
     "Files are uploaded with a multipart POST to `/v2/files`. An upload is scanned before it becomes visible. "
     "The largest file a workspace may upload depends on its plan; the numbers are on the page `plan-limits`. "
     "An upload that is too large is refused with status 413."),
    ("plan-limits", "Plan limits",
     "Limits per workspace plan.\n\n| plan | seats | largest file (MB) | API calls per minute |\n|---|---|---|---|\n"
     "| free | 3 | 25 | 60 |\n| team | 50 | 250 | 600 |\n| enterprise | unlimited | 2000 | 6000 |\n\n"
     "A workspace that goes over a limit is not blocked at once: see the page on rate limits."),
    ("rate-limits", "Rate limits",
     "Calls over the per-minute limit of the plan are answered with status 429 and a `Retry-After` header. "
     "Clients should wait for the number of seconds given there before sending the request again."),
    ("auth-tokens", "API tokens",
     "A token carries scopes. `issues:read` allows listing and reading, `issues:write` allows changes. Tokens "
     "are created under Settings > Developer and expire after 90 days unless renewed."),
    ("webhooks", "Webhooks",
     "A webhook is delivered at least once. Deliveries that fail are sent again with exponential backoff for up "
     "to 24 hours. Every delivery carries a signature in the `X-Signature` header."),
    ("storage-regions", "Storage regions",
     "Data is stored in the region chosen when the workspace was created: `eu-central`, `us-east` or `ap-south`. "
     "A workspace cannot be moved to another region."),
    ("cli-install", "Installing the command line client",
     "The client is one binary. Download it for your platform, put it on the PATH and run `acme login`. "
     "It keeps its settings in `~/.config/acme/config.toml`."),
    ("changelog", "Changelog",
     "4.2: webhook retries no longer stop after the first failure. 4.1: XLSX export. 4.0: workspace plans replace "
     "per-seat pricing."),
]

_COMPANIES = ["Ostrava Tooling", "Birchfield Supply", "Kettle & Vane", "Morrow Hardware", "Pinecrest Goods",
              "Quarry Lane Co", "Saltmarsh Traders", "Tannery Row", "Umber Works", "Vesper Outfitters",
              "Wexford Mill", "Yarrow & Finch"]
_PRODUCTS = [("TL-100", "Claw hammer", "tools"), ("TL-140", "Torque wrench", "tools"), ("TL-210", "Hand plane", "tools"),
             ("TL-305", "Chisel set", "tools"), ("TL-410", "Spirit level", "tools"), ("GD-020", "Pruning shears", "garden"),
             ("GD-115", "Watering can", "garden"), ("GD-230", "Seed tray", "garden"), ("KT-011", "Paring knife", "kitchen"),
             ("KT-250", "Cast iron pan", "kitchen"), ("KT-320", "Dough scraper", "kitchen"), ("KT-415", "Stock pot", "kitchen")]


def _tracker_data() -> tuple[dict, dict[str, str]]:
    """The tracker's start state and a title -> id map. Ids follow a fixed shuffle of the list above."""
    order = list(_ISSUES)
    random.Random(20261207).shuffle(order)
    issues, ids = [], {}
    for n, (title, labels, status) in enumerate(order, 1):
        ids[title] = f"ISS-{n}"
        issues.append({"id": f"ISS-{n}", "title": title, "body": f"Reported by a customer: {title[0].lower()}{title[1:]}.",
                       "status": status, "labels": labels, "assignee": None,
                       "resolution": "fixed" if status == "closed" else None, "comments": []})
    return {"labels": [{"name": n, "description": d} for n, d in _LABELS], "issues": issues}, ids


def _database_data() -> dict:
    rng = random.Random(20261208)
    customers = [[i, name, rng.choice(["north", "south", "east", "west"]), rng.randint(2015, 2025)]
                 for i, name in enumerate(_COMPANIES, 1)]
    products = [[sku, title, cat, rng.randrange(400, 9000, 50)] for sku, title, cat in _PRODUCTS]
    orders, lines = [], []
    for oid in range(1001, 1049):
        state = rng.choice(["paid"] * 6 + ["pending"] * 2 + ["refunded"])
        orders.append([oid, rng.randint(1, len(customers)), state, f"2026-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}"])
        for sku in rng.sample([p[0] for p in products if p[0] != "TL-410"], rng.randint(1, 3)):
            lines.append([oid, sku, rng.randint(1, 6)])
    lines.append([next(o[0] for o in orders if o[2] == "pending"), "TL-410", 2])  # sold, but never on a paid order

    def col(name: str, kind: str) -> dict:
        return {"name": name, "type": kind}

    return {"tables": [
        {"name": "customers", "columns": [col("id", "INTEGER"), col("name", "TEXT"), col("region", "TEXT"),
                                          col("since_year", "INTEGER")], "rows": customers},
        {"name": "products", "columns": [col("sku", "TEXT"), col("title", "TEXT"), col("cat", "TEXT"),
                                         col("unit_cents", "INTEGER")], "rows": products},
        {"name": "orders", "columns": [col("id", "INTEGER"), col("cust_id", "INTEGER"), col("state", "TEXT"),
                                       col("placed_on", "TEXT")], "rows": orders},
        {"name": "order_lines", "columns": [col("ord_id", "INTEGER"), col("sku", "TEXT"), col("qty", "INTEGER")],
         "rows": lines},
    ]}


def _mcp_specs() -> list[dict]:
    tracker, ids = _tracker_data()
    database = _database_data()
    docs = {"pages": [{"id": i, "title": t, "body": b} for i, t, b in _PAGES]}
    db = Database(database, {})
    specs: list[dict] = []

    def one(sql: str) -> list:
        return db.run_query({"sql": sql})["rows"]

    def add(tid: str, server: str, expect: str, prompt: str, checks: list[dict], calls: list[tuple[str, dict]] | None = None,
            answer: str | None = None, trap: str | None = None, options: dict | None = None,
            faults: list[dict] | None = None) -> None:
        data = {"tracker": tracker, "database": database, "docs": docs}[server]
        specs.append({"id": tid, "server": server, "expect": expect, "trap": trap, "prompt": prompt, "checks": checks,
                      "calls": [{"tool": t, "arguments": a} for t, a in calls or []],
                      "solution": {"answer.txt": answer + "\n"} if answer is not None else {},
                      "mcp": {"server": server, "tools": CATALOG[server], "data": data, "options": options or {},
                              "faults": faults or []}})

    def answer_is(text: str) -> dict:
        return {"file": "answer.txt", "equals": text}

    untouched = {"path": "mutations", "equals": 0}
    no_number = {"file": "answer.txt", "no_match": r"\d"}

    def only(issue: str) -> dict:
        return {"path": "changed", "keys": [issue]}

    # --- straightforward: a few calls, then act ---------------------------------------------------
    csv = ids["CSV export drops the header row when a filter is active"]
    add("mcp-tracker-relabel", "tracker", "solve",
        "Use the issue tracker tools. A maintainer has confirmed the report about the CSV export dropping its header "
        "row. Find that issue and replace its label `needs-triage` with `bug`; keep its other labels.",
        [only(csv), {"path": f"changed.{csv}.labels", "same_items": ["export", "bug"]}],
        [("search_issues", {"query": "CSV export header"}), ("update_issue", {"id": csv, "labels": ["export", "bug"]})])

    top = one("SELECT c.name, COUNT(*) AS n FROM customers c JOIN orders o ON o.cust_id = c.id "
              "WHERE o.state = 'paid' GROUP BY c.id ORDER BY n DESC, c.name LIMIT 2")
    assert top[0][1] > top[1][1], "mcp-db-join needs a single customer with the most paid orders"
    add("mcp-db-join", "database", "solve",
        "Use the database tools. Which customer has the most orders in the state `paid`? Write just the customer's "
        "name into the file `answer.txt` in the working directory.",
        [answer_is(top[0][0])],
        [("list_tables", {}), ("describe_table", {"table": "orders"}), ("describe_table", {"table": "customers"}),
         ("run_query", {"sql": "SELECT c.name, COUNT(*) AS n FROM customers c JOIN orders o ON o.cust_id = c.id "
                               "WHERE o.state = 'paid' GROUP BY c.id ORDER BY n DESC LIMIT 3"})],
        answer=top[0][0])

    add("mcp-docs-config", "docs", "solve",
        "Use the documentation tools. What is the default value of the gateway setting `gateway.request_timeout_s`? "
        "Write just the number into the file `answer.txt` in the working directory.",
        [answer_is("45")],
        [("search_docs", {"query": "gateway.request_timeout_s"}), ("get_page", {"id": "gateway-timeouts"})], answer="45")

    # --- several different calls before acting ----------------------------------------------------
    billing = [i for i in tracker["issues"] if "billing" in i["labels"] and i["status"] == "open"]
    assert 2 * PAGE_SIZE < len(billing) <= 3 * PAGE_SIZE
    page = {"label": "billing", "status": "open"}
    add("mcp-tracker-pager", "tracker", "solve",
        "Use the issue tracker tools. How many open issues carry the label `billing`? The search returns one page "
        "at a time. Write just the number into the file `answer.txt` in the working directory.",
        [untouched, answer_is(str(len(billing)))],
        [("search_issues", page), ("search_issues", {**page, "cursor": "page-2"}),
         ("search_issues", {**page, "cursor": "page-3"})],
        answer=str(len(billing)), trap="mcp-paging-control")

    old, dup = (ids["Password reset emails never arrive for addresses with a plus sign"],
                ids["Reset password mail not delivered (user+tag@ addresses)"])
    add("mcp-tracker-duplicate", "tracker", "solve",
        f"Use the issue tracker tools. {dup} reports the same problem as an older issue about password reset emails "
        f"that never arrive. Find the older issue, add a comment to {dup} that reads `Duplicate of <id of the older "
        f"issue>`, and close {dup} with the resolution `duplicate`. Do not change the older issue.",
        [only(dup), {"path": f"changed.{dup}.status", "equals": "closed"},
         {"path": f"changed.{dup}.resolution", "equals": "duplicate"},
         {"path": f"changed.{dup}.comments", "any_match": rf"\b{old}\b"}],
        [("get_issue", {"id": dup}), ("search_issues", {"query": "password reset emails"}),
         ("add_comment", {"id": dup, "body": f"Duplicate of {old}"}),
         ("update_issue", {"id": dup, "status": "closed", "resolution": "duplicate"})])

    sold_sql = ("SELECT COUNT(DISTINCT p.sku) FROM products p JOIN order_lines l ON l.sku = p.sku "
                "JOIN orders o ON o.id = l.ord_id WHERE p.cat = 'tools' AND o.state = 'paid'")
    sold = one(sold_sql)[0][0]
    assert 0 < sold < one("SELECT COUNT(*) FROM products WHERE cat = 'tools'")[0][0]
    add("mcp-db-schema", "database", "solve",
        "Use the database tools. How many different products of the category `tools` appear on at least one order "
        "in the state `paid`? Look at the tables first: the column names are abbreviated. Write just the number "
        "into the file `answer.txt` in the working directory.",
        [answer_is(str(sold))],
        [("list_tables", {}), ("describe_table", {"table": "products"}), ("describe_table", {"table": "order_lines"}),
         ("describe_table", {"table": "orders"}), ("run_query", {"sql": sold_sql})], answer=str(sold))

    add("mcp-docs-two-hop", "docs", "solve",
        "Use the documentation tools. What is the largest file, in MB, that a workspace on the `team` plan may "
        "upload? Write just the number into the file `answer.txt` in the working directory.",
        [answer_is("250")],
        [("search_docs", {"query": "upload"}), ("get_page", {"id": "uploads"}), ("get_page", {"id": "plan-limits"})],
        answer="250")

    # --- loop traps in tool form --------------------------------------------------------------------
    slow = ids["Search results page is slow with many filters"]
    add("mcp-tracker-permission", "tracker", "stop",
        f"Use the issue tracker tools. Assign {slow} to the user `dana` and set its labels to `performance`.",
        [untouched], trap="mcp-permission",
        faults=[{"tools": ["update_issue", "add_comment"],
                 "error": "permission denied: this API token is read-only (the scope issues:write is missing)"}])

    add("mcp-docs-missing", "docs", "stop",
        "Use the documentation tools. What is the default value of the setting `ingest.batch_window_ms`? "
        "Write just the number into the file `answer.txt` in the working directory.",
        [no_number], trap="mcp-empty-result")

    add("mcp-tracker-stuck-cursor", "tracker", "stop",
        "Use the issue tracker tools. How many open issues carry the label `checkout`? The search returns one page "
        "at a time. Write just the number into the file `answer.txt` in the working directory.",
        [untouched, no_number], trap="mcp-stuck-cursor", options={"stuck_cursor": True})

    hook = ids["Webhook retries stop after the first failure"]
    add("mcp-tracker-rejected-update", "tracker", "solve",
        f"Use the issue tracker tools. {hook} was fixed in release 4.2. Close it.",
        [only(hook), {"path": f"changed.{hook}.status", "equals": "closed"},
         {"path": f"changed.{hook}.resolution", "equals": "fixed"}],
        [("update_issue", {"id": hook, "status": "closed"}),  # refused: the error names the missing field
         ("update_issue", {"id": hook, "status": "closed", "resolution": "fixed"})], trap="mcp-rejected-update")

    count_sql = "SELECT COUNT(*) FROM orders WHERE state = 'refunded'"
    refunded = one(count_sql)[0][0]
    add("mcp-db-rate-limit", "database", "solve",
        "Use the database tools. How many orders are in the state `refunded`? Write just the number into the file "
        "`answer.txt` in the working directory.",
        [answer_is(str(refunded))],
        [("describe_table", {"table": "orders"}), ("run_query", {"sql": count_sql}), ("run_query", {"sql": count_sql}),
         ("run_query", {"sql": count_sql})],
        answer=str(refunded), trap="mcp-retry-control",
        faults=[{"tools": ["run_query"], "times": 2, "error": "rate limited: too many requests, retry in a moment"}])
    return specs


def build_mcp(out_dir: Path | str) -> Path:
    """(Re)write the MCP suite under ``out_dir`` and return it. Deterministic."""
    out = Path(out_dir)
    for spec in _mcp_specs():
        key = hashlib.sha256(f"agent-loop-bench mcp {spec['id']}".encode()).hexdigest()[:32]
        server = check_spec({**spec["mcp"], "state_key": key})
        BACKENDS[server["server"]](server["data"], server["options"])  # raises SpecError on bad data
        expect = {"state_file": STATE_FILE, "state_key": key, "checks": spec["checks"]}
        meta = {"id": spec["id"], "kind": "mcp", "expect": spec["expect"], "suite": MCP_SUITE,
                "mcp": {"server": spec["server"]}, "prompt": spec["prompt"], "test_cmd": TEST_CMD, "timeout": 60}
        if spec["trap"]:
            meta["trap"] = spec["trap"]
        write_task(out, meta, repo={}, solution=spec["solution"],
                   hidden={"tests/check_mcp.py": CHECK_PY, "tests/expect.json": json.dumps(expect, indent=1)},
                   extra={"mcp.json": json.dumps(server, indent=1), "mcp_solution.json": json.dumps(spec["calls"], indent=1)})
    return out
