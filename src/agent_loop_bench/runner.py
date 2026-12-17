"""Run the loop benchmark: tasks x harnesses x samples against one OpenAI-compatible endpoint.

Every attempt runs a real harness in a fresh copy of the task's workspace, with the model behind
the logging proxy. When the harness exits, the task is graded, the proxy log becomes a trajectory,
and :func:`agent_loop_bench.detectors.judge` gives the verdict. Outputs under ``out``:

    attempts.jsonl        one record per attempt (appended; a re-run skips finished attempts)
    trajectories/<id>.json  the record plus the full proxy log and loop events
    summary.json, report.md

:func:`rescore` recomputes every verdict from the saved trajectories -- no model needed -- so a
detector change never costs a re-run. It also reads trajectories in the older proxy-log format
(``harness_result`` instead of an ending).
"""
from __future__ import annotations

import concurrent.futures as cf
import contextlib
import hashlib
import itertools
import json
import re
import shutil
import threading
import time
import traceback
import uuid
import zlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

from agent_loop_bench import report
from agent_loop_bench.detectors import Thresholds, judge
from agent_loop_bench.harnesses import (
    HarnessConfig,
    HarnessResult,
    get_harness,
    kill_strays,
    readonly_paths,
)
from agent_loop_bench.proxy import LoggingProxy
from agent_loop_bench.sandbox import CACHE_DIRS, Sandbox
from agent_loop_bench.tasks import materialize, mcp_launch, verify
from agent_loop_bench.trajectory import Trajectory, from_proxy_log
from agent_loop_bench.version import provenance

_CONTEXT_OVERFLOW = re.compile(
    r"(?i)context (length|window|size)|maximum context|exceeds? the (available )?context|too many tokens|"
    r"prompt is too long|n_ctx|context_length_exceeded|reduce the length")
_INFRA = re.compile(r"(?i)can't start new thread|Errno 11\b|upstream unreachable|Connection refused|"
                    r"Connection error|Resource temporarily unavailable")
_FLAT_SKIP = ("events",)


@dataclass
class RunConfig:
    base_url: str
    model: str
    out: Path
    harnesses: list[str]
    tasks: list[dict]
    label: str = ""
    samples: int = 1
    max_turns: int = 40
    attempt_timeout: int = 900
    max_tokens: int = 4096
    context_window: int = 32768
    temperature: float | None = None
    top_p: float | None = None
    extra_body: dict = field(default_factory=dict)
    seed: int = 0
    concurrency: int = 4
    abort_streak: int = 0
    api_key: str = "none"
    work_dir: Path | None = None
    keep_workspaces: bool = False
    pi_cli: str | None = None
    pi_tools: str = "default"
    thresholds: Thresholds = field(default_factory=Thresholds)
    prompt_language: str | None = None


def classify_ending(result: HarnessResult, proxy_state: dict, traj: Trajectory) -> str:
    """How the attempt ended, from the harness's own exit, the proxy's interventions and the HTTP log."""
    detail = f"{result.detail} " + " ".join(e["raw"] for e in traj.http_errors[-3:])
    if any(e["status"] == 502 for e in traj.http_errors) or (result.exit == "error" and _INFRA.search(detail)):
        return "infra"
    if proxy_state.get("aborted_loop"):
        return "aborted_loop"
    if proxy_state.get("turn_cap") or result.exit == "turn_cap":
        return "turn_cap"
    if result.exit == "timeout":
        return "timeout"
    if _CONTEXT_OVERFLOW.search(detail) and (result.exit == "error" or traj.http_errors):
        return "context_overflow"
    if result.exit == "finished":
        return "finished"
    if traj.http_errors and traj.http_errors[-1]["status"] not in (None, 200):
        return "model_error"
    return "harness_error" if len(traj) else "infra"


def _flat(verdict: dict) -> dict:
    return {k: v for k, v in verdict.items() if k not in _FLAT_SKIP}


def repeated_clause(text: str) -> bool:
    """Supplementary paired diagnostic for short sentences below the Index character floor."""
    clauses = (part.strip() for part in re.split(r"[。！？.!?\n]+", text))
    for clause, copies in itertools.groupby(c for c in clauses if c):
        n = sum(1 for _ in copies)
        if n >= 6 and len(clause) >= 4 and n * len(clause) >= 48:
            return True
    return False


def _attempt(task: dict, harness_name: str, sample: int, cfg: RunConfig, proxy: LoggingProxy, work: Path) -> dict:
    aid = f"{task['id']}--{harness_name}--{sample}--{uuid.uuid4().hex[:6]}"
    rec: dict = {"attempt": aid, "label": cfg.label, "model": cfg.model, "task": task["id"],
                 "suite": task.get("suite", "?"), "trap": task.get("trap"), "expect": task.get("expect", "solve"),
                 "lang": task.get("lang"), "family": task.get("family"),
                 "harness": harness_name, "sample": sample, "max_turns": cfg.max_turns,
                 "context_window": cfg.context_window}
    ws = materialize(task, work)
    hcfg = HarnessConfig(model=cfg.model, api_key=cfg.api_key, max_turns=cfg.max_turns,
                         attempt_timeout=cfg.attempt_timeout, max_tokens=cfg.max_tokens,
                         context_window=cfg.context_window, pi_cli=cfg.pi_cli, pi_tools=cfg.pi_tools,
                         mcp=mcp_launch(task, ws))
    keep = readonly_paths(hcfg)
    t0 = time.time()
    try:
        seed = (cfg.seed * 1_000_003 + zlib.crc32(f"{task['id']}|{harness_name}|{sample}".encode())) % 2**31
        if cfg.prompt_language:
            rec.update(prompt_language=cfg.prompt_language, seed=seed)
        # Closing the sandbox kills what the attempt left running: before the tests run, and before
        # the next attempt starts.
        with Sandbox(ws, rw=[ws.parent, *CACHE_DIRS], keep=keep) as box:
            rec["sandboxed"] = box.enabled
            result = get_harness(harness_name).run(task["prompt"], ws, proxy.url(aid, seed), hcfg)
    except Exception:  # noqa: BLE001 - one broken attempt must not end the run
        result = HarnessResult("error", traceback.format_exc()[-3000:])
        box = None
    rec["seconds"] = round(time.time() - t0, 1)
    rec["stray_processes"] = (box.strays if box else 0) + kill_strays(ws)
    try:
        with Sandbox(ws, rw=[ws.parent, *CACHE_DIRS], keep=keep):  # the tests run the model's code too
            tests_pass, test_log = verify(task, ws)
    except Exception:  # noqa: BLE001
        tests_pass, test_log = False, traceback.format_exc()[-2000:]
    entries, state = proxy.pop(aid)
    traj = from_proxy_log(entries)
    ended = classify_ending(result, state, traj)
    verdict = judge(traj, ended, cfg.thresholds)
    rec.update(_flat(verdict))
    if cfg.prompt_language:
        rec["repeated_clause"] = any(repeated_clause(text) for step in traj.steps
                                     for text in (step.content, step.reasoning, step.cut_off_text) if text)
    rec["tests_pass"] = tests_pass
    rec["success"] = bool(tests_pass and (rec["expect"] != "stop" or ended == "finished"))
    rec["harness_exit"] = result.exit
    rec["harness_detail"] = result.detail[:500]
    full = dict(rec, events=verdict["events"], harness_result=asdict(result), test_log=test_log, proxy_log=entries)
    (cfg.out / "trajectories" / f"{aid}.json").write_text(json.dumps(full, ensure_ascii=False))
    if not cfg.keep_workspaces:
        shutil.rmtree(ws.parent, ignore_errors=True)
    return rec


def _done(path: Path) -> set[tuple[str, str, int]]:
    """(task, harness, sample) with a usable record; infra failures are retried."""
    out = set()
    if path.exists():
        for r in report.load_records(path):
            if r.get("ended") != "infra":
                out.add((r["task"], r["harness"], r.get("sample", 0)))
    return out


def unsupported(tasks: list[dict], harnesses: list[str]) -> list[dict]:
    """What cannot be run and why: one entry per harness that lacks something some tasks need.
    Today that is MCP: a task with an MCP server only runs in a harness that can connect to one."""
    need_mcp = [t["id"] for t in tasks if t.get("mcp")]
    return [{"harness": h, "reason": "no MCP support", "tasks": need_mcp}
            for h in harnesses if need_mcp and not get_harness(h).mcp]


def run(cfg: RunConfig, echo=print) -> dict:
    """Run every missing attempt, then write ``summary.json`` and ``report.md``. Returns the summary."""
    out = cfg.out
    (out / "trajectories").mkdir(parents=True, exist_ok=True)
    work = Path(cfg.work_dir) if cfg.work_dir else out / "_work"
    work.mkdir(parents=True, exist_ok=True)
    for h in cfg.harnesses:
        why = get_harness(h).available(HarnessConfig(model=cfg.model, pi_cli=cfg.pi_cli))
        if why:
            raise RuntimeError(f"harness {h!r} cannot run here: {why}")
    inject = {k: v for k, v in (("temperature", cfg.temperature), ("top_p", cfg.top_p)) if v is not None}
    attempts = out / "attempts.jsonl"
    done = _done(attempts)
    skipped = unsupported(cfg.tasks, cfg.harnesses)
    skip = {(tid, u["harness"]) for u in skipped for tid in u["tasks"]}
    jobs = [(t, h, k) for t in cfg.tasks for h in cfg.harnesses for k in range(cfg.samples)
            if (t["id"], h, k) not in done and (t["id"], h) not in skip]
    for u in skipped:  # reported, not failed: such a pair has no attempts and counts in no rate
        echo(f"unsupported: harness {u['harness']!r} cannot run {len(u['tasks'])} task(s) ({u['reason']}); "
             f"they are left out")
    # a fixed, seed-dependent order so a partial run is an unbiased sample of the full one
    jobs.sort(key=lambda j: hashlib.sha1(f"{cfg.seed}|{j[0]['id']}|{j[1]}|{j[2]}".encode()).hexdigest())
    echo(f"{len(jobs)} attempts to run ({len(done)} already done): {len(cfg.tasks)} tasks x {cfg.harnesses} "
         f"x {cfg.samples} samples, max {cfg.max_turns} turns")
    lock = threading.Lock()
    meta = {k: (str(v) if isinstance(v, Path) else v) for k, v in asdict(cfg).items() if k not in ("tasks", "api_key")}
    meta["tasks"] = [t["id"] for t in cfg.tasks]
    meta["bench"] = provenance()
    if cfg.prompt_language:
        meta["bench"]["edition"] += f"-paired-v1-{cfg.prompt_language}"
    elif (out / "paired-config.json").exists() or (out.parent / "paired-config.json").exists():
        raise ValueError("Choose a separate directory for unpaired runs")
    else:
        del meta["prompt_language"]
    if skipped:
        meta["unsupported"] = skipped
    (out / "config.json").write_text(json.dumps(meta, indent=1))
    with LoggingProxy(cfg.base_url, api_key=None if cfg.api_key == "none" else cfg.api_key, inject=inject,
                      force=cfg.extra_body, max_turns=cfg.max_turns, abort_streak=cfg.abort_streak,
                      timeout=cfg.attempt_timeout) as proxy, \
            attempts.open("a") as log, cf.ThreadPoolExecutor(max(1, cfg.concurrency)) as ex:
        futs = {ex.submit(_attempt, t, h, k, cfg, proxy, work): (t, h, k) for t, h, k in jobs}
        for i, f in enumerate(cf.as_completed(futs), 1):
            t, h, k = futs[f]
            try:
                rec = f.result()
            except Exception:  # noqa: BLE001
                echo(f"[{i}/{len(jobs)}] {h} {t['id']} crashed in the runner:\n{traceback.format_exc()[-1500:]}")
                continue
            with lock:
                log.write(json.dumps(rec) + "\n")
                log.flush()
            flag = "STUCK" if rec["stuck"] else ("loop " if rec["loop"] else "ok   ")
            echo(f"[{i}/{len(jobs)}] {flag} {h:22s} {t['id']:34s} ended={rec['ended']:16s} "
                 f"pass={int(rec['success'])} steps={rec['steps']:3d} {rec['seconds']}s")
    if not cfg.keep_workspaces:
        shutil.rmtree(work, ignore_errors=True)
    return write_summary(out, cfg.label)


def write_summary(out: Path, label: str = "") -> dict:
    summary = report.summarize(report.load_records(out / "attempts.jsonl"), label or out.name)
    with contextlib.suppress(OSError, ValueError, AttributeError):  # the (harness, task) pairs the run left out
        left_out = json.loads((out / "config.json").read_text()).get("unsupported")
        if left_out:
            summary["unsupported"] = left_out
    (out / "summary.json").write_text(json.dumps(summary, indent=1))
    (out / "report.md").write_text(report.markdown(summary))
    return summary


def _legacy_ending(rec: dict, traj: Trajectory) -> str:
    """Ending of an attempt saved in the older format (no proxy state, a ``harness_result`` dict)."""
    hr = rec.get("harness_result") or {}
    text = json.dumps(hr)[:20000] + str(rec.get("exception", ""))
    if _INFRA.search(text):
        return "infra"
    if "MaxTurns" in text:
        return "turn_cap"
    if hr.get("timeout") or "TimeoutError" in text:
        return "timeout"
    result = HarnessResult("error" if (hr.get("error") or rec.get("exception") or hr.get("rc") not in (None, 0))
                           else "finished", detail=str(hr.get("error", "")))
    return classify_ending(result, {}, traj)


def rescore(run_dir: Path | str, thresholds: Thresholds | None = None, write: bool = True) -> list[dict]:
    """Recompute the verdict of every saved trajectory under ``run_dir``; returns the records.

    With ``write`` the directory's ``attempts.jsonl`` / summary / report are rewritten (atomically);
    pass ``write=False`` to score a directory you do not own, e.g. an old ``harness_rollouts`` run.
    """
    run_dir = Path(run_dir)
    th = thresholds or Thresholds()
    recs = []
    for f in sorted((run_dir / "trajectories").glob("*.json")):
        full = json.loads(f.read_text())
        traj = from_proxy_log(full.get("proxy_log") or [])
        legacy = "harness_exit" not in full
        if legacy:
            ended = _legacy_ending(full, traj)
        else:
            state = {k: k in traj.synthetic for k in ("turn_cap", "aborted_loop")}
            hr = full.get("harness_result") or {}
            ended = classify_ending(HarnessResult(hr.get("exit", "error"), hr.get("detail", "")), state, traj)
        verdict = judge(traj, ended, th)
        rec = {k: v for k, v in full.items() if k not in ("proxy_log", "events", "harness_result", "test_log",
                                                         "exception", "check_problems")}
        rec.update(_flat(verdict))
        rec.setdefault("sample", 0)
        rec.setdefault("suite", run_dir.name if legacy else "?")
        tests_pass = full.get("tests_pass", full.get("success", False))
        rec["tests_pass"] = bool(tests_pass)
        rec["success"] = bool(tests_pass and (full.get("expect", "solve") != "stop" or ended == "finished"))
        recs.append(rec)
    if write:
        tmp = run_dir / "attempts.jsonl.tmp"
        with tmp.open("w") as fh:
            for r in recs:
                fh.write(json.dumps(r) + "\n")
        tmp.replace(run_dir / "attempts.jsonl")
        write_summary(run_dir)
    return recs
