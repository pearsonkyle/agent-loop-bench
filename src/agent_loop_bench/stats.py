"""Small-sample statistics for the loop benchmark (stdlib only).

Loop rates are rare-event rates on a few hundred attempts, and attempts on the same task are
correlated, so every rate is reported with an interval: Wilson for a single rate, a task-clustered
bootstrap for a rate over attempts and for the difference between two models on the same tasks.
"""
from __future__ import annotations

import math
import random
from collections.abc import Mapping, Sequence


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for k successes out of n."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def _quantile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    pos = q * (len(xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def cluster_bootstrap(by_cluster: Mapping[str, Sequence[float]], n_boot: int = 2000,
                      seed: int = 0) -> tuple[float, float, float]:
    """(mean, lo, hi) of the pooled mean, resampling whole clusters (tasks) with replacement."""
    clusters = [list(v) for v in by_cluster.values() if len(v)]
    flat = [x for c in clusters for x in c]
    if not flat:
        return (float("nan"), float("nan"), float("nan"))
    mean = sum(flat) / len(flat)
    if len(clusters) < 2:
        return (mean, *wilson(round(sum(flat)), len(flat)))
    rng = random.Random(seed)
    sums = [(sum(c), len(c)) for c in clusters]
    boots = []
    for _ in range(n_boot):
        s = n = 0.0
        for _ in sums:
            a, b = sums[rng.randrange(len(sums))]
            s += a
            n += b
        boots.append(s / n)
    return (mean, _quantile(boots, 0.025), _quantile(boots, 0.975))


def paired_diff(a: Mapping[str, Sequence[float]], b: Mapping[str, Sequence[float]], n_boot: int = 4000,
                seed: int = 0) -> dict:
    """Difference ``b - a`` of a per-attempt metric between two models, paired by task.

    Each task contributes (mean of b on the task) - (mean of a on the task); tasks are resampled.
    ``p`` is the two-sided bootstrap sign probability.
    """
    keys = sorted(k for k in a if k in b and len(a[k]) and len(b[k]))
    if not keys:
        return {"n_tasks": 0, "a": None, "b": None, "diff": None, "lo": None, "hi": None, "p": None}
    d = [sum(b[k]) / len(b[k]) - sum(a[k]) / len(a[k]) for k in keys]
    ma = sum(sum(a[k]) / len(a[k]) for k in keys) / len(keys)
    mb = sum(sum(b[k]) / len(b[k]) for k in keys) / len(keys)
    rng = random.Random(seed)
    boots = []
    for _ in range(n_boot):
        boots.append(sum(d[rng.randrange(len(d))] for _ in d) / len(d))
    pos = sum(x > 0 for x in boots) / n_boot
    neg = sum(x < 0 for x in boots) / n_boot
    return {"n_tasks": len(keys), "a": ma, "b": mb, "diff": sum(d) / len(d),
            "lo": _quantile(boots, 0.025), "hi": _quantile(boots, 0.975),
            "p": min(1.0, 2 * min(1 - pos, 1 - neg))}


def loop_free_survival(times: Sequence[int], looped: Sequence[bool], at: Sequence[int]) -> dict[int, float]:
    """Kaplan-Meier share of attempts still loop-free after k steps.

    ``times[i]`` is the step a loop began at when ``looped[i]``, else the number of steps the
    attempt ran (it left the risk set there without looping). An attempt that finished in 6 steps
    says nothing about step 40, which a plain "share that looped" hides: a model that needs more
    steps gets more chances to loop.
    """
    order = sorted(zip(times, looped, strict=True))
    out: dict[int, float] = {}
    s, at_risk, i = 1.0, len(order), 0
    for k in sorted(at):
        while i < len(order) and order[i][0] < k:
            t = order[i][0]
            d = c = 0
            while i < len(order) and order[i][0] == t:
                d += bool(order[i][1])
                c += 1
                i += 1
            if at_risk:
                s *= 1 - d / at_risk
            at_risk -= c
        out[k] = round(s, 4)
    return out
