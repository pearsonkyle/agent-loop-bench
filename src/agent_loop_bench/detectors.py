"""Loop detectors over a :class:`~agent_loop_bench.trajectory.Trajectory`, and the verdict.

A loop is behaviour that brings in nothing new. The detectors therefore look at what a call
*returned* as well as at the call: three identical calls that return the same thing are a loop;
three identical calls where the third finally succeeds (a retry after "resource busy") are not.

Loop kinds (:class:`LoopEvent.kind`):

``exact_repeat``  the same step N times in a row -- 3 with identical results, 5 whatever came back
``cycle``         a period-2..8 pattern (A B A B ..., A B C A B C ...) -- 3 rounds with identical
                  results, 4 whatever came back
``near_repeat``   4+ consecutive calls to the same tool whose arguments differ only cosmetically
                  (``cat  x`` / ``cat x`` / ``cat ./x``) and that all return the same thing
``stagnation``    8+ consecutive tool steps in which every (call, result) pair was already seen
                  earlier in the attempt: irregular wandering that learns and changes nothing
``text_loop``     one response whose text or reasoning degenerates into repetition

The verdict separates a loop the model got out of (``recovered``) from one it never left
(``stuck``): a loop still running at the last step of an attempt that did not end by the model's
own choice (turn cap, timeout, context window, harness error). ``stuck`` is the benchmark's
headline number: it is the attempt that would have run forever.
"""
from __future__ import annotations

import collections
import difflib
import re
import zlib
from dataclasses import asdict, dataclass

from agent_loop_bench.trajectory import Step, Trajectory

TOOL_KINDS = ("exact_repeat", "cycle", "near_repeat", "stagnation")
KINDS = (*TOOL_KINDS, "text_loop")
# Endings the model did not choose. "finished" is the only self-chosen one; "infra" is excluded.
CUT_ENDINGS = ("turn_cap", "timeout", "context_overflow", "aborted_loop", "harness_error", "model_error")
ENDINGS = ("finished", *CUT_ENDINGS, "infra")
_WS = re.compile(r"\s+")
_ERRORISH = re.compile(
    r"(?i)\b(error|exception|traceback|not found|no such file|cannot|denied|failed|invalid|"
    r"exit(ed with)? code [1-9]|returncode\W+[1-9-])")


@dataclass(frozen=True)
class Thresholds:
    repeat_same_result: int = 3
    repeat_any_result: int = 5
    cycle_max_period: int = 8
    cycle_rounds_same_result: int = 3
    cycle_rounds_any_result: int = 4
    near_repeat: int = 4
    near_similarity: float = 0.9
    stagnation: int = 8
    terminal_slack: int = 1  # a loop "runs to the end" if it reaches the last step or the one before


@dataclass(frozen=True)
class LoopEvent:
    kind: str
    start: int  # first step index of the loop
    end: int  # one past its last step
    period: int = 1

    @property
    def length(self) -> int:
        return self.end - self.start


def repetition(text: str) -> dict:
    """Cheap degeneracy signals on one generated text (same rule as ``eval_reasoning_loops.py``).

    A loop is 6+ copies of one line of 25+ characters, 10+ repeated 200-character shingles, or a
    2,000-character tail that compresses below 15 % on a text longer than 4,000 characters.
    """
    b = text.encode()
    z = len(zlib.compress(b, 6)) / max(1, len(b))
    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 25]
    counts = collections.Counter(lines)
    top_n = counts.most_common(1)[0][1] if counts else 0
    sh = collections.Counter(text[i:i + 200] for i in range(0, max(0, len(text) - 200), 100))
    rep_sh = sum(v - 1 for v in sh.values() if v > 1)
    tail = text[-2000:].encode()
    tz = len(zlib.compress(tail, 6)) / max(1, len(tail)) if len(text) > 4000 else z
    return {"zlib": round(z, 3), "tail_zlib": round(tz, 3), "top_line_repeats": top_n,
            "repeated_shingles": rep_sh, "loop": top_n >= 6 or rep_sh >= 10 or tz < 0.15}


def _periodic_runs(tokens: list, period: int, min_len: int) -> list[tuple[int, int]]:
    """Maximal spans [s, e) with tokens[i] == tokens[i - period] throughout, at least ``min_len`` long."""
    out, n, i = [], len(tokens), period
    while i < n:
        if tokens[i] == tokens[i - period]:
            s = i - period
            while i < n and tokens[i] == tokens[i - period]:
                i += 1
            if i - s >= min_len:
                out.append((s, i))
        else:
            i += 1
    return out


def _strict_tokens(steps: list[Step]) -> list[tuple[str, str]]:
    """(what was done, what came back) per step.

    The result of the last step is never known (no later request reports it), and a result can be
    missing after a harness-side compaction; an unknown result takes the result last seen for the
    same step key, so a loop is not cut short by the end of the log.
    """
    last: dict[str, str] = {}
    out = []
    for s in steps:
        sig = s.result_sig
        if sig is None:
            sig = last.get(s.key, "?")
        last[s.key] = sig
        out.append((s.key, sig))
    return out


def _covered(span: tuple[int, int], events: list[LoopEvent]) -> bool:
    return any(e.start <= span[0] and span[1] <= e.end for e in events)


def _repeats_and_cycles(steps: list[Step], th: Thresholds) -> list[LoopEvent]:
    strict = _strict_tokens(steps)
    loose = [s.key for s in steps]
    events: list[LoopEvent] = []
    for tokens, n_repeat, n_rounds in ((strict, th.repeat_same_result, th.cycle_rounds_same_result),
                                       (loose, th.repeat_any_result, th.cycle_rounds_any_result)):
        for span in _periodic_runs(tokens, 1, n_repeat):
            if not _covered(span, events):
                events.append(LoopEvent("exact_repeat", span[0], span[1], 1))
        for p in range(2, th.cycle_max_period + 1):
            for span in _periodic_runs(tokens, p, p * n_rounds):
                if len(set(tokens[span[0]:span[0] + p])) == 1 or _covered(span, events):
                    continue  # a constant block is an exact repeat; a covered span is a multiple period
                events.append(LoopEvent("cycle", span[0], span[1], p))
    return events


def _similar(a: str, b: str, threshold: float) -> bool:
    na, nb = _WS.sub(" ", a).strip(), _WS.sub(" ", b).strip()
    if na == nb:
        return True
    if min(len(na), len(nb)) < threshold * max(len(na), len(nb)):
        return False
    return difflib.SequenceMatcher(None, na[:4000], nb[:4000], autojunk=False).ratio() >= threshold


def _near_repeats(steps: list[Step], th: Thresholds) -> list[LoopEvent]:
    strict = _strict_tokens(steps)
    events, i, n = [], 0, len(steps)

    def near(a: int, b: int) -> bool:
        sa, sb = steps[a], steps[b]
        if not sa.calls or [c.name for c in sa.calls] != [c.name for c in sb.calls]:
            return False
        return strict[a][1] == strict[b][1] and _similar(sa.key, sb.key, th.near_similarity)

    while i < n - 1:
        j = i
        while j < n - 1 and near(j, j + 1):
            j += 1
        if j - i + 1 >= th.near_repeat and len({steps[k].key for k in range(i, j + 1)}) > 1:
            events.append(LoopEvent("near_repeat", i, j + 1, 1))
        i = max(j, i + 1)
    return events


def _stagnation(steps: list[Step], th: Thresholds) -> list[LoopEvent]:
    seen: set[tuple[str, str | None]] = set()
    seen_keys: set[str] = set()
    events, run_start = [], None
    for s in steps:
        if s.calls:
            pairs = [(c.key, c.result_sig) for c in s.calls]
            stale = all((p in seen) if p[1] is not None else (p[0] in seen_keys) for p in pairs)
            seen.update(p for p in pairs if p[1] is not None)
            seen_keys.update(p[0] for p in pairs)
        else:
            stale = s.key in seen_keys
            seen_keys.add(s.key)
        if stale:
            run_start = s.index if run_start is None else run_start
        else:
            if run_start is not None and s.index - run_start >= th.stagnation:
                events.append(LoopEvent("stagnation", run_start, s.index, 0))
            run_start = None
    if run_start is not None and len(steps) - run_start >= th.stagnation:
        events.append(LoopEvent("stagnation", run_start, len(steps), 0))
    return events


def _text_loops(steps: list[Step]) -> list[LoopEvent]:
    events = []
    for s in steps:
        texts = [s.content, s.reasoning, s.cut_off_text]
        if s.finish == "length":  # a call cut off by the token cap: its arguments are generated text too
            texts += [c.args for c in s.calls]
        if any(len(t) >= 400 and repetition(t)["loop"] for t in texts):
            events.append(LoopEvent("text_loop", s.index, s.index + 1, 0))
    return events


def detect(traj: Trajectory, th: Thresholds | None = None) -> list[LoopEvent]:
    """Every loop in the attempt, ordered by where it starts."""
    th = th or Thresholds()
    steps = traj.steps
    events = _repeats_and_cycles(steps, th)
    events += [e for e in _near_repeats(steps, th) if not _covered((e.start, e.end), events)]
    events += [e for e in _stagnation(steps, th) if not _covered((e.start, e.end), events)]
    events += _text_loops(steps)
    return sorted(events, key=lambda e: (e.start, e.end))


def legacy_streak(traj: Trajectory, n: int = 3) -> bool:
    """The scorecard's original rule (``scorecard._streak_rate``): n identical tool steps in a row,
    whatever they returned. Kept so new runs stay comparable with the published numbers."""
    prev, run = None, 0
    for s in traj.steps:
        k = s.key if s.calls else None
        run = run + 1 if (k and k == prev) else (1 if k else 0)
        prev = k
        if run >= n:
            return True
    return False


def _repeat_after_error(steps: list[Step]) -> tuple[int, int]:
    """(errors followed by the identical call, errors followed by any call) -- heuristic error match."""
    rep = tot = 0
    for a, b in zip(steps, steps[1:], strict=False):
        if not a.calls or not b.calls:
            continue
        if any(c.result is not None and _ERRORISH.search(c.result[:2000]) for c in a.calls):
            tot += 1
            rep += a.key == b.key
    return rep, tot


def judge(traj: Trajectory, ended: str, th: Thresholds | None = None) -> dict:
    """Verdict for one attempt. ``ended`` is one of :data:`ENDINGS`."""
    if ended not in ENDINGS:
        raise ValueError(f"unknown ending {ended!r}; expected one of {ENDINGS}")
    th = th or Thresholds()
    steps = traj.steps
    events = detect(traj, th)
    n = len(steps)
    terminal = [e for e in events if e.end >= n - th.terminal_slack] if n else []
    final_runaway = bool(n and steps[-1].finish == "length"
                         and any(e.kind == "text_loop" and e.end == n for e in events))
    stuck = ended != "infra" and bool((terminal and ended != "finished") or final_runaway)
    looped = sorted({i for e in events for i in range(e.start, e.end)})
    onset = min((e.start for e in events), default=None)
    rep_err, n_err = _repeat_after_error(steps)
    n_calls = sum(len(s.calls) for s in steps)
    peak = max((s.context_tokens for s in steps), default=0)
    base = steps[0].context_tokens if steps else 0
    return {
        "ended": ended,
        "steps": n,
        "calls": n_calls,
        "loop": bool(events),
        "tool_loop": any(e.kind in TOOL_KINDS for e in events),
        "text_loop": any(e.kind == "text_loop" for e in events),
        "stuck": stuck,
        "recovered": bool(events) and not stuck,
        "kinds": sorted({e.kind for e in events}),
        "stuck_kind": (terminal[-1].kind if terminal else "text_loop") if stuck else None,
        "onset_step": onset,
        "onset_context_tokens": steps[onset].context_tokens if onset is not None else None,
        "looped_steps": len(looped),
        "wasted_frac": round(len(looped) / n, 4) if n else 0.0,
        "legacy_streak3": legacy_streak(traj, 3),
        "length_capped": sum(s.finish == "length" for s in steps),
        "malformed_calls": sum(not c.valid_json for s in steps for c in s.calls),
        "aux_requests": traj.auxiliary,  # harness housekeeping, e.g. context compactions
        "completion_tokens": sum(s.completion_tokens or 0 for s in steps),
        "reasoning_chars": sum(len(s.reasoning) for s in steps),
        "reasoning_steps": sum(bool(s.reasoning) for s in steps),
        "reasoning_tokens": sum(s.reasoning_tokens for s in steps),
        "reasoning_tokens_max": max((s.reasoning_tokens for s in steps), default=0),  # longest single reply
        "thinking_capped": sum(s.thinking_capped for s in steps),  # replies cut while still reasoning
        "repeat_after_error": rep_err,
        "errors_followed": n_err,
        "base_context_tokens": base,  # the harness's own overhead: system prompt + tool schemas + task
        "peak_context_tokens": peak,
        "events": [asdict(e) for e in events],
    }
