"""A session monitor: how likely is the next step to be wasted, or the session to be lost?

The benchmark's verdicts are passed after an attempt ends. A harness wants to know *during* a
session, early enough to do something about it (re-prompt, trim the context, hand over, stop).
This module fits a small classifier for that on finished benchmark runs and scores new ones.

It looks only at what a harness can count for itself, the calls made so far and what came back,
so it needs no access to the model and the same code serves every model, quantization and
harness. Nothing here is specific to one of them: a monitor is fitted on whatever run directories
it is given and saved as plain JSON together with what it was fitted on and how well it did on
tasks it had not seen.

Two things it can predict (``TARGETS``):

    churn  the step about to be taken reissues a call made earlier in the session and gets the
           same result as last time. Wider than the detectors' loops: a model bouncing between a
           few commands wastes its turns without tripping any of them
    lost   the session ends by running out of turns or time, or stuck in a loop, instead of by
           the model's own choice

Features describe the session *before* the step (:data:`FEATURES`), never the step's own reply,
which is what ``churn`` is about. Held-out numbers come from folds that keep every task whole: the
same task appears under every profile and sample, and a split through it would let the classifier
recognise the task instead of the behaviour.

Standard library only, like the rest of the package.
"""
from __future__ import annotations

import json
import math
import random
from collections.abc import Iterable, Sequence
from pathlib import Path
from statistics import median

from agent_loop_bench.trajectory import Step, from_proxy_log

FORMAT = 1  # of the saved monitor; bump when FEATURES or their meaning change
TARGETS = ("churn", "lost")
#: Attempt endings that mean the session was lost without the model deciding to stop.
LOST_ENDINGS = frozenset({"turn_cap", "timeout"})
#: ``futile_recent`` counts over this many most recent steps.
WINDOW = 4
FEATURES = ("step", "log_prompt_tokens", "futile_so_far", "futile_recent", "revisits_so_far",
            "since_new_call", "distinct_calls")
#: The part of FEATURES that only says how far into the session the step is. A monitor has to beat
#: a classifier on these alone, since trouble simply comes later than the start.
POSITION = ("step", "log_prompt_tokens")
THRESHOLDS = (0.5, 0.7, 0.9)
#: Below these the held-out AUROC is mostly noise. A rule of thumb, not a power calculation: what
#: has to carry over is the task, and each fold needs a few tasks of either kind.
MIN_ATTEMPTS = 30
MIN_TASKS = 10


class SessionHistory:
    """What has happened in one session so far. Call :meth:`features` before a step, then
    :meth:`observe` with the step once its tool results are known."""

    def __init__(self) -> None:
        self._last_result: dict[str, str | None] = {}  # call -> what it returned the last time
        self._futile: list[bool] = []
        self._revisits = 0
        self._distinct = 0
        self._since_new = 0

    def classify(self, step: Step) -> tuple[bool, bool]:
        """(revisit, futile) of ``step`` against the session so far. A revisit makes calls and
        every one was made before; it is futile when each returned what it returned last time."""
        if not step.calls:
            return False, False
        revisit = all(c.key in self._last_result for c in step.calls)
        futile = revisit and all(c.result_sig is not None and c.result_sig == self._last_result[c.key]
                                 for c in step.calls)
        return revisit, futile

    def features(self, prompt_tokens: int) -> list[float]:
        """The row of :data:`FEATURES` for the step about to be taken."""
        return [float(len(self._futile)), math.log1p(max(prompt_tokens, 0)), float(sum(self._futile)),
                float(sum(self._futile[-WINDOW:])), float(self._revisits), float(self._since_new),
                float(self._distinct)]

    def observe(self, step: Step) -> tuple[bool, bool]:
        """Record a finished step; returns its (revisit, futile)."""
        revisit, futile = self.classify(step)
        for c in step.calls:
            self._last_result[c.key] = c.result_sig
        self._futile.append(futile)
        self._revisits += revisit
        new = bool(step.calls) and not revisit
        self._distinct += new
        self._since_new = 0 if new else self._since_new + 1
        return revisit, futile


def rows_from_trajectory(traj: dict) -> list[dict]:
    """One row per step of a saved attempt: its features and what became of it."""
    ended = str(traj.get("ended", ""))
    lost: bool | None = True if ended in LOST_ENDINGS or traj.get("stuck") else (False if ended == "finished" else None)
    steps = from_proxy_log(traj.get("proxy_log") or []).steps
    history = SessionHistory()
    rows = []
    for s in steps:
        x = history.features(s.context_tokens)
        revisit, futile = history.observe(s)
        rows.append({"attempt": str(traj.get("attempt")), "task": str(traj.get("task")),
                     "profile": str(traj.get("label", "")), "harness": str(traj.get("harness", "")),
                     "step": s.index, "n_steps": len(steps), "x": x, "revisit": revisit, "churn": futile,
                     "lost": lost})
    return rows


def load_rows(*run_dirs: Path | str) -> list[dict]:
    """Rows from every ``trajectories/*.json`` under the given run directories."""
    rows: list[dict] = []
    for run in run_dirs:
        files = sorted(Path(run).glob("trajectories/*.json"))
        if not files:
            raise FileNotFoundError(f"{run}: no trajectories/*.json (is this a run directory?)")
        for f in files:
            rows += rows_from_trajectory(json.loads(f.read_text()))
    return rows


def auc(scores: Sequence[float], y: Sequence[bool]) -> float | None:
    """Area under the ROC curve, ties counted half; None when a class is missing."""
    n_pos = sum(1 for v in y if v)
    n_neg = len(y) - n_pos
    if not n_pos or not n_neg:
        return None
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    rank_sum = 0.0
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        mid = (i + j) / 2 + 1  # mean rank of the tied block
        rank_sum += mid * sum(1 for k in order[i:j + 1] if y[k])
        i = j + 1
    return (rank_sum - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg)


def group_folds(groups: Sequence[str], y: Sequence[bool], k: int, seed: int) -> list[list[int]]:
    """``k`` folds of row indices that never split a group, positives spread as evenly as the
    groups allow."""
    names = sorted(set(groups))
    if len(names) < k:
        raise ValueError(f"{len(names)} group(s) cannot make {k} folds")
    idx: dict[str, list[int]] = {n: [] for n in names}
    for i, g in enumerate(groups):
        idx[g].append(i)
    random.Random(seed).shuffle(names)
    names.sort(key=lambda n: -sum(1 for i in idx[n] if y[i]))  # stable: ties keep the shuffled order
    folds: list[list[int]] = [[] for _ in range(k)]
    pos = [0] * k
    for n in names:
        j = min(range(k), key=lambda f: (pos[f], len(folds[f])))
        folds[j] += idx[n]
        pos[j] += sum(1 for i in idx[n] if y[i])
    return [sorted(f) for f in folds]


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve ``a x = b`` by Gaussian elimination with partial pivoting."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(m[r][c]))
        m[c], m[p] = m[p], m[c]
        for r in range(c + 1, n):
            f = m[r][c] / m[c][c]
            if f:
                for j in range(c, n + 1):
                    m[r][j] -= f * m[c][j]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][j] * x[j] for j in range(r + 1, n))) / m[r][r]
    return x


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def _scale(x: Sequence[Sequence[float]]) -> tuple[list[float], list[float]]:
    n, d = len(x), len(x[0])
    mean = [sum(r[j] for r in x) / n for j in range(d)]
    sd = [math.sqrt(sum((r[j] - mean[j]) ** 2 for r in x) / n) + 1e-6 for j in range(d)]
    return mean, sd


def _logistic(x: Sequence[Sequence[float]], y: Sequence[bool], l2: float, iters: int = 25) -> dict:
    """L2-regularised logistic regression on standardised columns, classes weighted to balance
    (so the output is a risk at even odds, not the base rate). Newton's method."""
    mean, sd = _scale(x)
    d = len(mean)
    z = [[(r[j] - mean[j]) / sd[j] for j in range(d)] + [1.0] for r in x]
    n_pos = sum(1 for v in y if v)
    w_pos, w_neg = 0.5 * len(y) / max(n_pos, 1), 0.5 * len(y) / max(len(y) - n_pos, 1)
    w = [0.0] * (d + 1)
    for _ in range(iters):
        grad = [l2 * w[j] if j < d else 0.0 for j in range(d + 1)]
        hess = [[(l2 if i == j and i < d else 0.0) + (1e-8 if i == j else 0.0) for j in range(d + 1)]
                for i in range(d + 1)]
        for row, label in zip(z, y, strict=True):
            p = _sigmoid(sum(a * b for a, b in zip(row, w, strict=True)))
            sw = w_pos if label else w_neg
            g, h = sw * (p - label), sw * p * (1 - p)
            for i in range(d + 1):
                grad[i] += g * row[i]
                hi = h * row[i]
                for j in range(i, d + 1):
                    hess[i][j] += hi * row[j]
        for i in range(d + 1):
            for j in range(i):
                hess[i][j] = hess[j][i]
        step = _solve(hess, grad)
        w = [a - b for a, b in zip(w, step, strict=True)]
        if max(abs(s) for s in step) < 1e-6:
            break
    return {"mean": mean, "sd": sd, "weights": w[:-1], "bias": w[-1]}


def _raw_risk(fitted: dict, x: Sequence[float]) -> float:
    z = fitted["bias"] + sum(w * (v - m) / s for w, v, m, s in
                             zip(fitted["weights"], x, fitted["mean"], fitted["sd"], strict=True))
    return _sigmoid(z)


def risk(model: dict, x: Sequence[float]) -> float:
    """Risk in 0..1 for one feature row (in the order of ``model["features"]``). 0.5 is even odds
    between the classes however rare the positive one was in the runs the monitor was fitted on."""
    return _raw_risk(model, x)


def _held_out(x: list[list[float]], y: list[bool], folds: list[list[int]], l2: float) -> list[float]:
    scores = [0.0] * len(y)
    for f in folds:
        inside = set(f)
        train = [i for i in range(len(y)) if i not in inside]
        fitted = _logistic([x[i] for i in train], [y[i] for i in train], l2)
        for i in f:
            scores[i] = _raw_risk(fitted, x[i])
    return scores


def _labelled(rows: Iterable[dict], target: str) -> list[dict]:
    if target not in TARGETS:
        raise ValueError(f"unknown target {target!r}; expected one of {TARGETS}")
    return [r for r in rows if r[target] is not None]


def fit(rows: Sequence[dict], target: str = "churn", *, folds: int = 5, seed: int = 0, l2: float = 1.0) -> dict:
    """Fit a monitor for ``target`` and report how it did on tasks held out of the fit.

    Returns plain JSON: the classifier (``features``, ``mean``, ``sd``, ``weights``, ``bias``),
    ``cv_auc`` (held-out AUROC, folds by task), ``position_auc`` (the same for step number and
    prompt size alone), what it was fitted on, and ``short_of``: empty when the runs held enough
    attempts and tasks for those numbers to mean something, else what was missing."""
    kept = _labelled(rows, target)
    y = [bool(r[target]) for r in kept]
    n_pos = sum(y)
    if not n_pos or n_pos == len(y):
        raise ValueError(f"cannot fit {target}: {n_pos} positive step(s) of {len(y)}")
    x = [list(r["x"]) for r in kept]
    tasks = [r["task"] for r in kept]
    k = min(folds, len(set(tasks)))
    if k < 2:
        raise ValueError("cannot hold tasks out: the runs cover a single task")
    parts = group_folds(tasks, y, k, seed)
    cols = [FEATURES.index(f) for f in POSITION]
    pos_attempts = {r["attempt"] for r in kept if r[target]}
    pos_tasks = {r["task"] for r in kept if r[target]}
    # churn is a property of a step, so an attempt with one churn step also has negatives; lost is
    # a property of the attempt, so the negatives need attempts of their own
    neg_attempts = {r["attempt"] for r in kept if not r[target]} if target == "lost" else None
    have = {"positive_attempts": (len(pos_attempts), MIN_ATTEMPTS), "positive_tasks": (len(pos_tasks), MIN_TASKS)}
    if neg_attempts is not None:
        have["negative_attempts"] = (len(neg_attempts), MIN_ATTEMPTS)
    model = _logistic(x, y, l2)
    model.update({
        "short_of": {k: {"have": n, "need": need} for k, (n, need) in have.items() if n < need},
        "format": FORMAT, "target": target, "features": list(FEATURES), "l2": l2, "folds": k, "seed": seed,
        "n": len(y), "n_pos": n_pos, "tasks": len(set(tasks)), "attempts": len({r["attempt"] for r in kept}),
        "positive_attempts": len(pos_attempts), "positive_tasks": len(pos_tasks),
        "trained_on": sorted({r["profile"] for r in kept}), "harnesses": sorted({r["harness"] for r in kept}),
        "cv_auc": auc(_held_out(x, y, parts, l2), y),
        "position_auc": auc(_held_out([[r[c] for c in cols] for r in x], y, parts, l2), y),
    })
    return model


def alerts(model: dict, rows: Sequence[dict], thresholds: Sequence[float] = THRESHOLDS) -> list[dict]:
    """What raising an alert at the first step whose risk reaches each threshold would have done,
    counted per attempt: ``caught`` is the share of lost attempts alerted on, ``median_steps_left``
    how many steps those still had to run (the room to intervene), ``false_alarms`` the share of
    attempts the model ended itself that were alerted on anyway. Attempts with another ending
    count in neither."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(r["attempt"], []).append(r)
    out = []
    for t in thresholds:
        caught, left, false, n_lost, n_kept = 0, [], 0, 0, 0
        for steps in by.values():
            lost = steps[0]["lost"]
            if lost is None:
                continue
            first = next((r for r in sorted(steps, key=lambda r: r["step"]) if risk(model, r["x"]) >= t), None)
            if lost:
                n_lost += 1
                if first is not None:
                    caught += 1
                    left.append(first["n_steps"] - first["step"])
            else:
                n_kept += 1
                false += first is not None
        out.append({"threshold": t, "lost_attempts": n_lost, "kept_attempts": n_kept,
                    "caught": caught / n_lost if n_lost else None,
                    "median_steps_left": median(left) if left else None,
                    "false_alarms": false / n_kept if n_kept else None})
    return out


def evaluate(model: dict, rows: Sequence[dict]) -> dict:
    """Score runs the monitor was not fitted on: AUROC for its target and the :func:`alerts` table."""
    if list(model.get("features") or []) != list(FEATURES) or model.get("format") != FORMAT:
        raise ValueError(f"this monitor was saved with other features than this version computes: "
                         f"{model.get('features')} (format {model.get('format')})")
    kept = _labelled(rows, model["target"])
    y = [bool(r[model["target"]]) for r in kept]
    return {"target": model["target"], "n": len(y), "n_pos": sum(y),
            "attempts": len({r["attempt"] for r in kept}), "profiles": sorted({r["profile"] for r in kept}),
            "auc": auc([risk(model, r["x"]) for r in kept], y), "alerts": alerts(model, rows)}
