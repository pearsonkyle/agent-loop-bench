"""The Terminal-Bench runner script builds the same Harbor commands as our published runs."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "harbor" / "run_matrix.sh"


def dry_run(tmp_path: Path, *args: str, **env: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPT), *args], cwd=tmp_path, capture_output=True, text=True,
                          env={**os.environ, "DRY_RUN": "1", **env})


def test_every_harness_with_several_attempts(tmp_path: Path) -> None:
    out = dry_run(tmp_path, "gemma-4-e4b").stdout.splitlines()
    assert len(out) == 5
    assert all(" -k 3 " in line and " -m " in line for line in out)
    by = {line.split("--job-name ")[1].split()[0]: line for line in out}
    assert "--base-url http://127.0.0.1:8091 " in by["gemma-4-e4b-goose"]  # goose: no /v1
    assert "--base-url http://127.0.0.1:8091/v1 " in by["gemma-4-e4b-pi"]
    assert "title" in by["gemma-4-e4b-opencode"] and "local/gemma-4-e4b" in by["gemma-4-e4b-opencode"]


def test_harness_subset_and_attempts(tmp_path: Path) -> None:
    out = dry_run(tmp_path, "lfm3-1.7b", HARNESSES="pi", ATTEMPTS="5").stdout.splitlines()
    assert len(out) == 1 and " -k 5 " in out[0]


def test_rejects_bad_input(tmp_path: Path) -> None:
    assert dry_run(tmp_path).returncode == 2
    assert dry_run(tmp_path, "a b; rm -rf x").returncode == 2
    assert dry_run(tmp_path, "m", HARNESSES="nope").returncode == 2
    assert dry_run(tmp_path, "m", ATTEMPTS="0").returncode == 2


def test_task_containers_reach_a_server_on_the_host(tmp_path: Path) -> None:
    line = dry_run(tmp_path, "m", HARNESSES="pi", OUT=str(tmp_path / "o")).stdout
    assert f"--extra-docker-compose {tmp_path}/o/host-network.yaml" in line
