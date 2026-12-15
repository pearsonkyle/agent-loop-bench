"""The public results directory: writing a run into it, and checking it.

A run directory (what ``run`` / ``matrix`` write) holds full transcripts and the paths of the
machine it ran on. ``results/`` holds only what the leaderboard needs::

    results/
      edition.json                       what a ranked run must have used (limits, harness, tasks)
      <model-id>/model.json              who made the model, where the weights are, the ranked profile
      <model-id>/<profile>/run.json      how it was run: benchmark version and commit, server,
                                         harness, sampling settings, limits
      <model-id>/<profile>/attempts.jsonl  one record per attempt: outcome and loop verdict

``<model-id>`` names one set of weights, so each quantization of a model is its own id (linked by
``base_model`` in ``model.json``). ``<profile>`` names one set of serving settings for it, so a
sweep over sampling parameters is several profiles of the same model.

:func:`submit` writes the public form of a run; :func:`validate` is what CI runs on a pull request.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path

from agent_loop_bench import report

SCHEMA = 1
EDITION_FILE = "edition.json"
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._=-]{0,95}")
SUITE_PREFIX = "suite-"  # results/<model>/suite-<name>: an opt-in suite run, never ranked
LIMIT_KEYS = ("max_turns", "max_tokens", "context_window", "attempt_timeout")
PRIVATE_KEYS = ("model", "label", "harness_detail")  # local path, local label, harness stderr
REQUIRED_RUN = ("schema", "bench", "harness", "harness_version", "server", "sampling", "limits", "samples",
                "seed", "tasks")
REQUIRED_ATTEMPT = ("task", "suite", "harness", "sample", "ended", "steps", "loop", "stuck", "success", "sandboxed")
LOOPSBENCH_STATUSES = ("not_run", "partial", "complete")
LOOPSBENCH_FIELDS = ("resolved", "tasks", "units_passed", "units", "subset", "commit", "bundle")
REQUIRED_MODEL = ("id", "name", "organization", "profile")
OPTIONAL_MODEL = ("weights_repo", "weights_file", "revision", "sha256", "quant", "format", "params_b",
                  "base_model", "kind", "notes", "edit", "loopsbench")
EDIT_TEXT = {"method": 80, "summary": 1000, "data": 600}  # field -> longest allowed text
EDIT_LINKS = ("report", "code")
CHANGE_TEXT = {"module": 120, "change": 400}
MAX_CHANGES = 32
_LINK = re.compile(r"https://[A-Za-z0-9.-]+(/[A-Za-z0-9._~%/+=&?#:@!-]*)?")
_PATH = re.compile(r"(^|[\s\"'=:])(/(home|Users|root|tmp|var|mnt|data|workspace|opt)/|[A-Za-z]:\\)")


def load_json(path: Path | str) -> object:
    with Path(path).open() as fh:
        return json.load(fh)


def _dump(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=1, sort_keys=True) + "\n")


def check_model(model: dict) -> dict:
    """Validate one ``model.json`` and return it with ``loopsbench`` filled in."""
    missing = [k for k in REQUIRED_MODEL if not model.get(k)]
    if missing:
        raise ValueError(f"model {model.get('id', '?')!r} is missing {missing}")
    for key in ("id", "profile"):
        if not ID.fullmatch(str(model[key])):
            raise ValueError(f"model {key} {model[key]!r} must match {ID.pattern} (it names a directory)")
    unknown = set(model) - set(REQUIRED_MODEL) - set(OPTIONAL_MODEL)
    if unknown:
        raise ValueError(f"model {model['id']!r}: unknown fields {sorted(unknown)}")
    if model.get("edit") is not None:
        check_edit(model)
    lb = dict(model.get("loopsbench") or {"status": "not_run"})
    if lb.get("status") not in LOOPSBENCH_STATUSES or set(lb) - {"status", *LOOPSBENCH_FIELDS}:
        raise ValueError(f"model {model['id']!r}: loopsbench needs a status in {LOOPSBENCH_STATUSES} "
                         f"and only the fields {LOOPSBENCH_FIELDS}")
    return {**model, "loopsbench": lb}


def _text(where: str, value: object, limit: int) -> None:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{where} must be text of 1 to {limit} characters")


def check_edit(model: dict) -> None:
    """Validate ``model.json``'s ``edit``: which weights of ``base_model`` were changed, how and why.

    It is shown on the Space's edits page, so every value is plain text or an https link.
    """
    mid, edit = model["id"], model["edit"]
    where = f"model {mid!r}: edit"
    if not model.get("base_model") or model["base_model"] == mid:
        raise ValueError(f"{where} needs base_model: the id or repository of the unedited model")
    if not isinstance(edit, dict):
        raise ValueError(f"{where} must be an object")
    unknown = set(edit) - {*EDIT_TEXT, *EDIT_LINKS, "changes"}
    if unknown:
        raise ValueError(f"{where} has unknown fields {sorted(unknown)}")
    for key, limit in EDIT_TEXT.items():
        if key in edit or key != "data":
            _text(f"{where}.{key}", edit.get(key), limit)
    for key in EDIT_LINKS:
        if key in edit and not (isinstance(edit[key], str) and len(edit[key]) <= 400 and _LINK.fullmatch(edit[key])):
            raise ValueError(f"{where}.{key} must be an https link")
    changes = edit.get("changes")
    if not isinstance(changes, list) or not 0 < len(changes) <= MAX_CHANGES:
        raise ValueError(f"{where}.changes must list 1 to {MAX_CHANGES} changes")
    for i, ch in enumerate(changes):
        at = f"{where}.changes[{i}]"
        if not isinstance(ch, dict) or set(ch) != {"layers", *CHANGE_TEXT}:
            raise ValueError(f"{at} must have exactly layers, module and change")
        layers = ch["layers"]
        if not (isinstance(layers, list) and layers and all(
                isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 1000 for n in layers)):
            raise ValueError(f"{at}.layers must list layer indices from 0")
        for key, limit in CHANGE_TEXT.items():
            _text(f"{at}.{key}", ch[key], limit)


def public_attempt(rec: dict) -> dict:
    """An attempt record without the fields that describe the machine it ran on."""
    return {k: v for k, v in rec.items() if k not in PRIVATE_KEYS}


MEMORY_KEYS = ("weights_gb", "working_gb")


def check_memory(memory: object) -> dict:
    """Validate a run's ``memory``: the size of the weights and the server's working memory, in GB."""
    ok = isinstance(memory, dict) and set(memory) == set(MEMORY_KEYS) and all(
        isinstance(v, (int, float)) and not isinstance(v, bool) and 0 < v < 1e5 for v in memory.values())
    if not ok:
        raise ValueError(f"memory must be {{{', '.join(MEMORY_KEYS)}}} with positive numbers in GB, got {memory!r}")
    return {k: float(memory[k]) for k in MEMORY_KEYS}


def run_manifest(config: dict, *, server: str, harness_version: str, hardware: str = "", submitter: str = "",
                 notes: str = "", bench: dict | None = None, submitted: str | None = None,
                 memory: dict | None = None) -> dict:
    """``run.json`` from a run's ``config.json``. Paths, the endpoint URL and the label stay behind."""
    bench = bench or config.get("bench")
    if not bench or not bench.get("version"):
        raise ValueError("the run has no benchmark version recorded; pass bench={'version': ..., 'commit': ...}")
    sampling = dict(config.get("extra_body") or {})
    sampling.update({k: config[k] for k in ("temperature", "top_p") if config.get(k) is not None})
    return {**({"memory": check_memory(memory)} if memory is not None else {}),
            "schema": SCHEMA, "bench": bench, "harness": ",".join(config["harnesses"]),
            "harness_version": harness_version, "server": server, "hardware": hardware, "sampling": sampling,
            "limits": {k: config[k] for k in LIMIT_KEYS}, "samples": config["samples"], "seed": config["seed"],
            "concurrency": config.get("concurrency"), "tasks": sorted(config["tasks"]),
            "submitter": submitter, "notes": notes,
            "submitted": submitted or dt.datetime.now(dt.UTC).strftime("%Y-%m-%d")}


def submit(run_dir: Path | str, results: Path | str, model_id: str, *, server: str, harness_version: str,
           profile: str | None = None, model: dict | None = None, hardware: str = "", submitter: str = "",
           notes: str = "", bench: dict | None = None, submitted: str | None = None,
           memory: dict | None = None) -> Path:
    """Write ``results/<model_id>/<profile>/`` from a finished run directory and return it.

    ``model`` is required the first time a model id appears and becomes its ``model.json``.
    """
    run_dir, results = Path(run_dir), Path(results)
    profile = profile or run_dir.name
    for name, value in (("model id", model_id), ("profile", profile)):
        if not ID.fullmatch(value):
            raise ValueError(f"{name} {value!r} must match {ID.pattern}")
    recs = [public_attempt(r) for r in report.load_records(run_dir)]
    if not recs:
        raise ValueError(f"{run_dir} has no attempts")
    manifest = run_manifest(load_json(run_dir / "config.json"), server=server, harness_version=harness_version,
                            hardware=hardware, submitter=submitter, notes=notes, bench=bench, submitted=submitted,
                            memory=memory)
    model_path = results / model_id / "model.json"
    if model is not None:
        model = check_model({"id": model_id, "profile": profile, **model})
        if model["id"] != model_id:
            raise ValueError(f"model.json id {model['id']!r} does not match --model-id {model_id!r}")
    elif not model_path.is_file():
        raise ValueError(f"{model_id!r} is a new model: pass its model card fields (--model-json)")
    dest = results / model_id / profile
    dest.mkdir(parents=True, exist_ok=True)
    if model is not None:
        _dump(model_path, {k: v for k, v in model.items() if not (k == "loopsbench" and v == {"status": "not_run"})})
    _dump(dest / "run.json", manifest)
    recs.sort(key=lambda r: (r["task"], r["harness"], r.get("sample", 0)))
    (dest / "attempts.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in recs))
    return dest


def _check_run(d: Path, ranked: bool, edition: dict) -> list[str]:
    where = f"{d.parent.name}/{d.name}"
    try:
        run = load_json(d / "run.json")
        with (d / "attempts.jsonl").open() as fh:  # raw lines: load_records would hide a duplicate
            recs = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError) as e:
        return [f"{where}: unreadable ({e})"]
    out = [f"{where}/run.json: missing {k!r}" for k in REQUIRED_RUN if k not in run]
    if out:
        return out
    if not (run["bench"].get("version") and run["bench"].get("edition")):
        out.append(f"{where}/run.json: bench needs a version and an edition")
    if "memory" in run:
        try:
            check_memory(run["memory"])
        except ValueError as e:
            out.append(f"{where}/run.json: {e}")
    seen: Counter = Counter()
    for i, r in enumerate(recs, 1):
        gone = [k for k in REQUIRED_ATTEMPT if k not in r]
        leaked = [k for k in PRIVATE_KEYS if k in r]
        if gone or leaked:
            out.append(f"{where}/attempts.jsonl line {i}: missing {gone}, not allowed {leaked}")
            break
        seen[(r["task"], r["harness"], r["sample"])] += 1
    if _PATH.search(json.dumps(run)) or any(_PATH.search(json.dumps(r)) for r in recs):
        out.append(f"{where}: contains a local file path; use `alb submit` to write results")
    dup = [k for k, n in seen.items() if n > 1]
    if dup:
        out.append(f"{where}: {len(dup)} attempt(s) recorded twice, e.g. {dup[0]}")
    if not recs:
        out.append(f"{where}: no attempts")
    if ranked and not out:
        if run["bench"]["edition"] != edition.get("id"):
            out.append(f"{where}: ranked run is from edition {run['bench']['edition']}, the board is {edition.get('id')}")
        for k, want in (edition.get("limits") or {}).items():
            if run["limits"].get(k) != want:
                out.append(f"{where}: ranked run has {k}={run['limits'].get(k)}, the edition requires {want}")
        if edition.get("harness") and run["harness"] != edition["harness"]:
            out.append(f"{where}: ranked run used harness {run['harness']!r}, the edition requires {edition['harness']!r}")
        want_tasks = set(edition.get("tasks") or run["tasks"])
        per_task = Counter(r["task"] for r in recs)
        if set(per_task) != want_tasks or len(set(per_task.values())) != 1:
            out.append(f"{where}: ranked run must have the same number of attempts for each of the "
                       f"{len(want_tasks)} tasks (found {len(per_task)} tasks, counts {sorted(set(per_task.values()))})")
    return out


def model_dirs(results: Path | str) -> list[Path]:
    return sorted(p for p in Path(results).iterdir() if p.is_dir() and not p.name.startswith((".", "_")))


def validate(results: Path | str) -> list[str]:
    """Every problem in a results directory, as readable lines. Empty means it can be published."""
    results = Path(results)
    try:
        edition = load_json(results / EDITION_FILE)
    except (OSError, ValueError) as e:
        return [f"{EDITION_FILE}: unreadable ({e})"]
    out = [f"{EDITION_FILE}: missing {k!r}" for k in ("id", "label", "limits") if k not in edition]
    for d in model_dirs(results):
        try:
            model = check_model(load_json(d / "model.json"))
        except (OSError, ValueError) as e:
            out.append(f"{d.name}/model.json: {e}")
            continue
        if model["id"] != d.name:
            out.append(f"{d.name}/model.json: id {model['id']!r} must equal the directory name")
        runs = sorted(p for p in d.iterdir() if p.is_dir())
        if model["profile"].startswith(SUITE_PREFIX):
            out.append(f"{d.name}: {model['profile']!r} is an opt-in suite run and cannot be the ranked profile")
        if model["profile"] not in [p.name for p in runs]:
            out.append(f"{d.name}: ranked profile {model['profile']!r} has no directory")
        for run in runs:
            out += _check_run(run, run.name == model["profile"], edition)
    return out
