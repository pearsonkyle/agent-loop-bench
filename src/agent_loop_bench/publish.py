"""Agent Loop Index: turn the results directory into the leaderboard dataset and the static Space.

The only input is ``results/`` (see :mod:`agent_loop_bench.submit` for its layout), so the board
can be rebuilt from the repository at any commit.

Outputs mirror the usual Hugging Face layout: a dataset repo (``leaderboard.parquet``,
``tasks.parquet``, ``profiles.parquet``, ``eval.yaml``, ``README.md``) and a static Space that
only reads ``data/index.json``. Nothing here uploads anything.

Ranking is by pass rate under the model's ranked profile. Loop rates are shown beside it and do
not rank: a model that gives up on the first turn never loops. Two entries share a rank when the
task-paired 95 % interval of their pass-rate difference includes zero.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
from pathlib import Path

from agent_loop_bench import report, stats, submit
from agent_loop_bench.submit import OPTIONAL_MODEL, load_json, model_dirs

BOARD_NAME = "Agent Loop Index"
MIN_SAMPLES = 3  # fewer samples per task than this and the entry is marked provisional
LOOPSBENCH_FIELDS = submit.LOOPSBENCH_FIELDS
MODEL_FIELDS = tuple(k for k in OPTIONAL_MODEL if k != "loopsbench")
TEMPLATE_DIR = Path(__file__).parent / "space_template"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}")
_PROFILE = re.compile(r"(?P<penalty>.+)_think-(?P<thinking>on|off|default)")
_RATE_KEYS = ("pass", "stuck", "loop", "not_finished")
SUITE_PREFIX = submit.SUITE_PREFIX
#: opt-in suites: run only when asked for, shown beside the board, never ranked
EXTRA_SUITES = {
    "mcp": "12 tasks done through the tools of a mock MCP server (issue tracker, read-only SQL "
           "database, documentation site); five are loop traps in tool form",
    "repo": "8 small multi-file repositories in Python and JavaScript where the fix needs two to "
            "four files read",
}


def _rate(agg: dict, key: str) -> dict:
    m = agg[key]
    return {"rate": m["rate"], "k": m["k"], "n": agg["n"], "lo": m["lo"], "hi": m["hi"]}


def _cell(recs: list[dict]) -> dict:
    """The numbers one profile contributes: overall rates plus the cost columns."""
    groups = report.summarize(recs)["groups"]
    agg = groups["all"]
    samples = max((r.get("sample", 0) for r in recs), default=0) + 1
    out = {k: _rate(agg, k) for k in _RATE_KEYS}
    out.update(
        n=agg["n"], tasks=agg["tasks"], samples=samples, infra_excluded=agg["infra_excluded"],
        coding_pass=_rate(groups["suite=fresh"], "pass") if "suite=fresh" in groups else None,
        trap_pass=_rate(groups["suite=traps"], "pass") if "suite=traps" in groups else None,
        steps_median=agg["steps_median"], completion_tokens_mean=agg["completion_tokens_mean"],
        reasoning_chars_mean=agg["reasoning_chars_mean"], seconds_mean=agg["seconds_mean"],
        reasoning_tokens_per_step=agg["reasoning_tokens_per_step"],
        reasoning_tokens_step_max=agg["reasoning_tokens_step_max"],
        reasoning_token_share=agg["reasoning_token_share"], thinking_capped=agg["thinking_capped"],
        malformed_call_rate=agg["malformed_call_rate"], endings=dict(sorted(agg["endings"].items())),
        sandboxed_frac=round(sum(bool(r.get("sandboxed")) for r in recs) / len(recs), 4))
    out["outcomes"] = outcomes(recs)
    out["_groups"] = groups
    return out


OUTCOMES = ("passed", "wrong", "cut_off", "stuck")


def outcomes(recs: list[dict]) -> dict[str, int]:
    """Where the attempts went, each counted once: ``passed``; ``stuck`` (still looping at the
    cut-off); ``cut_off`` (turn cap, timeout or overflow without a loop); ``wrong`` (the agent
    stopped by itself and the check failed)."""
    out = dict.fromkeys(OUTCOMES, 0)
    for r in recs:
        if r["success"]:
            out["passed"] += 1
        elif r["stuck"]:
            out["stuck"] += 1
        elif r["ended"] != "finished":
            out["cut_off"] += 1
        else:
            out["wrong"] += 1
    return out


def _breakdown(groups: dict) -> list[dict]:
    out = []
    for name, agg in sorted(groups.items()):
        kind, _, value = name.partition("=")
        if kind in ("family", "lang", "trap") and agg.get("n"):
            out.append({"kind": kind, "name": value, "n": agg["n"], **{k: _rate(agg, k) for k in _RATE_KEYS}})
    return out


def _thinking(profile: str, sampling: dict) -> bool | None:
    """Whether reasoning was requested: from the forced request field, else from the profile name."""
    kw = sampling.get("chat_template_kwargs") or {}
    if "enable_thinking" in kw:
        return bool(kw["enable_thinking"])
    m = _PROFILE.fullmatch(profile)
    return {"on": True, "off": False}.get(m["thinking"]) if m else None


def _suite_run(name: str, cell: dict, how: dict, recs: list[dict]) -> dict:
    """One opt-in suite run of a model: the same rates as a board row, with how it was run."""
    return {"suite": name, "harness": ",".join(sorted({r["harness"] for r in recs})),
            "provisional": cell["samples"] < MIN_SAMPLES,
            **{k: cell[k] for k in (*_RATE_KEYS, "n", "tasks", "samples", "outcomes", "endings")}, **how}


def _entry(model: dict, run: Path) -> tuple[dict, list[dict]]:
    profiles = []
    suites = []
    ranked: dict | None = None
    ranked_recs: list[dict] = []
    for d in sorted(p for p in run.iterdir() if (p / "attempts.jsonl").is_file()):
        recs = [r for r in report.load_records(d) if r["ended"] != "infra"]
        if not recs:
            continue
        cell = _cell(recs)
        groups = cell.pop("_groups")
        manifest = load_json(d / "run.json")
        m = _PROFILE.fullmatch(d.name)
        is_default = d.name == model["profile"]
        how = {k: manifest.get(k) for k in ("bench", "server", "harness_version", "hardware", "sampling",
                                             "limits", "submitter", "submitted")}
        how["memory_gb"] = round(sum(manifest["memory"].values()), 2) if manifest.get("memory") else None
        if d.name.startswith(SUITE_PREFIX):
            suites.append(_suite_run(d.name.removeprefix(SUITE_PREFIX), cell, how, recs))
            continue
        profiles.append({"profile": d.name, "penalty": m["penalty"] if m else d.name,
                         "thinking": _thinking(d.name, manifest.get("sampling") or {}), "default": is_default,
                         **how, **cell})
        if is_default:
            ranked = {**cell, **how, "breakdown": _breakdown(groups)}
            ranked_recs = recs
    if ranked is None:
        raise FileNotFoundError(f"model {model['id']!r}: no finished run for its ranked profile "
                                f"{model['profile']!r} in {run}")
    entry = {"id": model["id"], "name": model["name"], "organization": model["organization"],
             **{k: model.get(k) for k in MODEL_FIELDS}, "profile": model["profile"],
             "harness": ",".join(sorted({r["harness"] for r in ranked_recs})),
             "provisional": ranked["samples"] < MIN_SAMPLES, **ranked, "profiles": profiles,
             "loopsbench": model["loopsbench"], "suites": suites}
    return entry, ranked_recs


def _assign_ranks(entries: list[dict], recs: dict[str, list[dict]]) -> None:
    """Sort by pass rate; an entry joins the current rank group while it is not separable from
    the group's leader (task-paired bootstrap of the pass-rate difference)."""
    entries.sort(key=lambda e: (-e["pass"]["rate"], e["stuck"]["rate"], e["id"]))
    by_task = {mid: report._by_task(rs, lambda r: r["success"]) for mid, rs in recs.items()}
    leader = None
    sizes: dict[int, int] = {}
    for i, e in enumerate(entries):
        if leader is not None:
            d = stats.paired_diff(by_task[leader["id"]], by_task[e["id"]])
            if not (d["n_tasks"] and d["lo"] <= 0 <= d["hi"]):
                leader = None
        if leader is None:
            leader = e
            e["rank"] = i + 1
        else:
            e["rank"] = leader["rank"]
        sizes[e["rank"]] = sizes.get(e["rank"], 0) + 1
    for e in entries:
        e["tied"] = sizes[e["rank"]] > 1


def build_board(results: Path | str, generated: str | None = None) -> dict:
    """The whole board as one JSON-serialisable dict (what the Space reads)."""
    results = Path(results)
    problems = submit.validate(results)
    if problems:
        raise ValueError("results are not valid:\n  " + "\n  ".join(problems))
    entries, recs = [], {}
    for d in model_dirs(results):
        entry, ranked_recs = _entry(submit.check_model(load_json(d / "model.json")), d)
        entries.append(entry)
        recs[entry["id"]] = ranked_recs
    _assign_ranks(entries, recs)
    generated = generated or dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    present = sorted({s["suite"] for e in entries for s in e["suites"]})
    board = {"name": BOARD_NAME, "generated_utc": generated, "edition": load_json(results / submit.EDITION_FILE),
             "min_samples": MIN_SAMPLES, "entries": entries,
             "extra_suites": {name: EXTRA_SUITES.get(name, "") for name in present}}
    external = results / HARNESS_BOARD_FILE
    if external.is_file():
        board["harness_board"] = check_harness_board(load_json(external))
    compared = results / COMPARE_FILE
    if compared.is_file():
        from agent_loop_bench import harness_compare

        board["harness_compare"] = harness_compare.check(load_json(compared))
    local = results / LOCAL_RUNS_FILE
    if local.is_file():
        from agent_loop_bench import harbor_jobs

        board["harness_runs"] = harbor_jobs.check(load_json(local))
    return board


HARNESS_BOARD_FILE = "_external/harness-leaderboard.json"
#: Our own Harbor runs (``alb harness-board local``), shown under the Harness Leaderboard's numbers.
LOCAL_RUNS_FILE = "_external/terminal-bench-local.json"


#: Other harnesses against pi on the board's tasks (``alb harness-board compare``).
COMPARE_FILE = "_external/harness-compare.json"


def check_harness_board(summary: dict) -> dict:
    """Check the shape of ``alb harness-board summary`` output before it reaches the Space."""
    from agent_loop_bench.atif import _NAME

    rate_keys = ("tool_loop", "stuck", "pass")
    for b in summary.get("benchmarks", []):
        if not _NAME.match(str(b)):
            raise ValueError(f"{HARNESS_BOARD_FILE}: unexpected benchmark name {b!r}")
    for row in summary.get("harnesses", []):
        if not _NAME.match(str(row.get("harness"))):
            raise ValueError(f"{HARNESS_BOARD_FILE}: unexpected harness name {row.get('harness')!r}")
        for bench, cell in row.get("cells", {}).items():
            if bench not in summary["benchmarks"] or any(not isinstance(cell.get(k), dict) for k in rate_keys):
                raise ValueError(f"{HARNESS_BOARD_FILE}: malformed cell {row['harness']}/{bench}")
    return summary


def _how(x: dict) -> dict:
    """The provenance columns shared by the leaderboard and the profiles table."""
    bench = x.get("bench") or {}
    return {"sampling": json.dumps(x.get("sampling") or {}, sort_keys=True), "server": x.get("server"),
            "harness_version": x.get("harness_version"), "hardware": x.get("hardware"),
            "memory_gb": x.get("memory_gb"),
            "bench_version": bench.get("version"), "bench_commit": bench.get("commit"),
            "submitter": x.get("submitter"), "submitted": x.get("submitted")}


def _flat_rate(prefix: str, m: dict | None) -> dict:
    m = m or {}
    return {f"{prefix}_rate": m.get("rate"), f"{prefix}_k": m.get("k"), f"{prefix}_n": m.get("n"),
            f"{prefix}_lo": m.get("lo"), f"{prefix}_hi": m.get("hi")}


def _flat_edit(edit: dict | None) -> dict:
    """The dataset columns for a weight-edited model; all empty for an unedited one."""
    if not edit:
        return {"edited": False, "edit_method": None, "edit_layers": None, "edit_summary": None, "edit_report": None}
    layers = "; ".join(f"{c['module']}: {', '.join(map(str, c['layers']))}" for c in edit["changes"])
    return {"edited": True, "edit_method": edit["method"], "edit_layers": layers, "edit_summary": edit["summary"],
            "edit_report": edit.get("report")}


def leaderboard_rows(board: dict) -> list[dict]:
    rows = []
    for e in board["entries"]:
        lb = e["loopsbench"]
        rows.append({
            "rank": e["rank"], "tied": e["tied"], "provisional": e["provisional"],
            "model": e["name"], "model_id": e["id"], "organization": e["organization"],
            **_flat_rate("pass", e["pass"]), **_flat_rate("coding_pass", e["coding_pass"]),
            **_flat_rate("trap_pass", e["trap_pass"]), **_flat_rate("stuck", e["stuck"]),
            **_flat_rate("any_loop", e["loop"]), **_flat_rate("not_finished", e["not_finished"]),
            "attempts": e["n"], "tasks": e["tasks"], "samples": e["samples"],
            "steps_median": float(e["steps_median"]), "completion_tokens_mean": e["completion_tokens_mean"],
            "reasoning_chars_mean": e["reasoning_chars_mean"], "seconds_mean": e["seconds_mean"],
            **_flat_reasoning(e),
            "malformed_call_rate": e["malformed_call_rate"], "sandboxed_frac": e["sandboxed_frac"],
            **{f"outcome_{k}": e["outcomes"][k] for k in OUTCOMES},
            "harness": e["harness"], "profile": e["profile"], **_how(e),
            "params_b": e["params_b"], "quant": e["quant"], "format": e["format"], "kind": e["kind"],
            "base_model": e["base_model"], "weights_repo": e["weights_repo"],
            "weights_file": e["weights_file"], "revision": e["revision"], "sha256": e["sha256"],
            "notes": e["notes"], **_flat_edit(e.get("edit")), "edition": board["edition"].get("id"),
            "loopsbench_status": lb["status"],
            **{f"loopsbench_{k}": lb.get(k) for k in LOOPSBENCH_FIELDS}})
    return rows


def task_rows(board: dict) -> list[dict]:
    return [{"model": e["name"], "model_id": e["id"], "kind": b["kind"], "name": b["name"],
             "attempts": b["n"], **_flat_rate("pass", b["pass"]), **_flat_rate("stuck", b["stuck"]),
             **_flat_rate("any_loop", b["loop"]), **_flat_rate("not_finished", b["not_finished"])}
            for e in board["entries"] for b in e["breakdown"]]


def profile_rows(board: dict) -> list[dict]:
    return [{"model": e["name"], "model_id": e["id"], "profile": p["profile"], "penalty": p["penalty"],
             "thinking": p["thinking"], "ranked": p["default"], "attempts": p["n"], "samples": p["samples"],
             **_flat_rate("pass", p["pass"]), **_flat_rate("coding_pass", p["coding_pass"]),
             **_flat_rate("trap_pass", p["trap_pass"]), **_flat_rate("stuck", p["stuck"]),
             **_flat_rate("any_loop", p["loop"]), **_flat_rate("not_finished", p["not_finished"]),
             "steps_median": float(p["steps_median"]), "completion_tokens_mean": p["completion_tokens_mean"],
             "reasoning_chars_mean": p["reasoning_chars_mean"], "seconds_mean": p["seconds_mean"],
             **_flat_reasoning(p),
             "sandboxed_frac": p["sandboxed_frac"], "quant": e["quant"], "base_model": e["base_model"], **_how(p)}
            for e in board["entries"] for p in e["profiles"]]


def suite_rows(board: dict) -> list[dict]:
    """Opt-in suite runs, one row per model and suite. They are not ranked."""
    return [{"model": e["name"], "model_id": e["id"], "suite": s["suite"], "harness": s["harness"],
             "provisional": s["provisional"], "attempts": s["n"], "tasks": s["tasks"], "samples": s["samples"],
             **_flat_rate("pass", s["pass"]), **_flat_rate("stuck", s["stuck"]),
             **_flat_rate("any_loop", s["loop"]), **_flat_rate("not_finished", s["not_finished"]),
             **{f"outcome_{k}": s["outcomes"][k] for k in OUTCOMES}, "quant": e["quant"], **_how(s)}
            for e in board["entries"] for s in e["suites"]]


def _flat_reasoning(cell: dict) -> dict:
    cap = cell.get("thinking_capped") or {}
    return {"reasoning_tokens_per_step": cell.get("reasoning_tokens_per_step"),
            "reasoning_tokens_step_max": cell.get("reasoning_tokens_step_max"),
            "reasoning_token_share": cell.get("reasoning_token_share"),
            "thinking_capped_attempts": cap.get("k"), "thinking_capped_steps": cap.get("steps")}


_LB_TYPES = {"reasoning_tokens_per_step": "int64", "reasoning_tokens_step_max": "int64",
             "reasoning_token_share": "float64", "thinking_capped_attempts": "int64",
             "thinking_capped_steps": "int64",
             "loopsbench_resolved": "int64", "loopsbench_tasks": "int64", "loopsbench_units_passed": "int64",
             "loopsbench_units": "int64", "params_b": "float64", "malformed_call_rate": "float64",
             "memory_gb": "float64"}


def _write_parquet(rows: list[dict], path: Path) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    cols = list(rows[0]) if rows else []
    arrays = []
    for c in cols:
        values = [r[c] for r in rows]
        if all(v is None for v in values):  # keep an all-empty column typed instead of "null"
            arrays.append(pa.array(values, type=pa.type_for_alias(_LB_TYPES.get(c, "string"))))
        else:
            arrays.append(pa.array(values))
    pq.write_table(pa.table(arrays, names=cols), path, compression="zstd")


def pct(m: dict | None) -> str:
    """A rate as ``65% [50–80] (55/84)``: the share, its 95 % interval, the counts behind it."""
    if not m or m.get("rate") is None:
        return "–"
    ci = f" [{100 * m['lo']:.0f}–{100 * m['hi']:.0f}]" if m.get("lo") is not None and m.get("hi") is not None else ""
    return f"{100 * m['rate']:.0f}%{ci} ({m['k']}/{m['n']})"


_pct = pct


def dataset_card(board: dict) -> str:
    ed = board["edition"]
    extra = suite_rows(board)
    lines = [
        "---", f"pretty_name: {BOARD_NAME}", "license: cc-by-4.0",
        "tags:", "- benchmark", "- leaderboard", "- agents", "- small-models", "- quantization",
        "configs:",
        "- config_name: leaderboard", "  data_files:", "  - split: test", "    path: leaderboard.parquet",
        "  default: true",
        "- config_name: tasks", "  data_files:", "  - split: test", "    path: tasks.parquet",
        "- config_name: profiles", "  data_files:", "  - split: test", "    path: profiles.parquet",
        *(["- config_name: suites", "  data_files:", "  - split: test", "    path: suites.parquet"]
          if extra else []),
        "---", "", f"# {BOARD_NAME}", "",
        f"How often small open models, quantized or not, finish agentic coding work instead of looping "
        f"or stalling inside a real agent harness ({ed.get('label', ed.get('id', ''))}).", "",
        "- `leaderboard`: one row per model under its ranked serving profile. Ranked by `pass_rate`; "
        "entries whose task-paired 95 % interval of the pass-rate difference includes zero share a rank.",
        "- `tasks`: pass and loop rates per coding task family, per language and per loop trap.",
        "- `profiles`: every run of every model: the same tasks under other sampling settings, each with "
        "its `sampling` JSON, `server`, `bench_version` and `bench_commit`.",
        "",
        "Built from the `results/` directory of https://github.com/pearsonkyle/agent-loop-bench, which is "
        "where results are contributed.",
        "",
        "`stuck` = still looping when the attempt was cut off. `any_loop` = a loop was detected at any "
        "point, recovered or not. `not_finished` = the agent did not end the attempt itself (turn cap, "
        "timeout, context overflow). Loop rates do not rank: a model that gives up at once never loops.",
        "",
        "Every rate comes with a 95 % interval (`*_lo`, `*_hi`; in the table below as `[low–high]`), from "
        "resampling whole tasks, because attempts on one task are not independent. Two rates whose "
        "intervals overlap are not shown to differ.",
        "",
        f"Entries with fewer than {board['min_samples']} samples per task are `provisional`. "
        "`loopsbench_*` records an optional, unranked result on Microsoft's LoopsBench "
        "(long-horizon tasks; `not_run` unless stated).",
        "", "## Board", "",
        "| Rank | Model | Pass | Coding | Traps | Stuck | Any loop | Not finished |",
        "|---|---|---|---|---|---|---|---|"]
    for e in board["entries"][:10]:
        mark = "=" if e["tied"] else ""
        name = e["name"] + (" (provisional)" if e["provisional"] else "")
        lines.append(f"| {mark}{e['rank']} | {name} | {_pct(e['pass'])} | {_pct(e['coding_pass'])} | "
                     f"{_pct(e['trap_pass'])} | {_pct(e['stuck'])} | {_pct(e['loop'])} | {_pct(e['not_finished'])} |")
    if extra:
        lines += ["", "## Other suites (not ranked)", "",
                  "`suites`: opt-in suites that are not part of the edition and do not affect ranks. "
                  f"Fewer than {board['min_samples']} samples per task is provisional.", ""]
        lines += [f"- `{name}`: {text}" for name, text in board["extra_suites"].items() if text]
        lines += ["", "| Model | Suite | Harness | Samples | Pass | Stuck | Any loop | Not finished |",
                  "|---|---|---|---|---|---|---|---|"]
        for e in board["entries"]:
            lines += [f"| {e['name']} | {s['suite']} | {s['harness']} | {s['samples']} | {_pct(s['pass'])} | "
                      f"{_pct(s['stuck'])} | {_pct(s['loop'])} | {_pct(s['not_finished'])} |" for s in e["suites"]]
    lines += ["", f"Generated {board['generated_utc']}.", ""]
    return "\n".join(lines)


def eval_yaml() -> str:
    tasks = "".join(f"- id: {t}\n  config: leaderboard\n  split: test\n"
                    for t in ("agent_loop_index", "coding", "traps"))
    return (f"name: {BOARD_NAME}\n"
            "description: Pass rate and loop rates of small open models on agentic coding tasks and loop traps,\n"
            "  run inside a real agent harness.\n"
            'evaluation_framework: "agent-loop-index"\n'
            f"tasks:\n{tasks}")


def write_dataset(board: dict, out: Path | str) -> Path:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    _write_parquet(leaderboard_rows(board), out / "leaderboard.parquet")
    _write_parquet(task_rows(board), out / "tasks.parquet")
    _write_parquet(profile_rows(board), out / "profiles.parquet")
    if suite_rows(board):
        _write_parquet(suite_rows(board), out / "suites.parquet")
    (out / "README.md").write_text(dataset_card(board))
    (out / "eval.yaml").write_text(eval_yaml())
    return out


def write_space(board: dict, out: Path | str) -> Path:
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for src in sorted(TEMPLATE_DIR.iterdir()):
        if src.is_file():
            shutil.copyfile(src, out / src.name)
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "index.json").write_text(json.dumps(board, indent=1, sort_keys=True) + "\n")
    return out


def publish(results: Path | str, out: Path | str, generated: str | None = None) -> dict:
    """Build the board from ``results`` and write ``<out>/dataset`` and ``<out>/space``."""
    board = build_board(results, generated)
    write_space(board, Path(out) / "space")
    write_dataset(board, Path(out) / "dataset")
    return board
