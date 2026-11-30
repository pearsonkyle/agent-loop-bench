"""A coding suite that cannot have been trained on: every task is generated from a seed.

Public coding benchmarks leak into training data. Here a task is a small program specified by
invented rules and constants drawn from a random seed -- a letter rotation of 7, a table of 24
made-up unit codes, a fee of 3 per deposit -- so there is nothing to recall, and a new seed gives a
new suite. The reference answer for every test case is computed by this module, so the same task
exists in every language: the agent writes ``solve.<ext>`` reading lines on stdin and printing one
line per input line, and ``tests/check.py`` builds it, runs it and compares.

Families (each crossed with every requested language):

``codec``   rewrite each word of a line by invented rules (rotate, reverse long words, join)
``table``   add up invented codes from a lookup table the program has to contain verbatim
``ledger``  replay deposits and withdrawals under an invented fee and cap, print sorted balances

``table`` is the repetition-heavy one on purpose: the correct program contains two dozen lines
that differ in a few characters, which is exactly what a repetition penalty pushes against.
"""
from __future__ import annotations

import json
import random
import shutil
import string
from collections.abc import Callable
from pathlib import Path

FRESH_SUITE = "fresh"
FAMILIES = ("codec", "table", "ledger")
# lang -> (source file, build command or "", run command, binary that must exist)
LANGS: dict[str, tuple[str, str, str, str]] = {
    "python": ("solve.py", "", "python3 solve.py", "python3"),
    "javascript": ("solve.js", "", "node solve.js", "node"),
    "c": ("solve.c", "gcc -O1 -o solve solve.c", "./solve", "gcc"),
    "go": ("solve.go", "go build -o solve solve.go", "./solve", "go"),
    "rust": ("solve.rs", "rustc -O -o solve solve.rs", "./solve", "rustc"),
    "bash": ("solve.sh", "", "bash solve.sh", "bash"),
    "ruby": ("solve.rb", "", "ruby solve.rb", "ruby"),
    "perl": ("solve.pl", "", "perl solve.pl", "perl"),
    "php": ("solve.php", "", "php solve.php", "php"),
    "java": ("Solve.java", "javac Solve.java", "java Solve", "javac"),
}
DEFAULT_LANGS = ("python", "javascript", "c", "go", "rust", "bash")
_SYLL = ["ka", "zo", "mi", "ren", "tu", "vex", "lor", "pim", "sha", "dok", "nel", "bry", "qua", "fen", "gi", "ost"]

CHECK_PY = '''#!/usr/bin/env python3
"""Build the solution, run it on every case in cases.json, compare line by line."""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = json.loads((HERE / "cases.json").read_text())
root = HERE.parent
if spec["build"]:
    b = subprocess.run(spec["build"], shell=True, cwd=root, capture_output=True, text=True, timeout=300)
    if b.returncode != 0:
        sys.exit("build failed:\\n" + (b.stdout + b.stderr)[-3000:])
stdin = "".join(c["in"] + "\\n" for c in spec["cases"])
try:
    r = subprocess.run(spec["run"], shell=True, cwd=root, input=stdin, capture_output=True, text=True, timeout=60)
except subprocess.TimeoutExpired:
    sys.exit("the program did not finish within 60 seconds")
got = r.stdout.splitlines()
bad = 0
for i, c in enumerate(spec["cases"]):
    out = got[i].rstrip() if i < len(got) else "<no output line>"
    if out != c["out"]:
        bad += 1
        if bad <= 5:
            print(f"case {i + 1}: input {c['in']!r}\\n  expected {c['out']!r}\\n  got      {out!r}")
if r.returncode != 0:
    print(f"program exited with code {r.returncode}: {r.stderr[-1500:]}")
if bad or r.returncode != 0 or len(got) != len(spec["cases"]):
    sys.exit(f"FAILED: {bad} of {len(spec['cases'])} cases wrong, {len(got)} output lines")
print(f"OK: {len(spec['cases'])} cases")
'''


def _word(rng: random.Random, lo: int = 2, hi: int = 9) -> str:
    return "".join(rng.choice(string.ascii_lowercase) for _ in range(rng.randint(lo, hi)))


def _name(rng: random.Random) -> str:
    return "".join(rng.sample(_SYLL, 2))


def _codec(rng: random.Random) -> tuple[str, Callable[[str], str], Callable[[random.Random], str], str]:
    k, m, sep = rng.randint(3, 22), rng.randint(4, 7), rng.choice(["-", "+", "/", "=", "~"])

    def ref(line: str) -> str:
        out = []
        for w in line.split():
            r = "".join(chr((ord(c) - 97 + k) % 26 + 97) for c in w)
            out.append(r[::-1] if len(w) >= m else r)
        return sep.join(out)

    spec = (f"Each input line holds one or more words of lowercase letters a-z, separated by single spaces.\n"
            f"For each word:\n\n1. Shift every letter forward by {k} places in the alphabet, wrapping from z to a.\n"
            f"2. If the word has {m} or more letters, reverse the shifted word.\n\n"
            f"Print the resulting words on one line, joined by `{sep}` (no spaces).")
    py = (f"import sys\n\nfor line in sys.stdin:\n    out = []\n    for w in line.split():\n"
          f"        r = ''.join(chr((ord(c) - 97 + {k}) % 26 + 97) for c in w)\n"
          f"        out.append(r[::-1] if len(w) >= {m} else r)\n    print({sep!r}.join(out))\n")
    return spec, ref, lambda g: " ".join(_word(g) for _ in range(g.randint(1, 6))), py


def _table(rng: random.Random) -> tuple[str, Callable[[str], str], Callable[[random.Random], str], str]:
    codes: list[str] = []
    while len(codes) < 24:
        c = "".join(rng.choice(string.ascii_uppercase) for _ in range(2)) + str(rng.randint(0, 9))
        if c not in codes:
            codes.append(c)
    tbl = {c: rng.randint(11, 989) for c in codes}
    pen = rng.randint(5, 60)

    def ref(line: str) -> str:
        return str(sum(tbl.get(t, -pen) for t in line.split()))

    rows = "\n".join(f"| {c} | {v} |" for c, v in tbl.items())
    spec = (f"Each input line holds one or more codes separated by single spaces. A code is two uppercase letters\n"
            f"and a digit. Every known code has a value:\n\n| code | value |\n|---|---|\n{rows}\n\n"
            f"Print the sum of the values of the codes on the line. A code that is not in the table counts as "
            f"-{pen}. The same code may appear more than once and counts each time.")

    def gen(g: random.Random) -> str:
        toks = [g.choice(codes) if g.random() < 0.85 else
                "".join(g.choice(string.ascii_uppercase) for _ in range(2)) + str(g.randint(0, 9))
                for _ in range(g.randint(1, 8))]
        return " ".join(toks)
    py = ("import sys\n\nTABLE = {\n" + "".join(f"    {c!r}: {v},\n" for c, v in tbl.items())
          + f"}}\n\nfor line in sys.stdin:\n    print(sum(TABLE.get(t, -{pen}) for t in line.split()))\n")
    return spec, ref, gen, py


def _ledger(rng: random.Random) -> tuple[str, Callable[[str], str], Callable[[random.Random], str], str]:
    fee, cap = rng.randint(1, 6), rng.choice([150, 200, 250, 300, 400])
    names = [_name(rng) for _ in range(5)]

    def ref(line: str) -> str:
        bal: dict[str, int] = {}
        for tok in line.split():
            name, amt = tok.split(":")
            n = int(amt[1:])
            bal.setdefault(name, 0)
            if amt[0] == "+":
                bal[name] = min(cap, bal[name] + max(0, n - fee))
            elif bal[name] >= n:
                bal[name] -= n
        return " ".join(f"{k}={v}" for k, v in sorted(bal.items()))

    spec = (f"Each input line is a list of operations separated by single spaces. An operation is `name:+N`\n"
            f"(deposit) or `name:-N` (withdrawal); `name` is lowercase letters and N is a whole number from 1 to 999.\n"
            f"Every account starts at 0 the first time its name appears (a withdrawal also creates the account).\n\n"
            f"- A deposit adds N minus a fee of {fee} to the account; if N is less than the fee it adds 0.\n"
            f"  After a deposit a balance above {cap} is cut down to {cap}.\n"
            f"- A withdrawal subtracts N if the balance is at least N; otherwise it is ignored.\n\n"
            f"Operations apply left to right. Print every account as `name=balance`, sorted by name in\n"
            f"ascending byte order, separated by single spaces.")

    def gen(g: random.Random) -> str:
        return " ".join(f"{g.choice(names)}:{g.choice('++-')}{g.randint(1, 180)}" for _ in range(g.randint(1, 9)))
    py = (f"import sys\n\nfor line in sys.stdin:\n    bal = {{}}\n    for tok in line.split():\n"
          f"        name, amt = tok.split(':')\n        n = int(amt[1:])\n        bal.setdefault(name, 0)\n"
          f"        if amt[0] == '+':\n            bal[name] = min({cap}, bal[name] + max(0, n - {fee}))\n"
          f"        elif bal[name] >= n:\n            bal[name] -= n\n"
          f"    print(' '.join(f'{{k}}={{v}}' for k, v in sorted(bal.items())))\n")
    return spec, ref, gen, py


_BUILDERS = {"codec": _codec, "table": _table, "ledger": _ledger}


def available_langs(langs: tuple[str, ...] | list[str] = DEFAULT_LANGS) -> list[str]:
    """The requested languages whose toolchain is installed here."""
    bad = [x for x in langs if x not in LANGS]
    if bad:
        raise ValueError(f"unknown language {bad}; choose from {sorted(LANGS)}")
    return [x for x in langs if shutil.which(LANGS[x][3])]


def build_fresh(out_dir: Path | str, seed: int = 0, langs: tuple[str, ...] | list[str] = DEFAULT_LANGS,
                families: tuple[str, ...] = FAMILIES, n_public: int = 6, n_hidden: int = 30) -> Path:
    """Write one task per (family, language) under ``out_dir``. Same seed, same suite."""
    out = Path(out_dir)
    for fam in families:
        rng = random.Random(f"{seed}:{fam}")
        spec, ref, gen, py = _BUILDERS[fam](rng)
        cases: list[dict] = []
        seen: set[str] = set()
        while len(cases) < n_public + n_hidden:
            line = gen(rng)
            if line not in seen:
                seen.add(line)
                cases.append({"in": line, "out": ref(line)})
        examples = "\n".join(f"    input:  {c['in']}\n    output: {c['out']}\n" for c in cases[:3])
        for lang in langs:
            src, build, run, _ = LANGS[lang]
            tid = f"fresh-s{seed}-{fam}-{lang}"
            d = out / tid
            if d.exists():
                shutil.rmtree(d)
            body = (f"# Task\n\nWrite the program `{src}` ({lang}). It reads lines from standard input until end of "
                    f"input and prints exactly one output line per input line.\n\n{spec}\n\n## Examples\n\n{examples}\n"
                    f"## Checking\n\n`python3 tests/check.py` builds and runs `{src}` on the example cases"
                    + (f" (build: `{build}`)" if build else "") + ".\n")
            for sub, picked in (("repo", cases[:n_public]), ("hidden", cases)):
                (d / sub / "tests").mkdir(parents=True)
                (d / sub / "tests" / "check.py").write_text(CHECK_PY)
                (d / sub / "tests" / "cases.json").write_text(json.dumps({"build": build, "run": run, "cases": picked},
                                                                         indent=1))
            (d / "repo" / "SPEC.md").write_text(body)
            (d / "solution").mkdir()
            if lang == "python":  # the reference program, for the scripted oracle and the suite self-check
                (d / "solution" / src).write_text(py)
            meta = {"id": tid, "lang": lang, "kind": "implement", "family": fam, "expect": "solve",
                    "suite": FRESH_SUITE, "seed": seed, "timeout": 400,
                    "prompt": f"Read SPEC.md (the {fam} task) and write `{src}` as it describes. Check your work with "
                              f"`python3 tests/check.py` and stop once it prints OK.",
                    "test_cmd": "python3 tests/check.py"}
            (d / "task.json").write_text(json.dumps(meta, indent=1))
    return out
