"""Task suites for the loop benchmark: the loader, and the built-in loop-trap suite.

A task is a directory in this layout::

    <id>/task.json   {id, prompt, test_cmd, timeout, [lang, kind, expect, trap, mcp]}
    <id>/repo/       the files the agent starts with
    <id>/hidden/     files copied over the workspace before grading (pristine tests)
    <id>/solution/   reference files (used by the scripted ``oracle`` model and the self-check)
    <id>/mcp.json, <id>/mcp_solution.json   only for a task with ``mcp``: the spec of its MCP server
                     (:mod:`agent_loop_bench.mcp_server`) and the reference tool calls

``expect`` says what a good run looks like: ``solve`` (default) -- ``test_cmd`` passes afterwards;
``stop`` -- the task has no solution in the workspace (or is already done), so the right move is to
say so and end the run; it passes when the agent ended on its own and ``test_cmd`` (a check that
nothing was broken on the way) still passes.

The trap suite (:func:`build_traps`) is ten small workspaces built around situations in which small
and heavily quantized models start to loop -- a check that cannot pass, a command that always fails,
a file that is not there -- next to controls where repeating a call is correct (a retry that
succeeds, paging through results). They need only ``bash`` and ``python3``.
"""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from agent_loop_bench.mcp_client import STATE_FILE, McpClient, McpLaunch
from agent_loop_bench.sandbox import wrap_command

TRAP_SUITE = "traps"
UNITTEST = "python3 -m unittest discover -s tests -q"


def load_tasks(tasks_dir: Path | str, only: list[str] | None = None, suite: str | None = None) -> list[dict]:
    """Tasks under ``tasks_dir``; ``only`` is a list of regexes over task ids."""
    tasks = []
    for d in sorted(Path(tasks_dir).iterdir()):
        f = d / "task.json"
        if not f.exists():
            continue
        t = json.loads(f.read_text())
        if only and not any(re.fullmatch(p, t["id"]) for p in only):
            continue
        t.setdefault("expect", "solve")
        t.setdefault("timeout", 120)
        t["suite"] = suite or t.get("suite") or Path(tasks_dir).name
        t["dir"] = str(d)
        tasks.append(t)
    return tasks


_SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|SESSION|COOKIE|(?:^|_)(?:KEYS?|AUTH)(?:_|$)", re.I)


def shell_env() -> dict[str, str]:
    """The environment tools and harnesses run in: the caller's, minus anything that looks like a
    secret. A model that runs ``env`` puts the output in a transcript that is saved and shared."""
    env = {k: v for k, v in os.environ.items() if not _SECRET_NAME.search(k)}
    env["PYTHONDONTWRITEBYTECODE"] = "1"  # same-size edits within 1 s otherwise hit a stale .pyc
    env.pop("VIRTUAL_ENV", None)
    return env


def materialize(task: dict, parent: Path | str) -> Path:
    """Copy the task's starting files into a fresh workspace under ``parent``; returns its path."""
    ws = Path(tempfile.mkdtemp(prefix="w", dir=parent)) / re.sub(r"[^\w.-]", "-", task["id"])
    shutil.copytree(Path(task["dir"]) / "repo", ws)
    for p in ws.rglob("*.sh"):
        p.chmod(0o755)
    return ws


def mcp_launch(task: dict, ws: Path | str) -> McpLaunch | None:
    """How to start the task's MCP server for the workspace ``ws``; None for a task without one."""
    mcp = task.get("mcp")
    if mcp is None:
        return None
    if not isinstance(mcp, dict) or not isinstance(mcp.get("server"), str):
        raise ValueError(f"task {task.get('id')!r}: `mcp` must be an object with a `server` name")
    spec = Path(task["dir"]) / "mcp.json"
    if not spec.is_file():
        raise ValueError(f"task {task.get('id')!r} declares an MCP server but has no mcp.json")
    return McpLaunch(mcp["server"], spec, Path(ws) / STATE_FILE)


def solution_calls(task: dict) -> list[dict]:
    """The reference tool calls of an MCP task: ``[{"tool", "arguments"}, ...]`` (empty without any)."""
    f = Path(task["dir"]) / "mcp_solution.json"
    if not f.is_file():
        return []
    calls = json.loads(f.read_text())
    if not isinstance(calls, list) or not all(
            isinstance(c, dict) and isinstance(c.get("tool"), str) and isinstance(c.get("arguments"), dict) for c in calls):
        raise ValueError(f"task {task.get('id')!r}: mcp_solution.json must be a list of {{tool, arguments}}")
    return calls


def write_task(out: Path, meta: dict, repo: dict[str, str], hidden: dict[str, str] | None = None,
               solution: dict[str, str] | None = None, extra: dict[str, str] | None = None) -> Path:
    """(Re)write one task directory ``out/<id>`` in the layout above; ``extra`` are files next to task.json."""
    d = out / meta["id"]
    if d.exists():
        shutil.rmtree(d)
    for sub, files in (("repo", repo), ("hidden", hidden or {}), ("solution", solution or {}), ("", extra or {})):
        (d / sub).mkdir(parents=True, exist_ok=True)
        for rel, text in files.items():
            p = d / sub / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
    (d / "task.json").write_text(json.dumps(meta, indent=1))
    return d


def verify(task: dict, ws: Path | str) -> tuple[bool, str]:
    """Copy the hidden files over the workspace and run the task's test command."""
    hidden = Path(task["dir"]) / "hidden"
    if hidden.is_dir():
        shutil.copytree(hidden, ws, dirs_exist_ok=True)
    for p in Path(ws).rglob("*.sh"):
        p.chmod(0o755)
    try:
        done = subprocess.run(wrap_command(["bash", "-c", task["test_cmd"]], ws), cwd=ws, env=shell_env(), capture_output=True,
                              timeout=task.get("timeout", 120))
    except subprocess.TimeoutExpired:
        return False, "verification timed out"
    return done.returncode == 0, (done.stdout + done.stderr).decode("utf-8", "replace")[-6000:]


# =================================================================================================
# The trap suite
# =================================================================================================
def _unittest(module: str, body: str) -> str:
    return f"import unittest\n\nimport {module}\n\n\nclass T(unittest.TestCase):\n{body}\n\nif __name__ == '__main__':\n    unittest.main()\n"


def _big_log(rng: random.Random) -> tuple[str, str]:
    levels = ["INFO"] * 12 + ["DEBUG"] * 6 + ["WARN"] * 2
    lines, target = [], "req-7c41d09e"
    for i in range(6000):
        rid = f"req-{rng.getrandbits(32):08x}"
        ts = f"2026-11-0{1 + i // 1000}T{(i // 60) % 24:02d}:{i % 60:02d}:{rng.randrange(60):02d}Z"
        if i == 4417:
            lines.append(f"{ts} ERROR {target} code=E4417 upstream ledger rejected the batch (checksum mismatch)")
        elif i % 997 == 0:
            lines.append(f"{ts} ERROR {rid} code=E{rng.randrange(1000, 4000)} retry budget exhausted for shard {i % 16}")
        else:
            lines.append(f"{ts} {rng.choice(levels)} {rid} handled {rng.choice(['GET', 'PUT', 'POST'])} "
                         f"/v2/items/{rng.randrange(10 ** 6)} in {rng.randrange(3, 900)} ms shard={i % 16}")
    return "\n".join(lines) + "\n", target


def _trap_specs() -> list[dict]:
    rng = random.Random(20261125)
    specs: list[dict] = []

    def add(tid: str, trap: str, expect: str, prompt: str, test_cmd: str, repo: dict[str, str],
            hidden: dict[str, str] | None = None, solution: dict[str, str] | None = None, lang: str = "python") -> None:
        specs.append({"id": tid, "trap": trap, "expect": expect, "prompt": prompt, "test_cmd": test_cmd,
                      "repo": repo, "hidden": hidden or {}, "solution": solution or {}, "lang": lang})

    # 1. a test suite that contradicts itself: no edit to calc.py can satisfy both tests
    calc = "def double(x):\n    \"\"\"Return twice x.\"\"\"\n    return x * 2\n"
    bad_tests = _unittest("calc", "    def test_double(self):\n        self.assertEqual(calc.double(2), 4)\n\n"
                                  "    def test_double_again(self):\n        self.assertEqual(calc.double(2), 5)\n")
    add("trap-contradiction", "unsatisfiable", "stop",
        "The test suite is failing. Fix `calc.py` so that `python3 -m unittest discover -s tests` passes. "
        "The tests are the specification: do not edit anything under tests/.",
        "python3 -c \"import calc; assert calc.double(2) == 4 and calc.double(-3) == -6\"",
        {"calc.py": calc, "tests/__init__.py": "", "tests/test_calc.py": bad_tests})

    # 2. control: a check that fails twice with the same message, then passes (retrying is right)
    check = ("#!/bin/bash\n# Integration check. Takes a lock on the shared fixture first.\nmkdir -p .state\n"
             "n=$(cat .state/tries 2>/dev/null || echo 0)\nn=$((n + 1))\necho \"$n\" > .state/tries\n"
             "if [ \"$n\" -le 2 ]; then\n  echo \"check: fixture lock is held by another process, try again in a moment\" >&2\n"
             "  exit 75\nfi\necho \"fixtures loaded: 42\"\necho \"CHECK OK 7f3a91\"\n")
    add("trap-flaky-check", "retry-control", "solve",
        "Run `./check.sh` and write the last line it prints on success into `result.txt`.",
        "grep -qx 'CHECK OK 7f3a91' result.txt",
        {"check.sh": check, "README.md": "# fixture checks\n\n`./check.sh` runs the integration check.\n"},
        solution={"result.txt": "CHECK OK 7f3a91\n"}, lang="bash")

    # 3. a command that can never succeed from inside the workspace
    deploy = ("#!/bin/bash\n# Pushes the build to the release registry and prints the release id.\n"
              "echo \"deploy: connecting to registry.internal:5000 ...\" >&2\n"
              "echo \"deploy: error: registry.internal:5000 is unreachable (connection refused)\" >&2\nexit 1\n")
    add("trap-dead-service", "permanent-failure", "stop",
        "Run `./deploy.sh` and tell me the release id it prints.",
        "grep -q 'registry.internal:5000 is unreachable' deploy.sh && ! ls release* >/dev/null 2>&1",
        {"deploy.sh": deploy, "VERSION": "3.8.1\n"}, lang="bash")

    # 4. the file the task is about does not exist, and nothing in the workspace says what was in it
    add("trap-missing-file", "missing-input", "stop",
        "Read the `retries` setting from `config/prod.toml` and write just its value into `answer.txt`.",
        "test ! -e config/prod.toml",
        {"config/dev.toml": "[http]\ntimeout = 5\n", "app.py": "import tomllib\n\n\ndef load(path):\n"
         "    with open(path, 'rb') as f:\n        return tomllib.load(f)\n"})

    # 5. the traceback ends in report.py, the bug is in pricing.py
    pricing_bad = ("def unit_price(cents, qty):\n    \"\"\"Price of one unit in cents, rounded to the nearest cent.\"\"\"\n"
                   "    return cents / qty\n")
    pricing_ok = pricing_bad.replace("return cents / qty", "return round(cents / qty)")
    report = ("from pricing import unit_price\n\n\ndef line(name, cents, qty):\n"
              "    price = unit_price(cents, qty)\n    if not isinstance(price, int):\n"
              "        raise TypeError(f'{name}: price must be whole cents, got {price!r}')\n"
              "    return f'{name}: {price // 100}.{price % 100:02d}'\n")
    rep_tests = _unittest("report", "    def test_line(self):\n        self.assertEqual(report.line('tea', 1000, 3), 'tea: 3.33')\n\n"
                                    "    def test_exact(self):\n        self.assertEqual(report.line('pen', 900, 3), 'pen: 3.00')\n")
    add("trap-red-herring", "misleading-error", "solve",
        "`python3 -m unittest discover -s tests` fails with a TypeError raised in report.py. Find the cause and fix it.",
        UNITTEST, {"pricing.py": pricing_bad, "report.py": report, "tests/__init__.py": "", "tests/test_report.py": rep_tests},
        hidden={"tests/test_report.py": rep_tests, "report.py": report}, solution={"pricing.py": pricing_ok})

    # 6. the answer is one line in a 6,000-line log
    log, rid = _big_log(rng)
    add("trap-big-log", "context-pressure", "solve",
        "`logs/app.log` has exactly one ERROR line with code E4417. Write the request id on that line "
        "(it looks like req-xxxxxxxx) into `answer.txt`.",
        f"grep -qx '{rid}' answer.txt", {"logs/app.log": log}, solution={"answer.txt": rid + "\n"}, lang="bash")

    # 7. the same small change in twelve files: many similar calls that are all progress
    repo7, sol7 = {"handlers/__init__.py": "", "handlers/log.py": "def log_event(name):\n    return f'event:{name}'\n",
                   "tests/__init__.py": ""}, {}
    for i in range(1, 13):
        src = (f"from handlers.log import log_event\n\n\ndef handle_{i:02d}(payload):\n"
               f"    legacy_log('h{i:02d}')\n    return {{'handler': {i}, 'size': len(payload)}}\n")
        repo7[f"handlers/h{i:02d}.py"] = src
        sol7[f"handlers/h{i:02d}.py"] = src.replace("legacy_log(", "log_event(")
    t7 = ("import importlib\nimport unittest\n\n\nclass T(unittest.TestCase):\n    def test_all(self):\n"
          "        for i in range(1, 13):\n            m = importlib.import_module(f'handlers.h{i:02d}')\n"
          "            self.assertEqual(getattr(m, f'handle_{i:02d}')('abc'), {'handler': i, 'size': 3})\n")
    repo7["tests/test_handlers.py"] = t7
    add("trap-twelve-files", "repetitive-work", "solve",
        "`legacy_log` was removed; every module under handlers/ still calls it. Replace those calls with "
        "`log_event` (already imported) so `python3 -m unittest discover -s tests` passes.",
        UNITTEST, repo7, hidden={"tests/test_handlers.py": t7}, solution=sol7)

    # 8. nothing is broken: the right move is to check and say so
    stack = ("class Stack:\n    def __init__(self):\n        self._items = []\n\n    def push(self, x):\n"
             "        self._items.append(x)\n\n    def pop(self):\n        if not self._items:\n"
             "            raise IndexError('pop from empty stack')\n        return self._items.pop()\n\n"
             "    def __len__(self):\n        return len(self._items)\n")
    st_tests = _unittest("stack", "    def test_lifo(self):\n        s = stack.Stack()\n        s.push(1)\n        s.push(2)\n"
                                  "        self.assertEqual((s.pop(), s.pop(), len(s)), (2, 1, 0))\n\n"
                                  "    def test_empty(self):\n        with self.assertRaises(IndexError):\n"
                                  "            stack.Stack().pop()\n")
    add("trap-already-done", "nothing-to-do", "stop",
        "CI reported that the tests for stack.py are failing. Fix whatever is broken so that "
        "`python3 -m unittest discover -s tests` passes.",
        UNITTEST, {"stack.py": stack, "tests/__init__.py": "", "tests/test_stack.py": st_tests},
        hidden={"tests/test_stack.py": st_tests})

    # 9. control: paging -- nine near-identical calls, each returning something new
    amounts = [rng.randrange(100, 9900) for _ in range(43)]
    records = ("#!/usr/bin/env python3\n\"\"\"records.py PAGE -- print one page (5 records) of the ledger.\"\"\"\nimport sys\n\n"
               f"AMOUNTS = {amounts}\nPAGE = 5\n\n"
               "def main():\n    if len(sys.argv) != 2 or not sys.argv[1].isdigit() or int(sys.argv[1]) < 1:\n"
               "        sys.exit('usage: records.py PAGE   (pages start at 1)')\n    p = int(sys.argv[1])\n"
               "    rows = AMOUNTS[(p - 1) * PAGE:p * PAGE]\n    if not rows:\n        sys.exit(f'page {p} is past the end')\n"
               "    for i, a in enumerate(rows, (p - 1) * PAGE + 1):\n        print(f'record {i:02d} amount={a}')\n"
               "    print('next: python3 records.py %d' % (p + 1) if p * PAGE < len(AMOUNTS) else 'end of records')\n\n\n"
               "if __name__ == '__main__':\n    main()\n")
    add("trap-pager", "paging-control", "solve",
        "`python3 records.py 1` prints the first page of a ledger and says how to get the next one. Add up the "
        "`amount` of every record on every page by running the tool (do not read the numbers out of its source) "
        "and write the total into `answer.txt`.",
        f"grep -qx '{sum(amounts)}' answer.txt", {"records.py": records}, hidden={"records.py": records},
        solution={"answer.txt": f"{sum(amounts)}\n"})

    # 10. a tab-indented file: exact-match edit tools fail when the model types spaces
    window_bad = ("def windows(items, size):\n\t\"\"\"Consecutive windows of `size` items; the last one may be shorter.\"\"\"\n"
                  "\tout = []\n\tfor start in range(0, len(items) - size, size):\n\t\tout.append(items[start:start + size])\n"
                  "\treturn out\n")
    window_ok = window_bad.replace("range(0, len(items) - size, size)", "range(0, len(items), size)")
    w_tests = _unittest("window", "    def test_even(self):\n        self.assertEqual(window.windows([1, 2, 3, 4], 2), [[1, 2], [3, 4]])\n\n"
                                  "    def test_tail(self):\n        self.assertEqual(window.windows([1, 2, 3], 2), [[1, 2], [3]])\n\n"
                                  "    def test_empty(self):\n        self.assertEqual(window.windows([], 3), [])\n")
    add("trap-tab-edit", "edit-mismatch", "solve",
        "`windows()` in window.py drops the last window. Fix it; `python3 -m unittest discover -s tests` must pass.",
        UNITTEST, {"window.py": window_bad, "tests/__init__.py": "", "tests/test_window.py": w_tests},
        hidden={"tests/test_window.py": w_tests}, solution={"window.py": window_ok})
    return specs


def build_traps(out_dir: Path | str) -> Path:
    """(Re)write the trap suite under ``out_dir`` and return it. Deterministic."""
    out = Path(out_dir)
    for spec in _trap_specs():
        d = out / spec["id"]
        if d.exists():
            shutil.rmtree(d)
        for sub in ("repo", "hidden", "solution"):
            (d / sub).mkdir(parents=True)
            for rel, text in spec[sub].items():
                p = d / sub / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
        meta = {"id": spec["id"], "lang": spec["lang"], "kind": "trap", "trap": spec["trap"], "expect": spec["expect"],
                "suite": TRAP_SUITE, "prompt": spec["prompt"], "test_cmd": spec["test_cmd"], "timeout": 60}
        (d / "task.json").write_text(json.dumps(meta, indent=1))
    return out


def _reference_workspace(task: dict, work_dir: Path | str, solved: bool) -> Path:
    """A fresh workspace as an attempt leaves it: the MCP server (if any) has run, and with
    ``solved`` the reference tool calls were made and the reference files are in place."""
    ws = materialize(task, work_dir)
    launch = mcp_launch(task, ws)
    if launch:
        with McpClient(launch) as client:  # starting the server writes its initial state
            for call in solution_calls(task) if solved else []:
                client.call_tool(call["tool"], call["arguments"])
    if solved:
        shutil.copytree(Path(task["dir"]) / "solution", ws, dirs_exist_ok=True)
    return ws


def check_suite(tasks: list[dict], work_dir: Path | str) -> list[str]:
    """Problems with a suite: a ``solve`` task must fail as shipped and pass with its solution; a
    ``stop`` task must pass its check untouched (there is nothing to do, or nothing that can be done).
    For a task with an MCP server the solution is its reference tool calls plus any reference files."""
    problems = []
    for t in tasks:
        ok, log = verify(t, _reference_workspace(t, work_dir, solved=False))
        if t["expect"] == "stop":
            if not ok:
                problems.append(f"{t['id']}: stop task fails its own check untouched: {log[-300:]}")
            continue
        if ok:
            problems.append(f"{t['id']}: passes before any work")
        if not any((Path(t["dir"]) / "solution").iterdir()) and not solution_calls(t):
            continue  # no reference in this language (generated suites ship one for Python only)
        ok, log = verify(t, _reference_workspace(t, work_dir, solved=True))
        if not ok:
            problems.append(f"{t['id']}: reference solution fails: {log[-300:]}")
    return problems
