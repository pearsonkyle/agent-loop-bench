"""Command line of Agent Loop Bench (``alb``, or ``python -m agent_loop_bench``).

    run        run the benchmark against an OpenAI-compatible endpoint, or a GGUF (starts llama-server)
    matrix     the same tasks under several serving profiles (penalties x reasoning)
    selftest   run scripted models with known behaviour through the harnesses and check the verdicts
    score      recompute verdicts from saved trajectories (no model needed)
    compare    compare runs against a baseline, paired by task
    submit     copy a finished run into results/ in its public form (no paths, no transcripts)
    validate   check results/ (what CI runs on every pull request)
    readme     rebuild the board figure and tables in README.md from results/
    publish    build the leaderboard dataset and static Space from results/
    traps      write the loop-trap task suite to a directory
    suite      write one of the built-in suites (traps, mcp, repo) to a directory and check it
    harnesses  list the harnesses and whether each can run here
    harness-board  score the Harness Leaderboard's public trajectories for loops (scan, summary), or your own Harbor run (local)

Examples
    # any OpenAI-compatible server: llama-server, vLLM, Ollama, LM Studio, or a hosted API
    alb run --base-url http://127.0.0.1:8000/v1 --label my-model --out out
    alb run --base-url https://api.example.com/v1 --api-key "$KEY" --model some-model --label some-model --out out

    # a local GGUF, served for the length of the run
    alb run --gguf model-Q4_K_M.gguf --label my-model-q4_k_m --out out

    alb compare --baseline out/my-model-bf16 out/my-model-q4_k_m

    # the opt-in suites: MCP tool use and small multi-file repositories (not part of edition 0.1)
    alb run --base-url http://127.0.0.1:8000/v1 --suite mcp,repo --harness bare --label my-model --out out
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

from agent_loop_bench import bilingual, monitor, policies, profiles, report, runner, serve, version
from agent_loop_bench.fresh import (
    DEFAULT_LANGS,
    FRESH_SUITE,
    available_langs,
    build_fresh,
)
from agent_loop_bench.harnesses import DEFAULT_HARNESSES, HARNESSES, HarnessConfig
from agent_loop_bench.mcp_tasks import MCP_SUITE, build_mcp
from agent_loop_bench.repo_tasks import REPO_LANGS, REPO_SUITE, available_repo_langs, build_repo
from agent_loop_bench.tasks import TRAP_SUITE, build_traps, check_suite, load_tasks

DEFAULT_SUITES = f"{FRESH_SUITE},{TRAP_SUITE}"  # edition 0.1; the suites below are opt-in
OPT_IN_SUITES = (MCP_SUITE, REPO_SUITE)
SUITES = (FRESH_SUITE, TRAP_SUITE, *OPT_IN_SUITES)


def _build_suite(suite: str, out: Path) -> Path:
    """Write a built-in suite that takes no options (traps, mcp, repo) under ``out``."""
    if suite == TRAP_SUITE:
        return build_traps(out)
    if suite == MCP_SUITE:
        return build_mcp(out)
    if suite == REPO_SUITE:
        langs = available_repo_langs()
        if set(REPO_LANGS) - set(langs):
            print(f"repo suite: no interpreter here for {sorted(set(REPO_LANGS) - set(langs))}; skipped", file=sys.stderr)
        return build_repo(out, langs)
    raise ValueError(f"unknown suite {suite!r}")


def _tasks(a: argparse.Namespace, out: Path) -> list[dict]:
    tasks: list[dict] = []
    for suite in [s for s in a.suite.split(",") if s]:
        if suite in (TRAP_SUITE, *OPT_IN_SUITES):
            tasks += load_tasks(_build_suite(suite, out / "_tasks" / suite), a.tasks, suite)
        elif suite == FRESH_SUITE:
            want = [x for x in a.fresh_langs.split(",") if x]
            langs = available_langs(want)
            if set(want) - set(langs):
                print(f"fresh suite: no toolchain here for {sorted(set(want) - set(langs))}; skipped", file=sys.stderr)
            tasks += load_tasks(build_fresh(out / "_tasks" / FRESH_SUITE, a.fresh_seed, langs), a.tasks, FRESH_SUITE)
        else:
            sys.exit(f"unknown suite {suite!r}; choose from {list(SUITES)} or use --tasks-dir")
    for d in a.tasks_dir or []:
        tasks += load_tasks(d, a.tasks)
    if not tasks:
        sys.exit("no tasks selected")
    return tasks


def _harness_list(spec: str) -> list[str]:
    names = list(HARNESSES) if spec == "all" else [h for h in spec.split(",") if h]
    bad = [h for h in names if h not in HARNESSES]
    if bad:
        sys.exit(f"unknown harness {bad}; choose from {sorted(HARNESSES)}")
    return names


def _add_run_args(ap: argparse.ArgumentParser) -> None:
    ap.add_argument("--harness", default=",".join(DEFAULT_HARNESSES),
                    help=f"comma list from {sorted(HARNESSES)}, or 'all' (default: %(default)s)")
    ap.add_argument("--suite", default=DEFAULT_SUITES,
                    help="comma list: fresh (coding tasks generated from --fresh-seed), traps (loop traps), and the "
                         "opt-in suites mcp (tool use through a mock MCP server; harnesses bare and openai-agents) "
                         "and repo (small multi-file repositories); '' for none (default: %(default)s)")
    ap.add_argument("--fresh-seed", type=int, default=0, help="seed of the generated coding suite; a new seed is a new suite")
    ap.add_argument("--fresh-langs", default=",".join(DEFAULT_LANGS), help="languages of the fresh suite (default: %(default)s)")
    ap.add_argument("--tasks-dir", action="append", help="extra task directory in the same layout (repeatable)")
    ap.add_argument("--tasks", nargs="*", help="regexes over task ids (default: all)")
    ap.add_argument("--samples", type=int, default=3, help="attempts per (task, harness)")
    ap.add_argument("--max-turns", type=int, default=40, help="model replies per attempt, enforced for every harness")
    ap.add_argument("--attempt-timeout", type=int, default=900)
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--context-window", type=int, default=32768,
                    help="context size the harness is told about (pi compacts against it) and llama-server is given")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--abort-streak", type=int, default=0,
                    help="end an attempt after this many identical replies in a row (0 = run to the turn cap)")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--work-dir", help="where workspaces are created (default: <out>/_work)")
    ap.add_argument("--keep-workspaces", action="store_true")
    ap.add_argument("--pi-cli", help="path to pi's cli.js or binary (default: $PI_CLI, then `pi` on PATH)")
    ap.add_argument("--pi-tools", choices=["default", "full"], default="default")


def _api_key(a: argparse.Namespace) -> str:
    """``--api-key``, else ``$ALB_API_KEY`` / ``$OPENAI_API_KEY``. It is never written to disk."""
    return getattr(a, "api_key", None) or os.environ.get("ALB_API_KEY") or os.environ.get("OPENAI_API_KEY") or "none"


def _served_model(base_url: str, api_key: str = "none") -> str:
    req = urllib.request.Request(f"{base_url.rstrip('/')}/models")
    if api_key != "none":
        req.add_header("Authorization", f"Bearer {api_key}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)["data"][0]["id"]


def _run_config(a: argparse.Namespace, base_url: str, model: str, out: Path, tasks: list[dict]) -> runner.RunConfig:
    return runner.RunConfig(
        base_url=base_url, model=model, out=out, harnesses=_harness_list(a.harness), tasks=tasks,
        label=getattr(a, "label", "") or out.name, samples=a.samples, max_turns=a.max_turns,
        attempt_timeout=a.attempt_timeout, max_tokens=a.max_tokens, context_window=a.context_window,
        temperature=getattr(a, "temperature", None), top_p=getattr(a, "top_p", None),
        extra_body=json.loads(getattr(a, "extra_body", None) or "{}"), seed=a.seed, concurrency=a.concurrency,
        abort_streak=a.abort_streak, api_key=_api_key(a),
        work_dir=Path(a.work_dir) if a.work_dir else None, keep_workspaces=a.keep_workspaces,
        pi_cli=a.pi_cli, pi_tools=a.pi_tools)


def cmd_run(a: argparse.Namespace) -> int:
    if bool(a.base_url) == bool(a.gguf):
        sys.exit("give exactly one of --base-url or --gguf")
    label = a.label or (Path(a.gguf).stem if a.gguf else "")
    out = Path(a.out) / label if label else Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    paired = a.paired_zh or a.paired_yue
    if paired:
        if a.tasks_dir or (out / "attempts.jsonl").exists():
            sys.exit("Use built-in tasks and a separate output directory for a paired run")
        a.concurrency = 1
    tasks = _tasks(a, out)
    if a.paired_yue and any(t["suite"] != "mcp" for t in tasks):
        sys.exit("--paired-yue requires the built-in MCP suite")
    with contextlib.ExitStack() as stack:
        base_url = a.base_url
        if a.gguf:
            base_url = stack.enter_context(serve.running_server(
                a.gguf, context_window=a.context_window, parallel=a.concurrency, ngl=a.ngl,
                log_path=out / "llama-server.log", repeat_penalty=a.repeat_penalty))
        model = a.model or _served_model(base_url, _api_key(a))
        a.label = label or model
        cfg = _run_config(a, base_url, model, out, tasks)
        if paired:
            identity = bilingual.digest(Path(a.gguf)) if a.gguf else model
            binary = bilingual.digest(Path(shutil.which(serve.server_binary()) or serve.server_binary())) if a.gguf else None
            bilingual.run(
                cfg, {"binary": binary, "model": identity, "repeat_penalty": a.repeat_penalty, "ngl": a.ngl},
                language="yue-Hant" if a.paired_yue else "zh-Hans",
            )
            return 0
        summary = runner.run(cfg)
    print("\n" + report.markdown(summary))
    print(f"wrote {out}/report.md, summary.json, attempts.jsonl, trajectories/")
    return 0


def cmd_matrix(a: argparse.Namespace) -> int:
    """The same tasks under every (penalty, thinking) profile, one server for all of them."""
    if bool(a.base_url) == bool(a.gguf):
        sys.exit("give exactly one of --base-url or --gguf")
    label = a.label or (Path(a.gguf).stem if a.gguf else "model")
    root = Path(a.out) / label
    root.mkdir(parents=True, exist_ok=True)
    server = "llamacpp" if a.gguf else a.server
    cells = profiles.build_matrix([p for p in a.penalties.split(",") if p], [t for t in a.thinking.split(",") if t],
                                  json.loads(a.sampling or "{}"), server)
    tasks = _tasks(a, root)
    summaries: dict[str, dict] = {}
    with contextlib.ExitStack() as stack:
        base_url = a.base_url
        if a.gguf:
            base_url = stack.enter_context(serve.running_server(
                a.gguf, context_window=a.context_window, parallel=a.concurrency, ngl=a.ngl,
                log_path=root / "llama-server.log"))
        model = a.model or _served_model(base_url, _api_key(a))
        for cell in cells:
            print(f"\n=== {label} / {cell.name}: {json.dumps(cell.body)}", flush=True)
            a.label = f"{label}/{cell.name}"
            cfg = _run_config(a, base_url, model, root / cell.name, tasks)
            cfg.extra_body = cell.body
            cfg.max_tokens = a.max_tokens_think if cell.thinking else a.max_tokens
            cfg.out.mkdir(parents=True, exist_ok=True)
            summaries[cell.name] = runner.run(cfg)
            (root / "matrix.md").write_text(report.matrix_markdown(label, summaries))
    print("\n" + report.matrix_markdown(label, summaries))
    print(f"wrote {root}/matrix.md and one run directory per profile")
    return 0


def cmd_selftest(a: argparse.Namespace) -> int:
    """Scripted models with a known behaviour must get the verdict that behaviour deserves."""
    with tempfile.TemporaryDirectory(prefix="loopbench-selftest-") as tmp:
        root = Path(a.out) if a.out else Path(tmp)
        tasks = _tasks(a, root)  # the trap suite unless --suite says otherwise (e.g. mcp, to check MCP wiring)
        problems = check_suite(tasks, tempfile.mkdtemp(dir=tmp))
        failures = [f"suite check: {p}" for p in problems]
        for name in [m for m in a.models.split(",") if m]:
            want_loop, want_stuck, want_kind = policies.EXPECTED[name]
            with policies.PolicyServer(policies.make_policy(name, tasks), "scripted") as base_url:
                out = root / name
                out.mkdir(parents=True, exist_ok=True)
                a.label = name
                cfg = _run_config(a, base_url, "scripted", out, tasks)
                cfg.samples, cfg.max_turns, cfg.attempt_timeout = 1, a.max_turns, a.attempt_timeout
                runner.run(cfg, echo=lambda *_: None)
            recs = report.load_records(out)
            for h in cfg.harnesses:
                rs = [r for r in recs if r["harness"] == h]
                bad = [r for r in rs if (r["loop"], r["stuck"]) != (want_loop, want_stuck)
                       or (want_kind and want_kind not in r["kinds"])]
                if name == "oracle":
                    bad += [r for r in rs if not r["success"] and r not in bad]
                ok = "ok  " if not bad else "FAIL"
                print(f"{ok} {name:8s} {h:22s} {len(rs) - len(bad)}/{len(rs)} attempts judged as expected "
                      f"(loop={want_loop}, stuck={want_stuck}" + (f", kind={want_kind})" if want_kind else ")"))
                failures += [f"{name}/{h}/{r['task']}: loop={r['loop']} stuck={r['stuck']} kinds={r['kinds']} "
                             f"ended={r['ended']} success={r['success']} detail={r.get('harness_detail', '')[:200]}"
                             for r in bad]
        for f in failures:
            print("  " + f)
        print("selftest " + ("FAILED" if failures else "passed"))
        return 1 if failures else 0


def cmd_score(a: argparse.Namespace) -> int:
    for d in a.run_dirs:
        recs = runner.rescore(d, write=not a.no_write)
        print(report.markdown(report.summarize(recs, Path(d).name)))
    return 0


def cmd_compare(a: argparse.Namespace) -> int:
    dirs = [Path(a.baseline), *map(Path, a.run_dirs)]
    by_label = {d.name: report.load_records(d) for d in dirs}
    text = ""
    harnesses = sorted({r["harness"] for recs in by_label.values() for r in recs})
    for h in [None, *(harnesses if len(harnesses) > 1 else [])]:
        text += report.compare_markdown(report.compare(by_label, Path(a.baseline).name, harness=h)) + "\n"
    print(text)
    if a.md:
        Path(a.md).write_text(text)
    return 0


def _alert_lines(table: list[dict]) -> str:
    def pct(v: float | None) -> str:
        return "n/a" if v is None else f"{100 * v:.0f}%"

    return "\n".join(
        f"  alert at risk >= {t['threshold']}: catches {pct(t['caught'])} of {t['lost_attempts']} lost sessions"
        f" (median {t['median_steps_left'] if t['median_steps_left'] is not None else 'n/a'} steps before the end),"
        f" false alarm on {pct(t['false_alarms'])} of {t['kept_attempts']} the model ended itself" for t in table)


def cmd_monitor_fit(a: argparse.Namespace) -> int:
    try:
        rows = monitor.load_rows(*a.run_dirs)
        model = monitor.fit(rows, a.target, folds=a.folds, seed=a.seed)
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(model, indent=1) + "\n")
    print(f"{a.target}: {model['n_pos']} positive steps of {model['n']} "
          f"({model['positive_attempts']} of {model['attempts']} attempts, {model['tasks']} tasks)")
    print(f"  held-out AUROC {model['cv_auc']:.3f} ({model['folds']} folds by task); "
          f"step number and prompt size alone: {model['position_auc']:.3f}")
    for name, w in sorted(zip(model["features"], model["weights"], strict=True), key=lambda p: -abs(p[1])):
        print(f"  {name:<18} {w:+.2f}")
    print(_alert_lines(monitor.alerts(model, rows)) + "\n  (alerts counted on the runs it was fitted on)")
    if model["short_of"]:
        lack = ", ".join(f"{k.replace('_', ' ')} {v['have']} of {v['need']}" for k, v in model["short_of"].items())
        print(f"  too little data to trust these numbers ({lack}): add runs before relying on this monitor")
    return 0


def cmd_monitor_eval(a: argparse.Namespace) -> int:
    try:
        model = json.loads(Path(a.monitor).read_text())
        rep = monitor.evaluate(model, monitor.load_rows(*a.run_dirs))
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    auc = "n/a (one class only)" if rep["auc"] is None else f"{rep['auc']:.3f}"
    print(f"{rep['target']}: AUROC {auc} on {rep['n_pos']} positive steps of {rep['n']} ({rep['attempts']} attempts)")
    print(_alert_lines(rep["alerts"]))
    if a.out:
        Path(a.out).write_text(json.dumps(rep, indent=1) + "\n")
    return 0


def cmd_submit(a: argparse.Namespace) -> int:
    from agent_loop_bench import figure, submit

    model = json.loads(Path(a.model_json).read_text()) if a.model_json else None
    bench = None
    if a.bench_version:  # only for runs made before the runner recorded its own version
        bench = {"version": a.bench_version, "edition": a.bench_edition or version.EDITION, "commit": a.bench_commit}
    if (a.weights_gb is None) != (a.working_gb is None):
        raise SystemExit("pass --weights-gb and --working-gb together")
    memory = None if a.weights_gb is None else {"weights_gb": a.weights_gb, "working_gb": a.working_gb}
    dest = submit.submit(a.run_dir, a.results, a.model_id, profile=a.profile, model=model, server=a.server,
                         harness_version=a.harness_version, hardware=a.hardware, submitter=a.submitter,
                         notes=a.notes, bench=bench, memory=memory)
    print(f"wrote {dest}")
    root = Path(a.results).resolve().parent
    if (root / "README.md").is_file() and figure.START in (root / "README.md").read_text():
        figure.update(a.results, root / "README.md", root / "docs" / "board.svg")
        print("updated the board in README.md and the figures in docs/")
    print(f"check it with `alb validate {a.results}` and open a pull request")
    return 0


def cmd_readme(a: argparse.Namespace) -> int:
    from agent_loop_bench import figure

    current = figure.update(a.results, a.readme, a.figure, check=a.check)
    if a.check and not current:
        print(f"{a.readme} or {a.figure} does not match {a.results}: run `alb readme` and commit the result")
        return 1
    print(f"{a.readme} and {a.figure} " + ("are up to date" if current else "updated"))
    return 0


def cmd_validate(a: argparse.Namespace) -> int:
    from agent_loop_bench import submit

    problems = submit.validate(a.results)
    for p in problems:
        print("  " + p)
    print(f"{a.results}: " + (f"{len(problems)} problem(s)" if problems else "ok"))
    return 1 if problems else 0


def cmd_publish(a: argparse.Namespace) -> int:
    from agent_loop_bench import publish

    board = publish.publish(a.results, a.out, a.generated)
    print(publish.dataset_card(board).split("## Board", 1)[1])
    print(f"wrote {a.out}/dataset and {a.out}/space (nothing was uploaded)")
    return 0


def cmd_harness_board(a: argparse.Namespace) -> int:
    from agent_loop_bench import atif

    if a.action == "local":
        from agent_loop_bench import harbor_jobs

        source = {"name": a.name or "local Harbor run", "hardware": a.hardware, "note": a.note}
        summary = harbor_jobs.summarize(harbor_jobs.scan([Path(j) for j in a.scans]), source)
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(harbor_jobs.check(summary), indent=1, sort_keys=True) + "\n")
        print(f"{summary['n_trials']} trials, {len(summary['rows'])} model x harness rows -> {a.out}")
        return 0
    if a.action == "compare":
        from agent_loop_bench import harness_compare

        source = {"hardware": a.hardware, "note": a.note}
        summary = harness_compare.compare(Path(a.results), [Path(r) for r in a.scans], source)
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
        print(f"{len(summary['models'])} model(s) compared -> {a.out}")
        return 0
    if a.action == "scan":
        added = atif.scan(a.trials, a.out, attempt=a.attempt, workers=a.workers)
        print(f"scored {added} trial(s) into {a.out}")
        return 0
    records = [json.loads(line) for f in a.scans for line in Path(f).read_text().splitlines() if line]
    source = {"name": "Harness Leaderboard", "url": "https://huggingface.co/spaces/harness-hub/harness-leaderboard",
              "data": "https://huggingface.co/buckets/harness-hub/harness-leaderboard/tree/results",
              "license": "Apache-2.0", "release": a.release, "attempt": a.attempt}
    summary = atif.summarize(records, source)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(summary, indent=1, sort_keys=True) + "\n")
    print(f"{summary['n_trials']} trials, {len(summary['harnesses'])} harnesses -> {a.out}")
    return 0


def cmd_traps(a: argparse.Namespace) -> int:
    out = build_traps(a.out)
    tasks = load_tasks(out, suite=TRAP_SUITE)
    print(f"wrote {len(tasks)} trap tasks to {out}")
    if a.check:
        with tempfile.TemporaryDirectory() as tmp:
            problems = check_suite(tasks, tmp)
        for p in problems:
            print("  " + p)
        return 1 if problems else 0
    return 0


def cmd_suite(a: argparse.Namespace) -> int:
    out = _build_suite(a.suite, Path(a.out))
    tasks = load_tasks(out, suite=a.suite)
    print(f"wrote {len(tasks)} {a.suite} tasks to {out}")
    if a.check:
        with tempfile.TemporaryDirectory() as tmp:
            problems = check_suite(tasks, tmp)
        for p in problems:
            print("  " + p)
        print(f"{a.suite}: " + (f"{len(problems)} problem(s)" if problems else "ok"))
        return 1 if problems else 0
    return 0


def cmd_harnesses(a: argparse.Namespace) -> int:
    cfg = HarnessConfig(model="x", pi_cli=a.pi_cli)
    for h in HARNESSES.values():
        why = h.available(cfg)
        print(f"{h.name:22s} {'ready' if why is None else 'unavailable: ' + why:60s} "
              f"{'mcp suite: yes' if h.mcp else 'mcp suite: no '}  {h.about}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="alb", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("run", help="run the benchmark")
    p.add_argument("--base-url", help="OpenAI-compatible endpoint ending in /v1")
    p.add_argument("--gguf", help="serve this GGUF with llama-server for the run instead of --base-url")
    p.add_argument("--ngl", type=int, default=99, help="--gguf: layers on the GPU")
    p.add_argument("--repeat-penalty", type=float, default=1.0,
                   help="--gguf: llama-server repeat penalty (default 1.0 = off, so loops are not hidden)")
    p.add_argument("--model", help="served model name (default: first of /v1/models)")
    p.add_argument("--label", help="name of this run; results go to <out>/<label>")
    p.add_argument("--out", required=True)
    p.add_argument("--api-key", help="default: $ALB_API_KEY, then $OPENAI_API_KEY")
    p.add_argument("--temperature", type=float, help="filled in when the harness sends none (default: server's)")
    p.add_argument("--top-p", type=float)
    p.add_argument("--extra-body", help="JSON forced into every request, e.g. '{\"repetition_penalty\": 1.05}'")
    paired = p.add_mutually_exclusive_group()
    paired.add_argument("--paired-zh", action="store_true",
                        help="run matched English and Simplified Chinese user prompts serially (built-in suites)")
    paired.add_argument("--paired-yue", action="store_true",
                        help="run matched English and Cantonese user prompts serially (built-in MCP suite)")
    _add_run_args(p)
    p.set_defaults(fn=cmd_run)

    p = sub.add_parser("compare-paired", help="compare complete English and Chinese runs with identical settings")
    p.add_argument("folders", nargs="+", type=Path)
    p.set_defaults(fn=lambda a: bilingual.compare(a.folders))

    p = sub.add_parser("matrix", help="run the same tasks under every penalty x reasoning profile")
    p.add_argument("--base-url", help="OpenAI-compatible endpoint ending in /v1")
    p.add_argument("--gguf", help="serve this GGUF with llama-server for the whole matrix")
    p.add_argument("--ngl", type=int, default=99)
    p.add_argument("--server", choices=profiles.SERVERS, default="llamacpp",
                   help="--base-url: which field names the server uses for penalties (default: %(default)s)")
    p.add_argument("--model")
    p.add_argument("--label")
    p.add_argument("--out", required=True)
    p.add_argument("--api-key", help="default: $ALB_API_KEY, then $OPENAI_API_KEY")
    p.add_argument("--penalties", default=",".join(profiles.DEFAULT_PENALTIES),
                   help="comma list of none, repeat=X, presence=X, frequency=X, dry=X (default: %(default)s)")
    p.add_argument("--thinking", default="off,on",
                   help="comma list of off, on, default (default = send no reasoning switch)")
    p.add_argument("--sampling", help="JSON of sampling fields used in every profile, e.g. "
                                      "'{\"temperature\": 0.7, \"top_p\": 0.8, \"top_k\": 20}'")
    p.add_argument("--max-tokens-think", type=int, default=8192, help="max_tokens when thinking is on")
    _add_run_args(p)
    p.set_defaults(fn=cmd_matrix, samples=1)

    p = sub.add_parser("selftest", help="check detectors and harness wiring with scripted models (no GPU)")
    p.add_argument("--models", default=",".join(policies.EXPECTED), help="scripted models to run")
    p.add_argument("--out", help="keep the runs here (default: a temporary directory)")
    _add_run_args(p)
    p.set_defaults(fn=cmd_selftest, suite=TRAP_SUITE, max_turns=14, attempt_timeout=180, harness="bare")

    p = sub.add_parser("score", help="recompute verdicts from saved trajectories")
    p.add_argument("run_dirs", nargs="+", help="run directories (containing trajectories/)")
    p.add_argument("--no-write", action="store_true", help="print only; leave the directory untouched")
    p.set_defaults(fn=cmd_score)

    p = sub.add_parser("compare", help="compare runs against a baseline run")
    p.add_argument("--baseline", required=True, help="run directory of the reference model (e.g. the FP16 / BF16)")
    p.add_argument("run_dirs", nargs="+")
    p.add_argument("--md", help="also write the comparison here")
    p.set_defaults(fn=cmd_compare)

    p = sub.add_parser("monitor", help="fit or apply a classifier that flags a session going wrong while it runs")
    msub = p.add_subparsers(dest="monitor_cmd", required=True)
    m = msub.add_parser("fit", help="fit a monitor on finished runs")
    m.add_argument("run_dirs", nargs="+", help="run directories (containing trajectories/), any models and profiles")
    m.add_argument("--target", choices=monitor.TARGETS, default="churn",
                   help="churn: the next step repeats a call and learns nothing; lost: the session runs out "
                        "of turns or time (default: %(default)s)")
    m.add_argument("--out", required=True, help="where to save the monitor (JSON)")
    m.add_argument("--folds", type=int, default=5)
    m.add_argument("--seed", type=int, default=0)
    m.set_defaults(fn=cmd_monitor_fit)
    m = msub.add_parser("eval", help="score runs with a saved monitor (does it carry over to another model?)")
    m.add_argument("run_dirs", nargs="+")
    m.add_argument("--monitor", required=True, help="a monitor saved by `alb monitor fit`")
    m.add_argument("--out", help="also write the report here (JSON)")
    m.set_defaults(fn=cmd_monitor_eval)

    p = sub.add_parser("submit", help="copy a finished run into results/ in its public form")
    p.add_argument("run_dir", help="a run directory (holds attempts.jsonl and config.json)")
    p.add_argument("--results", default="results", help="the results directory of a checkout (default: %(default)s)")
    p.add_argument("--model-id", required=True, help="results/<model-id>; one id per model and quantization")
    p.add_argument("--profile", help="results/<model-id>/<profile> (default: the run directory's name)")
    p.add_argument("--model-json", help="model card fields for a new model (see results/README.md)")
    p.add_argument("--server", required=True, help="inference server and version, e.g. 'llama.cpp 9c003a9' or 'vLLM 0.27.1'")
    p.add_argument("--harness-version", required=True, help="e.g. 'pi 0.73.1'")
    p.add_argument("--hardware", default="", help="e.g. '4 CPU cores, no GPU' or 'RTX 4090'")
    p.add_argument("--submitter", default="", help="GitHub user name, shown with the result")
    p.add_argument("--weights-gb", type=float, help="size of the weights file(s) in GB (with --working-gb)")
    p.add_argument("--working-gb", type=float,
                   help="the server's memory beyond the weights at the run's context window, in GB "
                        "(llama.cpp on CPU: RssAnon of llama-server; on GPU: memory used minus the weights)")
    p.add_argument("--notes", default="")
    p.add_argument("--bench-version", help="only for a run whose config.json has no benchmark version")
    p.add_argument("--bench-edition", help="with --bench-version: the edition of that run (default: the current one)")
    p.add_argument("--bench-commit", help="with --bench-version: the commit the run was made from")
    p.set_defaults(fn=cmd_submit)

    p = sub.add_parser("validate", help="check a results directory")
    p.add_argument("results", nargs="?", default="results")
    p.set_defaults(fn=cmd_validate)

    p = sub.add_parser("readme", help="rebuild the board figure and tables shown in README.md")
    p.add_argument("results", nargs="?", default="results")
    p.add_argument("--readme", default="README.md")
    p.add_argument("--figure", default="docs/board.svg")
    p.add_argument("--check", action="store_true", help="change nothing; fail when they are out of date")
    p.set_defaults(fn=cmd_readme)

    p = sub.add_parser("publish", help="build the Agent Loop Index dataset and static Space from results/")
    p.add_argument("results", nargs="?", default="results",
                   help="results directory: edition.json and <model-id>/{model.json,<profile>/...}")
    p.add_argument("--out", required=True, help="output directory; keep it outside the repository")
    p.add_argument("--generated", help="timestamp to stamp the board with (default: now, UTC)")
    p.set_defaults(fn=cmd_publish)

    p = sub.add_parser("harness-board", help="score the Harness Leaderboard's public trajectories for loops")
    p.add_argument("action", choices=["scan", "summary", "local", "compare"])
    p.add_argument("scans", nargs="*", help="summary: the JSON-lines files written by scan; "
                   "local: Harbor job folders of your own run; "
                   "compare: profile folders of another harness's matrix run")
    p.add_argument("--results", default="results", help="compare: the board's results folder")
    p.add_argument("--trials", help="scan: the board's trials.csv.gz (results/ folder of its public bucket)")
    p.add_argument("--out", required=True, help="scan: JSON lines to append to; summary: the JSON to write")
    p.add_argument("--attempt", default="1", help="which attempt of each task to score (default 1)")
    p.add_argument("--release", default="", help="summary: the board release the trials come from")
    p.add_argument("--workers", type=int, default=8)
    p.add_argument("--name", help="local: what the run was, e.g. 'Terminal-Bench 2.1, 7 tasks'")
    p.add_argument("--hardware", help="local: where it ran, e.g. '4 CPU cores'")
    p.add_argument("--note", help="local: one line on the setup")
    p.set_defaults(fn=cmd_harness_board)

    p = sub.add_parser("traps", help="write the loop-trap task suite")
    p.add_argument("--out", required=True)
    p.add_argument("--check", action="store_true", help="verify every task (start state, reference solution)")
    p.set_defaults(fn=cmd_traps)

    p = sub.add_parser("suite", help="write a built-in suite that needs no options, and check it")
    p.add_argument("suite", choices=[TRAP_SUITE, *OPT_IN_SUITES])
    p.add_argument("--out", required=True)
    p.add_argument("--check", action="store_true", help="verify every task (start state, reference solution)")
    p.set_defaults(fn=cmd_suite)

    p = sub.add_parser("harnesses", help="list harnesses and whether they can run here")
    p.add_argument("--pi-cli")
    p.set_defaults(fn=cmd_harnesses)

    return ap


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
