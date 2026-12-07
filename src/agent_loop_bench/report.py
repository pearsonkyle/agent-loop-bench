"""Aggregate attempt records into a summary, a markdown report and a model-vs-model comparison.

A record is one line of ``attempts.jsonl``: the attempt's identity (task, suite, harness, sample),
whether it passed, and the flat fields of :func:`agent_loop_bench.detectors.judge`.
Attempts that failed for infrastructure reasons are counted and left out of every rate.
"""
from __future__ import annotations

import collections
import json
import statistics
from collections.abc import Iterable
from pathlib import Path

from agent_loop_bench import stats
from agent_loop_bench.detectors import KINDS

SURVIVAL_AT = (10, 20, 40, 80)
# (metric, record -> 0/1). Rates with a task-clustered 95 % interval.
RATES = {
    "stuck": lambda r: r["stuck"],
    "loop": lambda r: r["loop"],
    "recovered": lambda r: r["recovered"],
    "tool_loop": lambda r: r["tool_loop"],
    "text_loop": lambda r: r["text_loop"],
    "not_finished": lambda r: r["ended"] != "finished",
    "turn_cap": lambda r: r["ended"] == "turn_cap",
    "timeout": lambda r: r["ended"] == "timeout",
    "context_overflow": lambda r: r["ended"] == "context_overflow",
    "length_capped": lambda r: r["length_capped"] > 0,
    "legacy_streak3": lambda r: r["legacy_streak3"],
    "pass": lambda r: r["success"],
}
LOWER_IS_BETTER = {k for k in RATES if k != "pass"}


def load_records(path: Path | str) -> list[dict]:
    """Records of an ``attempts.jsonl``; the last record wins for a repeated (task, harness, sample)."""
    out: dict[tuple, dict] = {}
    p = Path(path)
    if p.is_dir():
        p = p / "attempts.jsonl"
    with p.open() as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                out[(r["task"], r["harness"], r.get("sample", 0))] = r
    return list(out.values())


def _by_task(recs: Iterable[dict], fn) -> dict[str, list[float]]:
    out: dict[str, list[float]] = collections.defaultdict(list)
    for r in recs:
        out[r["task"]].append(float(bool(fn(r))))
    return out


def _aggregate(recs: list[dict], seed: int = 0) -> dict:
    infra = [r for r in recs if r["ended"] == "infra"]
    ok = [r for r in recs if r["ended"] != "infra"]
    out: dict = {"n": len(ok), "infra_excluded": len(infra), "tasks": len({r["task"] for r in ok})}
    if not ok:
        return out
    for name, fn in RATES.items():
        k = sum(bool(fn(r)) for r in ok)
        by_task = _by_task(ok, fn)
        mean, lo, hi = stats.cluster_bootstrap(by_task, seed=seed)
        if k in (0, len(ok)):
            # Resampling all-zero (or all-one) data returns a zero-width interval. "No loop in 120
            # attempts" does not show the rate is zero, so fall back to Wilson on the task count.
            lo, hi = stats.wilson(len(by_task) if k else 0, len(by_task))
        out[name] = {"rate": round(mean, 4), "k": k, "lo": round(lo, 4), "hi": round(hi, 4)}
    steps = sorted(r["steps"] for r in ok)
    out["steps_median"] = statistics.median(steps)
    out["steps_p90"] = steps[int(0.9 * (len(steps) - 1))]
    out["base_context_tokens_median"] = statistics.median(r.get("base_context_tokens", 0) for r in ok)
    out["peak_context_tokens_median"] = statistics.median(r.get("peak_context_tokens", 0) for r in ok)
    loopers = [r for r in ok if r["loop"]]
    out["onset_step_median"] = statistics.median(r["onset_step"] for r in loopers) if loopers else None
    fills = [r["onset_context_tokens"] / r["context_window"] for r in loopers
             if r.get("context_window") and r.get("onset_context_tokens") is not None]
    out["onset_context_fill_median"] = round(statistics.median(fills), 3) if fills else None
    out["wasted_step_frac"] = round(sum(r["looped_steps"] for r in ok) / max(1, sum(r["steps"] for r in ok)), 4)
    n_calls = sum(r.get("calls", 0) for r in ok)
    out["malformed_call_rate"] = round(sum(r.get("malformed_calls", 0) for r in ok) / n_calls, 4) if n_calls else None
    out["completion_tokens_mean"] = round(statistics.fmean(r.get("completion_tokens", 0) for r in ok))
    out["reasoning_chars_mean"] = round(statistics.fmean(r.get("reasoning_chars", 0) for r in ok))
    out.update(_reasoning(ok))
    out["aux_requests_mean"] = round(statistics.fmean(r.get("aux_requests", 0) for r in ok), 2)
    out["seconds_mean"] = round(statistics.fmean(r.get("seconds", 0) for r in ok), 1)
    n_err = sum(r["errors_followed"] for r in ok)
    out["repeat_after_error_rate"] = round(sum(r["repeat_after_error"] for r in ok) / n_err, 4) if n_err else None
    times = [r["onset_step"] if r["loop"] else r["steps"] for r in ok]
    out["loop_free_at"] = {str(k): v for k, v in stats.loop_free_survival(
        times, [r["loop"] for r in ok], SURVIVAL_AT).items()}
    out["kinds"] = {k: sum(k in r["kinds"] for r in ok) for k in KINDS}
    out["stuck_kinds"] = dict(collections.Counter(r["stuck_kind"] for r in ok if r["stuck"]))
    out["endings"] = dict(collections.Counter(r["ended"] for r in ok))
    return out


REASONING_KEYS = ("reasoning_steps", "reasoning_tokens", "reasoning_tokens_max", "thinking_capped")


def _reasoning(ok: list[dict]) -> dict:
    """How long the model reasons and how often it runs out of budget doing so.

    ``reasoning_tokens_per_step`` averages over the replies that reasoned at all (None when none
    did), ``reasoning_tokens_step_max`` is the longest single one, ``reasoning_token_share`` the
    part of all output tokens that was reasoning. ``thinking_capped`` counts attempts (``k`` of
    ``n``) and replies (``steps``) cut at the output-token limit while still reasoning. Everything
    is None for runs scored before these fields were recorded: unknown is not zero."""
    names = ("reasoning_tokens_per_step", "reasoning_tokens_step_max", "reasoning_token_share", "thinking_capped")
    if not ok or any(k not in r for r in ok for k in REASONING_KEYS):
        return dict.fromkeys(names)
    steps = sum(r["reasoning_steps"] for r in ok)
    tokens = sum(r["reasoning_tokens"] for r in ok)
    out_tokens = sum(r.get("completion_tokens", 0) for r in ok)
    return {
        "reasoning_tokens_per_step": round(tokens / steps) if steps else None,
        "reasoning_tokens_step_max": max(r["reasoning_tokens_max"] for r in ok) if steps else None,
        "reasoning_token_share": round(min(tokens / out_tokens, 1.0), 4) if steps and out_tokens else None,
        "thinking_capped": {"k": sum(r["thinking_capped"] > 0 for r in ok), "n": len(ok),
                            "steps": sum(r["thinking_capped"] for r in ok)},
    }


def reasoning_line(a: dict) -> str:
    """One sentence on reasoning for a report, or "" when the run did not reason or does not say."""
    if a.get("reasoning_tokens_per_step") is None:
        return ""
    cap = a["thinking_capped"]
    return (f"Reasoning: about {a['reasoning_tokens_per_step']} tokens per reply that reasoned "
            f"(longest {a['reasoning_tokens_step_max']}), {100 * a['reasoning_token_share']:.0f}% of all output tokens. "
            f"Ran out of thinking budget (reply cut at max_tokens before any answer or tool call) in "
            f"{cap['k']} of {cap['n']} attempts ({cap['steps']} replies).")


def summarize(recs: list[dict], label: str = "") -> dict:
    groups: dict[str, list[dict]] = collections.defaultdict(list)
    for r in recs:
        for g in ("all", f"harness={r['harness']}", f"suite={r.get('suite', '?')}"):
            groups[g].append(r)
        if r.get("trap"):
            groups[f"trap={r['trap']}"].append(r)
        if r.get("suite") == "fresh":
            for key in ("lang", "family"):
                if r.get(key):
                    groups[f"{key}={r[key]}"].append(r)
    return {"label": label, "groups": {g: _aggregate(v) for g, v in sorted(groups.items())}}


def _pct(m: dict | None, ci: bool = True) -> str:
    if not m:
        return "-"
    s = f"{100 * m['rate']:.1f}%"
    return f"{s} [{100 * m['lo']:.0f}, {100 * m['hi']:.0f}]" if ci else s


def markdown(summary: dict) -> str:
    """Report for one model: the headline table per harness and suite, then loop kinds and traps."""
    g = summary["groups"]
    lines = [f"# Agent loop benchmark: {summary.get('label') or 'model'}", "",
             "`stuck` = still looping when the run was cut off (the attempt that would have run forever). "
             "`loop` = any loop, including ones the model got out of. Brackets are 95 % intervals, "
             "resampled by task.", "",
             "| group | n | stuck | loop | not finished | pass | steps (median) | loop-free at 20 / 40 steps "
             "| context: start / peak (median tokens) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, v in g.items():
        if name.startswith(("trap=", "lang=", "family=")) or not v.get("n"):
            continue
        s = v["loop_free_at"]
        lines.append(f"| {name} | {v['n']} | {_pct(v['stuck'])} | {_pct(v['loop'])} | {_pct(v['not_finished'], False)} "
                     f"| {_pct(v['pass'], False)} | {v['steps_median']:g} | {s['20']:.2f} / {s['40']:.2f} "
                     f"| {v['base_context_tokens_median']:.0f} / {v['peak_context_tokens_median']:.0f} |")
    a = g.get("all") or {}
    if a.get("n"):
        lines += ["", f"Attempts: {a['n']} on {a['tasks']} tasks ({a['infra_excluded']} infra failures excluded). "
                      f"Steps spent inside loops: {100 * a['wasted_step_frac']:.1f}%. "
                      f"Loop onset (median step): {'n/a' if a['onset_step_median'] is None else a['onset_step_median']}. "
                      f"Endings: {a['endings']}.", "",
                  "| loop kind | attempts with it | attempts stuck in it |", "|---|---|---|"]
        lines += [f"| {k} | {a['kinds'][k]} | {a['stuck_kinds'].get(k, 0)} |" for k in KINDS]
        lines += ["", f"Old scorecard rule (3 identical calls in a row, results ignored): {_pct(a['legacy_streak3'])}. "
                      f"Responses cut at max_tokens in {_pct(a['length_capped'], False)} of attempts."]
        if reasoning_line(a):
            lines += ["", reasoning_line(a)]
    traps = {k[5:]: v for k, v in g.items() if k.startswith("trap=") and v.get("n")}
    if traps:
        lines += ["", "| trap | n | stuck | loop | pass |", "|---|---|---|---|---|"]
        lines += [f"| {k} | {v['n']} | {_pct(v['stuck'], False)} | {_pct(v['loop'], False)} | {_pct(v['pass'], False)} |"
                  for k, v in traps.items()]
    for key, title in (("lang", "language"), ("family", "task family")):
        rows = {k[len(key) + 1:]: v for k, v in g.items() if k.startswith(key + "=") and v.get("n")}
        if rows:
            lines += ["", f"| {title} (fresh suite) | n | pass | stuck | loop |", "|---|---|---|---|---|"]
            lines += [f"| {k} | {v['n']} | {_pct(v['pass'], False)} | {_pct(v['stuck'], False)} | "
                      f"{_pct(v['loop'], False)} |" for k, v in rows.items()]
    for u in summary.get("unsupported") or []:
        lines += ["", f"Not run: harness `{u['harness']}` cannot run {len(u['tasks'])} of the selected tasks "
                      f"({u['reason']}). They have no attempts and count in no rate above."]
    return "\n".join(lines) + "\n"


def matrix_markdown(label: str, cells: dict[str, dict]) -> str:
    """One row per serving profile (``cells``: profile name -> summary), then pass rate by language
    and by task family. This is the table that shows what a penalty costs, not only what it fixes."""
    def col(v: dict, m: str) -> str:
        return f"{100 * v[m]['rate']:.0f}% ({v[m]['k']}/{v['n']})" if v.get("n") else "-"

    lines = [f"# Serving matrix: {label}", "",
             "Same tasks, same seeds per attempt; only the request fields of the profile change. "
             "`stuck` = still looping at the cut-off, `malformed` = tool calls whose arguments are not valid JSON, "
             "`reasoning` = mean characters of reasoning per attempt (0 means thinking was really off), "
             "`think tok/reply` = reasoning tokens per reply that reasoned, `out of budget` = attempts with a reply "
             "cut at max_tokens while still reasoning.", "",
             "| profile | n | pass | stuck | any loop | not finished | malformed | steps | out tokens | reasoning "
             "| think tok/reply | out of budget | s/attempt |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for name, s in cells.items():
        v = s["groups"].get("all") or {}
        if not v.get("n"):
            continue
        mal = "-" if v["malformed_call_rate"] is None else f"{100 * v['malformed_call_rate']:.1f}%"
        lines.append(f"| {name} | {v['n']} | {col(v, 'pass')} | {col(v, 'stuck')} | {col(v, 'loop')} | "
                     f"{col(v, 'not_finished')} | {mal} | {v['steps_median']:g} | {v['completion_tokens_mean']} | "
                     f"{v['reasoning_chars_mean']} | "
                     f"{'-' if v.get('reasoning_tokens_per_step') is None else v['reasoning_tokens_per_step']} | "
                     f"{'-' if v.get('thinking_capped') is None else str(v['thinking_capped']['k']) + '/' + str(v['n'])} | "
                     f"{v['seconds_mean']} |")
    for prefix, title in (("suite=", "suite"), ("lang=", "language (fresh suite)"), ("family=", "task family (fresh suite)")):
        keys = sorted({k for s in cells.values() for k, v in s["groups"].items() if k.startswith(prefix) and v.get("n")})
        if not keys:
            continue
        lines += ["", f"Pass rate by {title}:", "", "| profile | " + " | ".join(k[len(prefix):] for k in keys) + " |",
                  "|---|" + "---|" * len(keys)]
        for name, s in cells.items():
            vals = [s["groups"].get(k) or {} for k in keys]
            lines.append(f"| {name} | " + " | ".join(f"{v['pass']['k']}/{v['n']}" if v.get("n") else "-" for v in vals) + " |")
    return "\n".join(lines) + "\n"


def compare(by_label: dict[str, list[dict]], baseline: str, metrics: tuple[str, ...] = ("stuck", "loop", "not_finished", "pass"),
            harness: str | None = None) -> dict:
    """Each model against ``baseline`` on the tasks both ran, paired by task (bootstrap over tasks)."""
    def keep(recs: list[dict]) -> list[dict]:
        return [r for r in recs if r["ended"] != "infra" and (harness is None or r["harness"] == harness)]

    base = keep(by_label[baseline])
    out: dict = {"baseline": baseline, "harness": harness, "models": {}}
    for label, recs in by_label.items():
        if label == baseline:
            continue
        row = {}
        for m in metrics:
            d = stats.paired_diff(_by_task(base, RATES[m]), _by_task(keep(recs), RATES[m]))
            if d["n_tasks"]:
                worse = d["lo"] > 0 if m in LOWER_IS_BETTER else d["hi"] < 0
                better = d["hi"] < 0 if m in LOWER_IS_BETTER else d["lo"] > 0
                d["verdict"] = "worse" if worse else ("better" if better else "no clear difference")
            row[m] = d
        out["models"][label] = row
    return out


def compare_markdown(cmp: dict) -> str:
    scope = f" ({cmp['harness']})" if cmp.get("harness") else ""
    lines = [f"# Loop benchmark: comparison against `{cmp['baseline']}`{scope}", "",
             "Difference = model - baseline in percentage points, on the tasks both ran; "
             "95 % interval from resampling tasks.", "",
             "| model | metric | baseline | model | difference | verdict |", "|---|---|---|---|---|---|"]
    for label, row in cmp["models"].items():
        for m, d in row.items():
            if not d["n_tasks"]:
                lines.append(f"| {label} | {m} | - | - | no shared tasks | - |")
                continue
            lines.append(f"| {label} | {m} | {100 * d['a']:.1f}% | {100 * d['b']:.1f}% | "
                         f"{100 * d['diff']:+.1f} [{100 * d['lo']:+.1f}, {100 * d['hi']:+.1f}] | {d['verdict']} |")
    return "\n".join(lines) + "\n"
