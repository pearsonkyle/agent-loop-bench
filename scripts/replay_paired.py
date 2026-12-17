"""Plan or execute a fresh paired run of the Index GGUF models on a benchmark host."""

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from agent_loop_bench import bilingual, cli

RESULTS = Path(__file__).resolve().parents[1] / "results"


def plan(weights, out, selected, execute):
    edition = json.loads((RESULTS / "edition.json").read_text())
    models = [json.loads(path.read_text()) for path in sorted(RESULTS.glob("*/model.json"))]
    missing = set(selected) - {m["id"] for m in models}
    if missing:
        raise ValueError(f"Unknown models {sorted(missing)}")
    jobs = []
    for model in models:
        name = model["id"]
        if selected and name not in selected:
            continue
        file = weights / model["weights_file"]
        if model["format"] != "gguf":
            print(f"{name}: separate engine cohort required ({model['format']})")
            if execute and name in selected:
                raise ValueError("Cannot replay non-GGUF weights with llama-server")
            continue
        state = "missing"
        if file.is_file():
            state = "verified" if bilingual.digest(file) == model["sha256"] else "hash mismatch"
        print(f"{name}: {state}  {model['weights_repo']}/{file.name}")
        if execute and state != "verified":
            raise ValueError(f"Unverified weights for {name}")
        args = [
            "run",
            "--paired-zh",
            "--gguf",
            str(file),
            "--label",
            name,
            "--out",
            str(out),
            "--harness",
            edition["harness"],
            "--samples",
            "3",
            "--seed",
            "0",
            "--fresh-seed",
            "0",
            "--suite",
            "fresh,traps",
            "--extra-body",
            json.dumps(
                {
                    "chat_template_kwargs": {"enable_thinking": False},
                    "temperature": 1.0,
                    "top_k": 64,
                    "top_p": 0.95,
                    "repeat_penalty": 1.0,
                    "frequency_penalty": 0.0,
                    "presence_penalty": 0.0,
                    "dry_multiplier": 0.0,
                }
            ),
        ]
        for key, value in edition["limits"].items():
            args.extend(["--" + key.replace("_", "-"), str(value)])
        jobs.append((name, args))
    if not jobs:
        raise ValueError("No GGUF models selected")
    with tempfile.TemporaryDirectory() as root:
        tasks = cli._tasks(cli.build_parser().parse_args(jobs[0][1]), Path(root))
        if sorted(t["id"] for t in tasks) != sorted(edition["tasks"]):
            raise ValueError("Incomplete edition. Install all required coding toolchains before replay.")
        for task in tasks:
            bilingual.translate(task)
    print(f"{len(jobs)} GGUF models × {len(tasks)} tasks × 3 samples × 2 languages")
    return jobs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("weights", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--model", action="append", default=[], help="exact Index model id, repeatable")
    parser.add_argument("--execute", action="store_true", help="launch models serially after preflight")
    args = parser.parse_args()
    jobs = plan(args.weights, args.out, args.model, args.execute)
    if args.execute:
        pi = os.getenv("PI_CLI") or shutil.which("pi")
        if not pi:
            raise ValueError("Install pi 0.73.1")
        cmd = ["node", pi] if pi.endswith(".js") else [pi]
        if not re.search(r"\b0\.73\.1\b", subprocess.check_output([*cmd, "--version"], text=True)):
            raise ValueError("Use the frozen pi 0.73.1 harness")
        for _, argv in jobs:
            if cli.main(argv):
                raise RuntimeError("Replay failed")
        bilingual.compare([args.out / name for name, _ in jobs])


if __name__ == "__main__":
    main()
