"""The picture and tables of the current board that the README shows.

``alb readme`` rebuilds ``docs/board.svg`` and the block between the ``board`` markers in
``README.md`` from ``results/``, so the front page always matches the data in the repository.
``alb submit`` runs it too; CI fails when the block is out of date (``alb readme --check``).

The figure is one stacked bar per model: where its attempts went. It uses the palette of the
leaderboard page and draws its own light background, so it reads the same on a dark page.

A second figure, ``docs/memory.svg``, places the models that reported their memory by how much
they need: three small panels (solved, stuck in a loop, did not finish) over the same memory axis.
"""
from __future__ import annotations

import re
from html import escape
from pathlib import Path

from agent_loop_bench import publish

START, END = "<!-- board:start -->", "<!-- board:end -->"
SPACE_URL = "https://huggingface.co/spaces/pearsonkyle/agent-loop-index"
COLORS = {"passed": "#3E8E5E", "wrong": "#3B7CF6", "cut_off": "#FF9D00", "stuck": "#EF3E36"}
LABELS = {"passed": "solved", "wrong": "wrong result", "cut_off": "ran out of turns or time",
          "stuck": "stuck in a loop"}
INK, SOFT, BG, SURFACE, TRACK = "#232323", "#55524B", "#E9E6DD", "#FBF8F1", "#E4E0D5"
FONT = "font-family=\"ui-sans-serif, system-ui, -apple-system, 'Segoe UI', sans-serif\""
MAX_ROWS = 15
WIDTH, LEFT, BAR, ROW, TOP = 900, 290, 470, 46, 96


def _text(x: float, y: float, s: str, *, size: int = 13, fill: str = INK, anchor: str = "start",
          weight: int = 400) -> str:
    return (f'<text x="{x:.0f}" y="{y:.0f}" font-size="{size}" fill="{fill}" text-anchor="{anchor}" '
            f'font-weight="{weight}" {FONT}>{escape(s)}</text>')


def _clip(s: str, n: int) -> str:
    return s if len(s) <= n else s[: n - 1] + "…"


def svg(board: dict) -> str:
    """The outcome chart: one row per model, in board order."""
    entries = board["entries"][:MAX_ROWS]
    height = TOP + ROW * max(1, len(entries)) + 40
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" '
           f'height="{height}" role="img" aria-label="Where each model\'s attempts went">',
           f'<rect width="{WIDTH}" height="{height}" rx="14" fill="{BG}"/>',
           f'<rect x="10" y="10" width="{WIDTH - 20}" height="{height - 20}" rx="10" fill="{SURFACE}" '
           f'stroke="{INK}" stroke-width="2"/>',
           _text(30, 44, f"{board['name']}: where each model's attempts went", size=18, weight=700)]
    x = 30.0
    for key, label in LABELS.items():
        out.append(f'<rect x="{x:.0f}" y="60" width="13" height="13" rx="3" fill="{COLORS[key]}" stroke="{INK}" '
                   f'stroke-width="1.5"/>')
        out.append(_text(x + 19, 71, label, size=12, fill=SOFT))
        x += 19 + 6.3 * len(label) + 26
    if not entries:
        out.append(_text(30, TOP + 26, "No results yet.", fill=SOFT))
    for i, e in enumerate(entries):
        y = TOP + ROW * i
        rank = ("=" if e["tied"] else "") + str(e["rank"])
        out.append(_text(30, y + 20, rank, size=13, fill=SOFT))
        out.append(_text(62, y + 15, _clip(e["name"], 30), size=14, weight=600))
        sub = " · ".join(x for x in (e.get("quant"), f"{e['samples']} per task",
                                     "provisional" if e["provisional"] else None) if x)
        out.append(_text(62, y + 31, _clip(sub, 44), size=11, fill=SOFT))
        out.append(f'<rect x="{LEFT}" y="{y + 4}" width="{BAR}" height="26" rx="6" fill="{TRACK}"/>')
        total = sum(e["outcomes"].values()) or 1
        px = float(LEFT)
        for key in LABELS:
            n = e["outcomes"][key]
            if not n:
                continue
            w = BAR * n / total
            out.append(f'<rect x="{px + 1:.1f}" y="{y + 4}" width="{max(w - 2, 1):.1f}" height="26" rx="4" '
                       f'fill="{COLORS[key]}"><title>{escape(LABELS[key])}: {n} of {total}</title></rect>')
            if w >= 22:
                out.append(_text(px + w / 2, y + 22, str(n), size=12, anchor="middle", weight=600,
                                 fill=INK if key == "cut_off" else "#FFFFFF"))
            px += w
        out.append(_text(WIDTH - 30, y + 20, f"{100 * e['pass']['rate']:.0f}%", size=18, anchor="end", weight=700))
        out.append(_text(WIDTH - 30, y + 34, "solved", size=10, anchor="end", fill=SOFT))
    out.append(_text(30, height - 22, "Numbers in the bars are attempts; \"per task\" is how many times each task was tried. "
                     "Ranked by share solved.",
                     size=11, fill=SOFT))
    return "\n".join(out) + "\n</svg>\n"


MEMORY_FIGURE = "memory.svg"
PANELS = (("pass", "Solved", "passed"), ("stuck", "Stuck in a loop", "stuck"),
          ("not_finished", "Did not finish", "cut_off"))
_X_MAX = (1, 2, 4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256, 512, 1024)
_Y_MAX = (4, 10, 20, 40, 60, 100)
MAX_LABELS = 8


def _gb(x: float) -> str:
    return f"{x:.1f} GB" if x < 100 else f"{x:.0f} GB"


def _ceil(x: float, steps: tuple[int, ...]) -> int:
    return next((s for s in steps if s >= x), steps[-1])


def _spread(ys: list[float], gap: float, lo: float, hi: float) -> list[float]:
    """Move label positions apart so that neighbours are at least ``gap`` away, inside ``lo..hi``."""
    order = sorted(range(len(ys)), key=lambda i: ys[i])
    out = list(ys)
    prev = lo - gap
    for i in order:
        out[i] = prev = max(out[i], prev + gap)
    nxt = hi + gap
    for i in reversed(order):
        out[i] = nxt = min(out[i], nxt - gap)
    return out


def memory_svg(board: dict) -> str | None:
    """Memory against outcome, one panel per outcome. ``None`` when no ranked run reported memory."""
    entries = [e for e in board["entries"] if e.get("memory_gb")]
    if not entries:
        return None
    height, top, plot_h, gutter = 382, 112, 190, 30
    panel_w = (WIDTH - 60 - gutter * (len(PANELS) - 1)) / len(PANELS)
    left_pad, right_pad = 40, 12
    x_max = _ceil(1.08 * max(e["memory_gb"] for e in entries), _X_MAX)
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" '
           f'height="{height}" role="img" aria-label="Memory needed against how each model\'s attempts ended">',
           f'<rect width="{WIDTH}" height="{height}" rx="14" fill="{BG}"/>',
           f'<rect x="10" y="10" width="{WIDTH - 20}" height="{height - 20}" rx="10" fill="{SURFACE}" '
           f'stroke="{INK}" stroke-width="2"/>',
           _text(30, 44, f"{board['name']}: memory needed and how attempts ended", size=18, weight=700),
           _text(30, 64, "Each dot is a model. Across: memory to serve it at the benchmark's context window. "
                 "Up: share of its attempts.", size=12, fill=SOFT)]
    for i, (key, label, color) in enumerate(PANELS):
        x0 = 30 + i * (panel_w + gutter) + left_pad
        w = panel_w - left_pad - right_pad
        y_max = _ceil(100 * max(e[key]["rate"] for e in entries), _Y_MAX)
        out.append(f'<rect x="{x0 - left_pad:.0f}" y="84" width="13" height="13" rx="3" fill="{COLORS[color]}" '
                   f'stroke="{INK}" stroke-width="1.5"/>')
        out.append(_text(x0 - left_pad + 19, 95, label, size=13, weight=600))
        for frac in (0, 0.5, 1):
            y = top + plot_h * (1 - frac)
            out.append(f'<line x1="{x0:.0f}" y1="{y:.0f}" x2="{x0 + w:.0f}" y2="{y:.0f}" stroke="{TRACK}" '
                       f'stroke-width="{2 if frac == 0 else 1}"/>')
            out.append(_text(x0 - 6, y + 4, f"{y_max * frac:.0f}%", size=11, fill=SOFT, anchor="end"))
        for frac in (0, 0.5, 1):
            anchor = "start" if frac == 0 else "end" if frac == 1 else "middle"
            out.append(_text(x0 + w * frac, top + plot_h + 16, f"{x_max * frac:g}", size=11, fill=SOFT, anchor=anchor))
        out.append(_text(x0 + w / 2, top + plot_h + 32, "memory (GB)", size=11, fill=SOFT, anchor="middle"))
        pts = [(x0 + w * min(e["memory_gb"] / x_max, 1), top + plot_h * (1 - 100 * e[key]["rate"] / y_max), e)
               for e in entries]
        labelled = pts[:MAX_LABELS]
        label_y = _spread([y + 4 for _, y, _ in labelled], 13, top + 8, top + plot_h - 2)
        for (x, _, e), ly in zip(labelled, label_y, strict=True):
            right = x < x0 + 0.55 * w
            out.append(_text(x + (10 if right else -10), ly, _clip(e["name"], 20), size=11,
                             anchor="start" if right else "end"))
        for x, y, e in pts:
            m = e[key]
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{COLORS[color]}" stroke="{SURFACE}" '
                       f'stroke-width="2"><title>{escape(e["name"])}: {_gb(e["memory_gb"])}, '
                       f'{escape(label.lower())} {100 * m["rate"]:.0f}% ({m["k"]} of {m["n"]})</title></circle>')
    out.append(_text(30, height - 22, "Memory is the weights plus the server's working memory. "
                     "Only models whose ranked run reported it are shown.", size=11, fill=SOFT))
    return "\n".join(out) + "\n</svg>\n"


_pct = publish.pct


def _cell(s: str) -> str:
    """A model name is contributor-supplied: keep it inside its table cell and inert."""
    return escape(str(s)).replace("|", "&#124;").replace("\n", " ")


_NEUTRAL = {"repeat_penalty": 1, "repetition_penalty": 1}


def _settings(sampling: dict) -> str:
    flat = {**{k: v for k, v in sampling.items() if not isinstance(v, dict)},
            **{k: v for d in sampling.values() if isinstance(d, dict) for k, v in d.items()}}
    keys = ("temperature", "top_p", "top_k", "repeat_penalty", "repetition_penalty", "presence_penalty")
    return ", ".join(f"{k} {flat[k]}" for k in keys if k in flat and flat[k] != _NEUTRAL.get(k, 0)) or "server defaults"


def markdown(board: dict, figure: str = "docs/board.svg", memory_figure: str | None = None) -> str:
    """The README block: the figure, the board, and every run that is available."""
    entries = board["entries"]
    lines = [START, "", f"[![Where each model's attempts went]({figure})]({SPACE_URL})", ""]
    if not entries:
        return "\n".join([*lines, "No results yet. Yours can be the first: see [CONTRIBUTING.md](CONTRIBUTING.md).",
                          "", END])
    memory = any(e.get("memory_gb") for e in entries)
    lines += ["| Rank | Model | Quant | Solved | Coding | Loop traps | Stuck in a loop | Any loop | Did not finish |"
              + (" Memory |" if memory else ""),
              "|---|---|---|---|---|---|---|---|---|" + ("---|" if memory else "")]
    for e in entries[:MAX_ROWS]:
        name = _cell(e["name"]) + (" *" if e["provisional"] else "")
        lines.append(f"| {'=' if e['tied'] else ''}{e['rank']} | {name} | {_cell(e.get('quant') or '–')} | {_pct(e['pass'])} | "
                     f"{_pct(e['coding_pass'])} | {_pct(e['trap_pass'])} | {_pct(e['stuck'])} | {_pct(e['loop'])} | "
                     f"{_pct(e['not_finished'])} |"
                     + (f" {_gb(e['memory_gb']) if e.get('memory_gb') else '–'} |" if memory else ""))
    lines += ["", "Each cell is the share, its 95% interval in brackets, and the counts behind it. The interval comes "
              "from resampling whole tasks; two shares whose intervals overlap are not shown to differ."]
    if any(e["provisional"] for e in entries):
        lines += ["", f"\\* provisional: fewer than {board['min_samples']} samples per task."]
    if memory and memory_figure:
        lines += ["", f"![Memory needed against how each model's attempts ended]({memory_figure})", "",
                  "Memory is the size of the weights plus the server's working memory at the benchmark's context "
                  "window, as reported with each run."]
    runs = sum(len(e["profiles"]) for e in entries)
    attempts = sum(p["n"] for e in entries for p in e["profiles"])
    lines += ["", f"**In [`results/`](results/README.md):** {len(entries)} model(s), {runs} run(s), {attempts:,} attempts. "
              "Each run records its sampling settings, server, harness and benchmark version.", "",
              "<details><summary>Every run, by serving settings</summary>", "",
              "| Model | Profile | Reasoning | Sampling | Solved | Stuck in a loop | Any loop | Did not finish | Benchmark |",
              "|---|---|---|---|---|---|---|---|---|"]
    for e in entries:
        for p in e["profiles"]:
            think = {True: "on", False: "off", None: "default"}[p["thinking"]]
            ranked = " (ranked)" if p["default"] else ""
            lines.append(f"| {_cell(e['name'])} | `{p['profile']}`{ranked} | {think} | {_settings(p.get('sampling') or {})} | "
                         f"{_pct(p['pass'])} | {_pct(p['stuck'])} | {_pct(p['loop'])} | {_pct(p['not_finished'])} | "
                         f"{(p.get('bench') or {}).get('version', '–')} |")
    return "\n".join([*lines, "", "</details>", "", END])


def render(results: Path | str, figure: str = "docs/board.svg") -> tuple[str, str, str | None]:
    """``(svg, readme block, memory svg or None)`` for a results directory.

    Nothing depends on the time of the build. The memory figure sits next to ``figure``.
    """
    board = publish.build_board(results, generated="-")
    return svg(board), markdown(board, figure, str(Path(figure).with_name(MEMORY_FIGURE).as_posix())), memory_svg(board)


def replace_block(readme: str, block: str) -> str:
    if START not in readme or END not in readme:
        raise ValueError(f"the README has no {START} ... {END} block")
    return re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: block, readme, count=1, flags=re.S)


def update(results: Path | str, readme: Path | str, figure: Path | str, check: bool = False) -> bool:
    """Write the figure and the README block; with ``check`` only report whether they are current."""
    readme, figure = Path(readme), Path(figure)
    rel = figure.resolve().relative_to(readme.resolve().parent).as_posix()
    image, block, memory_image = render(results, rel)
    text = replace_block(readme.read_text(), block)
    memory_path = figure.with_name(MEMORY_FIGURE)
    memory_now = memory_path.read_text() if memory_path.is_file() else None
    current = (figure.is_file() and figure.read_text() == image and readme.read_text() == text
               and memory_now == memory_image)
    if not check and not current:
        figure.parent.mkdir(parents=True, exist_ok=True)
        figure.write_text(image)
        readme.write_text(text)
        if memory_image is None:
            memory_path.unlink(missing_ok=True)
        else:
            memory_path.write_text(memory_image)
    return current
