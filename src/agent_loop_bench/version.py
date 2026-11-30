"""Which version of the benchmark produced a result.

Every run records this next to its settings, so a result can be traced to the exact task
generator, detectors and proxy that produced it.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

__version__ = "0.1.0"


def edition(version: str = __version__) -> str:
    """``MAJOR.MINOR``: results are comparable inside one edition. A change to the tasks, the
    limits or the definition of a loop bumps it; a patch release never changes a score."""
    return ".".join(version.split(".")[:2])


def commit() -> str | None:
    """Commit of the checkout this package runs from; ``$AGENT_LOOP_BENCH_COMMIT`` overrides it
    (for an installed wheel). ``-dirty`` is appended when the checkout has local changes."""
    if os.environ.get("AGENT_LOOP_BENCH_COMMIT"):
        return os.environ["AGENT_LOOP_BENCH_COMMIT"]
    root = Path(__file__).resolve().parents[2]
    if not (root / ".git").exists():
        return None
    try:
        sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                             timeout=10, check=True).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--", "src"], capture_output=True,
                               text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return sha + ("-dirty" if dirty else "")


def provenance() -> dict:
    return {"version": __version__, "edition": edition(), "commit": commit()}
