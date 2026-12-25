"""Which version of the benchmark produced a result.

Every run records this next to its settings, so a result can be traced to the exact task
generator, detectors and proxy that produced it.
"""
from __future__ import annotations

import json
import os
import subprocess
from importlib import metadata
from pathlib import Path

__version__ = "0.12.0"

#: Results are comparable inside one edition. Only a change to the tasks, the limits or the
#: definition of a loop bumps it (together with ``results/edition.json``); the package version
#: follows semantic versioning on its own, so a release can add features without moving it.
EDITION = "0.1"


def edition() -> str:
    """The edition this code scores for (see :data:`EDITION`)."""
    return EDITION


def _installed_commit() -> str | None:
    """The commit pip recorded when the package was installed from a git URL (PEP 610)."""
    try:
        text = metadata.distribution("agent-loop-bench").read_text("direct_url.json")
        return (json.loads(text or "{}").get("vcs_info") or {}).get("commit_id")
    except (metadata.PackageNotFoundError, ValueError):
        return None


def commit() -> str | None:
    """Commit of the code that is running: ``$AGENT_LOOP_BENCH_COMMIT`` if set, else the checkout
    this package runs from (``-dirty`` appended when ``src`` has local changes), else the commit
    pip recorded for an install from a git URL. ``None`` when none of these is known."""
    if os.environ.get("AGENT_LOOP_BENCH_COMMIT"):
        return os.environ["AGENT_LOOP_BENCH_COMMIT"]
    root = Path(__file__).resolve().parents[2]
    if not (root / ".git").exists():
        return _installed_commit()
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
