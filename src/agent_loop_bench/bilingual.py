"""Paired user requests. Keep the tools, fixtures, instructions and grading code fixed."""

import hashlib
import inspect
import json
import statistics
from dataclasses import asdict, replace
from pathlib import Path

from agent_loop_bench import runner
from agent_loop_bench.fresh import LANGS

PROMPTS = json.loads(Path(__file__).with_name("prompts.json").read_text())
LANGUAGES = ("en", "zh-Hans")
TRANSLATION_KEYS = {"zh-Hans": "zh", "yue-Hant": "yue"}


def translate(task, language="zh-Hans"):
    key = TRANSLATION_KEYS[language]
    if task["suite"] == "fresh":
        if language != "zh-Hans":
            raise ValueError("Cantonese prompts are available for the built-in MCP suite")
        family, src = task["family"], LANGS[task["lang"]][0]
        en = (
            f"Read SPEC.md (the {family} task) and write `{src}` as it describes. Check your work with "
            "`python3 tests/check.py` and stop once it prints OK."
        )
        zh = (
            f"阅读 SPEC.md（{family} 任务），按要求编写 `{src}`。"
            "运行 `python3 tests/check.py` 检查结果，一旦输出 OK 就停止。"
        )
    else:
        pair = PROMPTS.get(task["id"])
        if not pair or key not in pair:
            raise ValueError(f"No {language} prompt for {task['id']}")
        en, zh = pair["en"], pair[key]
    if en != task["prompt"]:
        raise ValueError(f"Review translation for changed prompt {task['id']}")
    return dict(task, prompt=zh)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def contract(cfg, translated, identity, language="zh-Hans"):
    ignored = {
        "out",
        "work_dir",
        "keep_workspaces",
        "tasks",
        "api_key",
        "label",
        "model",
        "base_url",
        "prompt_language",
    }
    controls = {k: v for k, v in asdict(cfg).items() if k not in ignored}
    fixtures = {}
    for task, zh in zip(cfg.tasks, translated, strict=True):
        root = Path(task["dir"])
        files = {str(f.relative_to(root)): digest(f) for f in sorted(root.rglob("*")) if f.is_file()}
        fixtures[task["id"]] = {"files": files, "en": task["prompt"], language: zh["prompt"]}
    source = {p.name: digest(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
    for name in cfg.harnesses:
        module = inspect.getsourcefile(runner.get_harness(name).run)
        if module:
            source["harness:" + name] = digest(Path(module))
    return {
        "server": {k: v for k, v in identity.items() if k != "model"},
        "controls": controls,
        "fixtures": fixtures,
        "source": source,
    }


def collect(folder, expected, language):
    rows = {}
    for line in (folder / "attempts.jsonl").read_text().splitlines():
        row = json.loads(line)
        key = row["task"], row["harness"], row["sample"]
        if key not in expected or key in rows or row.get("prompt_language") != language:
            raise ValueError(f"Unexpected or duplicated {language} attempt {key}")
        if row["ended"] != "infra":
            # llama-server rejects a malformed generated tool call before returning usage.
            # Dropping or retrying the attempt would hide a model failure.
            malformed = row["ended"] == "model_error" and "Failed to parse tool call arguments as JSON" in row.get(
                "harness_detail", ""
            )
            if malformed:
                row["success"] = False
            elif row["steps"] <= 0 or row["ended"] in ("model_error", "harness_error"):
                raise ValueError(f"Unusable {language} attempt {key} ({row['ended']})")
            rows[key] = row
    if set(rows) != expected:
        raise ValueError(f"Incomplete {language} run. Resume to fill {len(expected - rows.keys())} missing attempts.")
    return rows


def score(en, zh, language="zh-Hans"):
    if en.keys() != zh.keys() or not en:
        raise ValueError("Need identical nonempty pairs")
    pairs = []
    for key in sorted(en):
        a, b = en[key], zh[key]
        if a["seed"] != b["seed"] or a["sandboxed"] != b["sandboxed"]:
            raise ValueError(f"Unmatched seed or sandbox for {key}")
        pairs.append(
            {
                "task": key[0],
                "harness": key[1],
                "sample": key[2],
                "seed": a["seed"],
                "en": a["success"],
                language: b["success"],
            }
        )
    totals = {}
    for lang, rows in zip(("en", language), (en, zh), strict=True):
        totals[lang] = {
            field: round(sum(r[field] for r in rows.values()), 1)
            for field in (
                "success",
                "loop",
                "stuck",
                "calls",
                "steps",
                "seconds",
                "completion_tokens",
                "malformed_calls",
                "repeated_clause",
            )
        }
        totals[lang]["rejected_calls"] = sum(r["ended"] == "model_error" for r in rows.values())
        totals[lang]["unfinished"] = sum(r["ended"] != "finished" for r in rows.values())
        totals[lang]["median_seconds"] = statistics.median(r["seconds"] for r in rows.values())
    return {
        "n": len(pairs),
        "totals": totals,
        "both": sum(p["en"] and p[language] for p in pairs),
        "en_only": sum(p["en"] and not p[language] for p in pairs),
        f"{TRANSLATION_KEYS[language]}_only": sum(p[language] and not p["en"] for p in pairs),
        "pairs": pairs,
    }


def run(cfg, identity, language="zh-Hans"):
    if cfg.samples < 1 or not cfg.harnesses:
        raise ValueError("Select a harness and at least one sample")
    if runner.unsupported(cfg.tasks, cfg.harnesses):
        raise ValueError("All paired harnesses must support the selected suites")
    if len({t["id"] for t in cfg.tasks}) != len(cfg.tasks) or len(set(cfg.harnesses)) != len(cfg.harnesses):
        raise ValueError("Duplicate tasks or harnesses")
    translated = [translate(t, language) for t in cfg.tasks]
    comparison = contract(cfg, translated, identity, language)
    languages = ("en", language)
    manifest = cfg.out / "paired-config.json"
    settings = json.dumps(
        dict(comparison, model=cfg.model, label=cfg.label, identity=identity),
        sort_keys=True,
        ensure_ascii=False,
        indent=2,
    )
    if manifest.exists():
        if manifest.read_text() != settings:
            raise ValueError("Paired benchmark changed. Choose a new output directory.")
    elif any((cfg.out / lang / "attempts.jsonl").exists() for lang in ("en", *TRANSLATION_KEYS)):
        raise ValueError("Cannot reuse untracked attempts")
    manifest.write_text(settings)
    result = cfg.out / "paired.json"
    result.unlink(missing_ok=True)
    expected = {(t["id"], h, i) for t in cfg.tasks for h in cfg.harnesses for i in range(cfg.samples)}
    sides = []
    for lang, tasks in zip(languages, (cfg.tasks, translated), strict=True):
        folder = cfg.out / lang
        print(f"Running {lang}")
        runner.run(replace(cfg, out=folder, tasks=tasks, prompt_language=lang))
        sides.append(collect(folder, expected, lang))
    scores = summarize(comparison, sides, language)
    scores["identity"] = identity
    result.write_text(json.dumps(scores, indent=2) + "\n")
    print(json.dumps({k: v for k, v in scores.items() if k != "pairs"}, indent=2))
    print(f"Wrote {result}")


def summarize(comparison, sides, language="zh-Hans"):
    scores = score(*sides, language=language)
    scores["protocol"] = hashlib.sha256(json.dumps(comparison, sort_keys=True).encode()).hexdigest()
    return scores


def read(folder):
    manifest = json.loads((folder / "paired-config.json").read_text())
    label = manifest.pop("label")
    model = manifest.pop("model")
    identity = manifest.pop("identity")
    controls = manifest["controls"]
    expected = {
        (task, harness, i)
        for task in manifest["fixtures"]
        for harness in controls["harnesses"]
        for i in range(controls["samples"])
    }
    languages = [
        lang for lang in TRANSLATION_KEYS
        if manifest["fixtures"] and all(set(f) == {"files", "en", lang} for f in manifest["fixtures"].values())
    ]
    if len(languages) != 1:
        raise ValueError("Unmatched prompt languages in paired manifest")
    language = languages[0]
    pair = ("en", language)
    sides = [collect(folder / lang, expected, lang) for lang in pair]
    for lang, rows in zip(pair, sides, strict=True):
        meta = json.loads((folder / lang / "config.json").read_text())
        if (
            any(meta[k] != value for k, value in controls.items())
            or set(meta["tasks"]) != set(manifest["fixtures"])
            or meta["prompt_language"] != lang
            or meta["model"] != model
            or any(r["model"] != model or r["label"] != label for r in rows.values())
        ):
            raise ValueError("Different protocols in run metadata")
    scores = summarize(manifest, sides, language)
    scores["identity"] = identity
    if scores != json.loads((folder / "paired.json").read_text()):
        raise ValueError("Stale paired report. Resume before comparing.")
    return label or model, scores, {k: (r["seed"], r["sandboxed"]) for k, r in sides[0].items()}


def compare(folders):
    reference = None
    lines = [
        "| Model | Language | Passed | Loops | Stuck | Repeated clause | Rejected | Calls | Output tokens | Seconds | Both languages |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for folder in folders:
        label, scores, conditions = read(folder)
        current = scores["protocol"], conditions
        if reference is not None and reference != current:
            raise ValueError("Different protocols. Rerun under identical settings before comparing.")
        reference = current
        for lang, s in scores["totals"].items():
            lines.append(
                f"| {label} | {lang} | {s['success']}/{scores['n']} | {s['loop']} | {s['stuck']} | "
                f"{s['repeated_clause']} | {s['rejected_calls']} | {s['calls']} | {s['completion_tokens']} | {s['seconds']} | {scores['both']}/{scores['n']} |"
            )
    print("\n".join(lines))
    return 0
