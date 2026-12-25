// Agent Loop Index: renders data/index.json. Everything in the data is treated as text: nodes are
// built with textContent and links are formed only from values that match a strict pattern.
"use strict";

function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "text") el.textContent = v;
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

// --- language ------------------------------------------------------------------------------------
const I18N = window.I18N || { en: {} };
const RTL = new Set(["ar", "he", "fa", "ur"]);
function pickLanguage() {
  let saved = null;
  try { saved = localStorage.getItem("ali-lang"); } catch (e) { /* storage may be blocked */ }
  const wanted = [saved, ...(navigator.languages || [navigator.language || "en"])].filter(Boolean);
  for (const w of wanted) {
    const code = String(w).toLowerCase().split("-")[0];
    if (I18N[code]) return code;
  }
  return "en";
}
let lang = pickLanguage();
const t = (key, vars) => {
  let s = (I18N[lang] && I18N[lang][key]) || I18N.en[key] || key;
  for (const [k, v] of Object.entries(vars || {})) s = s.replace(`{${k}}`, String(v));
  return s;
};
const nf = (opts) => new Intl.NumberFormat(lang, opts);
const pct = (x) => (x === null || x === undefined ? "–" : nf({ style: "percent", maximumFractionDigits: 0 }).format(x));
const num = (x, d = 0) => (x === null || x === undefined ? "–" : nf({ maximumFractionDigits: d }).format(x));
const REPO = /^[A-Za-z0-9][A-Za-z0-9._-]*\/[A-Za-z0-9][A-Za-z0-9._-]*$/;
const OUTCOMES = ["passed", "wrong", "cut_off", "stuck"];

function applyStaticText(data) {
  document.documentElement.lang = lang;
  document.documentElement.dir = RTL.has(lang) ? "rtl" : "ltr";
  for (const el of document.querySelectorAll("[data-i18n]")) {
    el.textContent = t(el.dataset.i18n, { n: data.min_samples });
  }
}

function languageMenu(onChange) {
  const sel = document.getElementById("lang");
  sel.replaceChildren(...Object.entries(I18N).map(([code, d]) =>
    h("option", { value: code, selected: code === lang, text: d._name || code })));
  sel.addEventListener("change", () => {
    lang = sel.value;
    try { localStorage.setItem("ali-lang", lang); } catch (e) { /* not essential */ }
    onChange();
  });
}

// --- shared pieces -------------------------------------------------------------------------------
function sampling(v) {
  const flat = Object.entries(v || {}).flatMap(([k, x]) =>
    (x !== null && typeof x === "object" ? Object.entries(x) : [[k, x]]));
  return flat.map(([k, x]) => `${k}=${x}`).join(" ") || "–";
}

function version(b) {
  return b && b.version ? `${b.version}${b.commit ? " @ " + String(b.commit).slice(0, 7) : ""}` : "–";
}

function meter(m, lowerIsBetter) {
  if (!m || m.rate === null || m.rate === undefined) return h("span", { class: "muted", text: "–" });
  const w = (x) => Math.max(0, Math.min(100, 100 * x)) + "%";
  const title = `${m.k} / ${m.n} · 95%: ${pct(m.lo)} – ${pct(m.hi)}`;
  return h("div", { class: "meter" + (lowerIsBetter ? " fail" : ""), title },
    h("div", { class: "track" },
      h("div", { class: "fill", style: `width:${w(m.rate)}` }),
      h("div", { class: "ci", style: `left:${w(m.lo)};width:${w(Math.max(0, m.hi - m.lo))}` })),
    h("span", { class: "num" }, h("span", { class: "val", text: pct(m.rate) }),
      h("span", { class: "frac", text: `${m.k}/${m.n}` })));
}

function chips(e) {
  const out = [e.organization, e.quant, e.format, e.params_b ? `${e.params_b}B` : null, e.harness]
    .filter(Boolean).map((x) => h("span", { class: "chip", translate: "no", text: x }));
  if (e.provisional) out.push(h("span", { class: "chip warn", text: t("provisional") }));
  if (e.edit) out.push(h("span", { class: "chip edit", text: t("edited") }));
  return out;
}

function loopsbenchText(lb) {
  if (!lb || lb.status === "not_run") return t("not_run");
  const parts = [];
  if (lb.resolved !== undefined && lb.tasks !== undefined) parts.push(`${lb.resolved}/${lb.tasks}`);
  if (lb.units_passed !== undefined && lb.units !== undefined) parts.push(`${lb.units_passed}/${lb.units}`);
  if (lb.subset) parts.push(lb.subset);
  return parts.join(" · ") || lb.status;
}

function setMeta(data) {
  const ed = data.edition || {};
  const bits = [ed.label || ed.id, `${data.entries.length} ${t("meta_models")}`, ed.harness,
    `${t("meta_updated")} ${String(data.generated_utc).slice(0, 10)}`].filter(Boolean);
  document.getElementById("meta").textContent = bits.join(" · ");
}

// --- board ---------------------------------------------------------------------------------------
function renderTiles(data) {
  const es = data.entries;
  const best = es.reduce((a, b) => (b.pass.rate > a.pass.rate ? b : a), es[0]);
  const lim = (data.edition || {}).limits || {};
  const tiles = [
    [num(es.length), t("tile_models"), false],
    [num(Math.max(...es.map((e) => e.tasks))), t("tile_tasks"), false],
    [pct(best.pass.rate), t("tile_best"), true],
    [lim.max_turns ? num(lim.max_turns) : "–", t("tile_turns"), false],
  ];
  document.getElementById("tiles").replaceChildren(...tiles.map(([big, label, key]) =>
    h("div", { class: "tile" + (key ? " key" : "") }, h("b", { text: big }), h("span", { text: label }))));
}

function renderRanking(data) {
  document.getElementById("legend").replaceChildren(...OUTCOMES.map((k) =>
    h("span", {}, h("i", { class: "sw " + k }), t(k))));
  const rows = [...data.entries].sort((a, b) => a.rank - b.rank || b.pass.rate - a.pass.rate);
  document.getElementById("ranking").replaceChildren(...rows.map((e) => {
    const total = OUTCOMES.reduce((s, k) => s + (e.outcomes[k] || 0), 0) || 1;
    const segs = OUTCOMES.filter((k) => e.outcomes[k] > 0).map((k) => {
      const share = e.outcomes[k] / total;
      return h("div", { class: "seg " + k, style: `flex:${e.outcomes[k]} 0 0`, title: `${t(k)}: ${e.outcomes[k]} / ${total}` },
        share >= 0.07 ? String(e.outcomes[k]) : null);
    });
    const label = `${e.name}: ` + OUTCOMES.map((k) => `${t(k)} ${e.outcomes[k]}`).join(", ");
    return h("div", { class: "rankrow" },
      h("div", { class: "badge" + (e.rank === 1 ? " top" : ""), title: e.tied ? t("tied") : null, text: `#${e.rank}${e.tied ? " =" : ""}` }),
      h("div", { class: "who" }, h("strong", { translate: "no", text: e.name }), chips(e)),
      h("div", { class: "stack", role: "img", "aria-label": label }, segs),
      h("div", { class: "big" }, pct(e.pass.rate), h("small", { text: `${e.pass.k}/${e.pass.n}` })));
  }));
}

const COLUMNS = [
  { key: "rank", label: "c_rank", get: (e) => e.rank, asc: true },
  { key: "name", label: "c_model", get: (e) => e.name.toLowerCase(), asc: true },
  { key: "pass", label: "c_pass", dir: "↑", get: (e) => e.pass.rate, cell: (e) => meter(e.pass) },
  { key: "coding", label: "c_coding", dir: "↑", get: (e) => e.coding_pass?.rate ?? -1, cell: (e) => meter(e.coding_pass) },
  { key: "traps", label: "c_traps", dir: "↑", get: (e) => e.trap_pass?.rate ?? -1, cell: (e) => meter(e.trap_pass) },
  { key: "stuck", label: "c_stuck", dir: "↓", get: (e) => e.stuck.rate, asc: true, cell: (e) => meter(e.stuck, true) },
  { key: "loop", label: "c_loop", dir: "↓", get: (e) => e.loop.rate, asc: true, cell: (e) => meter(e.loop, true) },
  { key: "nf", label: "c_nf", dir: "↓", get: (e) => e.not_finished.rate, asc: true, cell: (e) => meter(e.not_finished, true) },
  { key: "lb", label: "c_lb", get: (e) => e.loopsbench?.resolved ?? -1, cell: (e) => h("span", { class: "muted", text: loopsbenchText(e.loopsbench) }),
    when: (entries) => entries.some((e) => e.loopsbench && e.loopsbench.status !== "not_run") },
];

function smallTable(headers, rows) {
  return h("div", { class: "scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, headers.map((x) => h("th", { scope: "col", text: x })))),
    h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, c)))))));
}

function detail(e, minSamples) {
  const kinds = { family: "d_family", lang: "d_lang", trap: "d_trap" };
  const blocks = Object.entries(kinds).map(([kind, title]) => {
    const rows = e.breakdown.filter((b) => b.kind === kind);
    if (!rows.length) return null;
    return h("div", {}, h("h3", { text: t(title) }),
      smallTable(["", t("c_pass"), t("c_loop")],
        rows.map((b) => [h("span", { translate: "no", text: b.name }), meter(b.pass), meter(b.loop, true)])));
  });
  const profiles = h("div", {}, h("h3", { text: t("d_profiles") }),
    smallTable([t("d_penalty"), t("d_reasoning"), t("c_pass"), t("c_stuck"), t("c_loop"), t("c_nf"), t("d_sampling"), t("d_version")],
      e.profiles.map((p) => [
        h("span", {}, h("span", { translate: "no", text: p.penalty }), p.default ? h("span", { class: "chip warn", text: t("ranked") }) : null),
        p.thinking === null ? "–" : t(p.thinking ? "on" : "off"),
        meter(p.pass), meter(p.stuck, true), meter(p.loop, true), meter(p.not_finished, true),
        h("span", { class: "muted wrap", translate: "no", text: sampling(p.sampling) }),
        h("span", { class: "muted", translate: "no", text: version(p.bench) })])));
  const s = e.limits || {};
  const facts = [
    ["d_weights", REPO.test(e.weights_repo || "")
      ? h("a", { href: `https://huggingface.co/${e.weights_repo}`, rel: "noopener", translate: "no", text: e.weights_repo })
      : (e.weights_repo || null)],
    ["d_file", e.weights_file], ["d_kind", e.kind],
    ["d_attempts", `${num(e.n)} = ${num(e.tasks)} × ${num(e.samples)}`],
    ["d_isolated", pct(e.sandboxed_frac)],
    ["d_limits", s.max_turns ? `${num(s.max_turns)} · ${num(s.max_tokens)} · ${num(s.context_window)}` : null],
    ["d_sampling", h("span", { translate: "no", text: sampling(e.sampling) })],
    ["d_server", [e.server, e.harness_version, e.hardware].filter(Boolean).join(" · ") || null],
    ["d_version", h("span", { translate: "no", text: version(e.bench) })],
    ["d_tokens", num(e.completion_tokens_mean)], ["d_reason", num(e.reasoning_chars_mean)],
    ["d_think_step", e.reasoning_tokens_per_step == null ? null
      : `${num(e.reasoning_tokens_per_step)} · ${num(e.reasoning_tokens_step_max)} · ${pct(e.reasoning_token_share)}`],
    ["d_think_cap", e.thinking_capped && e.reasoning_tokens_per_step != null
      ? `${num(e.thinking_capped.k)} / ${num(e.thinking_capped.n)} (${num(e.thinking_capped.steps)})` : null],
    ["d_endings", Object.entries(e.endings || {}).map(([k, v]) => `${k} ${v}`).join(" · ")],
    ["d_notes", e.notes],
    ["d_edit", e.edit ? h("a", { href: `edits.html#edit-${e.id}`, text: t("d_edit_link", { base: e.base_model }) }) : null],
  ].filter(([, v]) => v !== null && v !== undefined && v !== "");
  const dl = h("dl", {}, facts.flatMap(([k, v]) => [h("dt", { text: t(k) }), h("dd", {}, v)]));
  const warn = e.provisional ? h("p", { class: "note", text: t("prov_note", { n: minSamples }) }) : null;
  return h("div", { class: "detail" }, warn, h("h3", { text: t("d_run") }), dl, profiles, h("div", { class: "grid" }, blocks));
}

const view = { sort: { key: "rank", asc: true }, open: new Set() };
function renderTable(data) {
  const table = document.getElementById("board");
  // a column with `when` is shown only if some entry has a value for it
  const columns = COLUMNS.filter((c) => !c.when || c.when(data.entries));
  const col = columns.find((c) => c.key === view.sort.key);
  const rows = [...data.entries].sort((a, b) => {
    const x = col.get(a), y = col.get(b);
    return (x < y ? -1 : x > y ? 1 : a.rank - b.rank) * (view.sort.asc ? 1 : -1);
  });
  const head = h("thead", {}, h("tr", {}, columns.map((c) => {
    const btn = h("button", { type: "button", title: c.dir ? t(c.dir === "↑" ? "up" : "down") : null },
      t(c.label), c.dir ? h("span", { class: "dir", "aria-hidden": "true", text: c.dir }) : null);
    btn.addEventListener("click", () => {
      view.sort = view.sort.key === c.key ? { key: c.key, asc: !view.sort.asc } : { key: c.key, asc: !!c.asc };
      renderTable(data);
    });
    return h("th", { scope: "col", "aria-sort": view.sort.key === c.key ? (view.sort.asc ? "ascending" : "descending") : null }, btn);
  })));
  const body = h("tbody", {});
  for (const e of rows) {
    const tr = h("tr", { class: "row", tabindex: 0, "aria-expanded": view.open.has(e.id) ? "true" : "false" },
      columns.map((c) => {
        if (c.key === "name") return h("td", { class: "model" }, h("strong", { translate: "no", text: e.name }), chips(e));
        if (c.key === "rank") return h("td", { text: `#${e.rank}${e.tied ? " =" : ""}` });
        return h("td", {}, c.cell(e));
      }));
    const toggle = () => { view.open.has(e.id) ? view.open.delete(e.id) : view.open.add(e.id); renderTable(data); };
    tr.addEventListener("click", toggle);
    tr.addEventListener("keydown", (ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); toggle(); } });
    body.append(tr);
    if (view.open.has(e.id)) body.append(h("tr", { class: "detail" }, h("td", { colspan: columns.length }, detail(e, data.min_samples))));
  }
  table.replaceChildren(head, body);
}

// Opt-in suites: listed for the models that ran them, in board order. They never rank.
function renderSuites(data) {
  const rows = [...data.entries].sort((a, b) => a.rank - b.rank || b.pass.rate - a.pass.rate)
    .flatMap((e) => (e.suites || []).map((s) => [e, s]));
  document.getElementById("suites-block").hidden = rows.length === 0;
  if (!rows.length) return;
  const heads = [t("c_model"), t("c_suite"), t("c_pass") + " ↑", t("c_stuck") + " ↓", t("c_loop") + " ↓",
    t("c_nf") + " ↓", t("d_attempts")];
  const head = h("thead", {}, h("tr", {}, heads.map((x) => h("th", { scope: "col", text: x }))));
  const body = h("tbody", {}, rows.map(([e, s]) => h("tr", {},
    h("td", { class: "model" }, h("strong", { translate: "no", text: e.name })),
    h("td", {}, h("span", { class: "chip", translate: "no", title: (data.extra_suites || {})[s.suite] || null, text: s.suite }),
      h("span", { class: "chip", translate: "no", text: s.harness }),
      s.provisional ? h("span", { class: "chip warn", text: t("provisional") }) : null),
    h("td", {}, meter(s.pass)), h("td", {}, meter(s.stuck, true)), h("td", {}, meter(s.loop, true)),
    h("td", {}, meter(s.not_finished, true)),
    h("td", { text: `${num(s.n)} = ${num(s.tasks)} × ${num(s.samples)}` }))));
  document.getElementById("suites-table").replaceChildren(head, body);
}

function renderBoard(data) {
  renderTiles(data);
  renderRanking(data);
  renderTable(data);
  renderSuites(data);
}

// --- methodology ---------------------------------------------------------------------------------
function renderMethodology(data) {
  const ed = data.edition || {};
  const lim = ed.limits || {};
  const facts = [["e_edition", ed.label || ed.id], ["e_date", ed.date], ["e_harness", ed.harness], ["e_server", ed.server],
    ["e_hardware", ed.hardware], ["e_limits", Object.entries(lim).map(([k, v]) => `${k} ${v}`).join(" · ")],
    ["e_generated", data.generated_utc]].filter(([, v]) => v);
  document.getElementById("edition-facts").replaceChildren(
    ...facts.flatMap(([k, v]) => [h("dt", { text: t(k) }), h("dd", { text: String(v) })]));
  document.getElementById("suites").replaceChildren(
    ...Object.entries(ed.suites || {}).map(([k, v]) => h("li", {}, h("strong", { text: k + ": " }), v)));
  const extra = Object.entries(data.extra_suites || {});
  document.getElementById("extra-suites-block").hidden = extra.length === 0;
  document.getElementById("extra-suites").replaceChildren(
    ...extra.map(([k, v]) => h("li", {}, h("strong", { text: k + ": " }), v)));
  document.getElementById("caveats").replaceChildren(...(ed.caveats || []).map((c) => h("li", { text: c })));
}

// --- edited models -------------------------------------------------------------------------------
const HTTPS = /^https:\/\/[A-Za-z0-9.-]+(\/[A-Za-z0-9._~%/+=&?#:@!-]*)?$/;
const link = (url, text) => (HTTPS.test(url || "") ? h("a", { href: url, rel: "noopener", target: "_blank", text }) : null);

function editCard(e, byId) {
  const ed = e.edit;
  const base = byId.get(e.base_model);
  const baseName = base ? base.name : e.base_model;
  const rows = [base, e].filter(Boolean).map((x) => [
    h("span", { translate: "no" }, h("strong", { text: x.name }), x === e ? h("span", { class: "chip edit", text: t("edited") }) : null),
    meter(x.pass), meter(x.stuck, true), meter(x.loop, true), meter(x.not_finished, true)]);
  const facts = [
    ["x_base", REPO.test(e.base_model || "") && !base
      ? h("a", { href: `https://huggingface.co/${e.base_model}`, rel: "noopener", translate: "no", text: e.base_model })
      : h("span", { translate: "no", text: baseName })],
    ["x_method", ed.method], ["x_why", ed.summary], ["x_data", ed.data],
    ["x_report", link(ed.report, ed.report)], ["x_code", link(ed.code, ed.code)],
  ].filter(([, v]) => v !== null && v !== undefined && v !== "");
  return h("section", { class: "panel pad edit-card", id: `edit-${e.id}` },
    h("h2", {}, h("span", { translate: "no", text: e.name })), h("div", { class: "who" }, chips(e)),
    h("dl", {}, facts.flatMap(([k, v]) => [h("dt", { text: t(k) }), h("dd", {}, v)])),
    h("h3", { text: t("x_changes") }),
    smallTable([t("x_module"), t("x_layers"), t("x_change")], ed.changes.map((c) => [
      h("span", { translate: "no", text: c.module }), c.layers.map((n) => num(n)).join(", "), c.change])),
    h("h3", { text: t(base ? "x_vs_base" : "x_result") }),
    smallTable(["", t("c_pass"), t("c_stuck"), t("c_loop"), t("c_nf")], rows),
    base ? null : h("p", { class: "note", text: t("x_no_base") }));
}

function renderEdits(data) {
  const byId = new Map(data.entries.map((e) => [e.id, e]));
  const edited = data.entries.filter((e) => e.edit).sort((a, b) => a.name.localeCompare(b.name));
  document.getElementById("edits-empty").hidden = edited.length > 0;
  document.getElementById("edits").replaceChildren(...edited.map((e) => editCard(e, byId)));
  if (location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

// --- loops by harness (from another board's public trajectories) ---------------------------------
const BENCH_NAMES = { "terminal-bench-2.1": "Terminal-Bench 2.1", "deep-swe": "DeepSWE v1.1" };
const hbSort = { key: "tool_loop", bench: null, asc: false };

// Our own Harbor runs: small models, a few tasks, one attempt each.
function renderLocalRuns(data) {
  const hr = data.harness_runs;
  document.getElementById("hr").hidden = !hr;
  if (!hr) return;
  const src = hr.source || {};
  document.getElementById("hr-meta").replaceChildren(
    [src.name, src.hardware, `${num(hr.n_trials)} ${t("hb_trials")}`].filter(Boolean).join(" · "));
  const cols = [["solved", "hr_c_solved"], ["loop", "hr_c_loop"], ["stuck", "hb_c_stuck"],
    ["timeout", "hr_c_timeout"], ["steps", "hr_c_steps"]];
  const head = h("tr", {}, h("th", { text: t("hr_c_model") }), h("th", { text: t("hb_c_harness") }),
    cols.map(([, label]) => h("th", { text: t(label) })));
  const cell = (r, k) => (k === "steps" ? num(r.steps) : `${r[k]} / ${r.n}`);
  const body = h("tbody", {}, hr.rows.map((r) => h("tr", {},
    h("td", { translate: "no", text: r.model }), h("td", { translate: "no" }, h("strong", { text: r.harness })),
    cols.map(([k]) => h("td", { title: k === "solved" ? r.trials.filter((x) => x.pass).map((x) => x.task).join(", ") : null,
      text: cell(r, k) })))));
  document.getElementById("hr-table").replaceChildren(h("thead", {}, head), body);
  document.getElementById("hr-notes").replaceChildren(
    ...["hr_n1", "hr_n2", "hr_n3"].map((k) => h("li", { text: t(k) })),
    h("li", {}, t("hr_tasks"), " ", h("span", { translate: "no", text: hr.tasks.join(", ") })),
    ...(src.note ? [h("li", { text: src.note })] : []));
}

// Another harness against pi on the board's own tasks, one attempt per task on each side.
function renderCompare(data) {
  const hc = data.harness_compare;
  document.getElementById("hc").hidden = !hc;
  if (!hc) return;
  const src = hc.source || {};
  document.getElementById("hc-meta").replaceChildren(src.hardware || "");
  const cols = [["solved", "hr_c_solved"], ["loop", "hr_c_loop"], ["stuck", "hb_c_stuck"],
    ["turn_cap", "hc_c_turncap"], ["timeout", "hr_c_timeout"], ["steps", "hr_c_steps"]];
  const head = h("tr", {}, h("th", { text: t("hr_c_model") }), h("th", { text: t("hb_c_harness") }),
    cols.map(([, label]) => h("th", { text: t(label) })));
  const body = h("tbody", {}, hc.models.flatMap((m) => m.rows.map((r) => h("tr", {},
    h("td", { translate: "no", text: m.name }), h("td", { translate: "no" }, h("strong", { text: r.harness })),
    cols.map(([k]) => {
      const spread = r.min && r.min[k] !== r.max[k] ? `${num(r.min[k])}–${num(r.max[k])}` : num((r.min || r)[k]);
      return h("td", { text: k === "steps" ? spread : `${spread} / ${r.n}` });
    })))));
  document.getElementById("hc-table").replaceChildren(h("thead", {}, head), body);
  document.getElementById("hc-notes").replaceChildren(
    ...["hc_n1", "hc_n2"].map((k) => h("li", { text: t(k) })),
    ...(src.note ? [h("li", { text: src.note })] : []));
}

function renderHarnesses(data) {
  renderCompare(data);
  renderLocalRuns(data);
  const hb = data.harness_board;
  document.getElementById("hb-empty").hidden = Boolean(hb);
  if (!hb) return;
  const src = hb.source || {};
  document.getElementById("meta").replaceChildren(  // this page's own counts, not the board's
    t("hb_from"), " ", link(src.url, src.name) || src.name || "", src.release ? ` ${src.release}` : "",
    ` · ${num(hb.n_trials)} ${t("hb_trials")} · ${hb.harnesses.length} ${t("hb_harnesses")}`);
  const order = Object.keys(BENCH_NAMES);
  const rank = (b) => (order.includes(b) ? order.indexOf(b) : order.length);
  const benches = [...hb.benchmarks].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
  hbSort.bench = hbSort.bench || benches[0];
  const metrics = [["tool_loop", "hb_c_loop", true], ["stuck", "hb_c_stuck", true], ["pass", "hb_c_pass", false]];
  const value = (row, key, bench) => ((row.cells[bench] || {})[key] || {}).rate ?? -1;
  const rows = [...hb.harnesses].sort((a, b) => {
    const d = value(a, hbSort.key, hbSort.bench) - value(b, hbSort.key, hbSort.bench);
    return (hbSort.asc ? d : -d) || a.harness.localeCompare(b.harness);
  });
  const sortBtn = (key, bench, label) => {
    const on = hbSort.key === key && hbSort.bench === bench;
    const btn = h("button", { type: "button", class: on ? "on" : null, "aria-pressed": on ? "true" : "false" },
      label, on ? (hbSort.asc ? " ↑" : " ↓") : "");
    btn.addEventListener("click", () => {
      hbSort.asc = on ? !hbSort.asc : false;
      hbSort.key = key; hbSort.bench = bench;
      renderHarnesses(data);
    });
    return btn;
  };
  const head1 = h("tr", {}, h("th", { rowspan: 2, text: t("hb_c_harness") }),
    benches.map((b) => h("th", { colspan: metrics.length, translate: "no", text: BENCH_NAMES[b] || b })));
  const head2 = h("tr", {}, benches.flatMap((b) => metrics.map(([k, label]) => h("th", {}, sortBtn(k, b, t(label))))));
  const body = h("tbody", {}, rows.map((r) => h("tr", {},
    h("td", { translate: "no" }, h("strong", { text: r.harness })),
    benches.flatMap((b) => metrics.map(([k, , lower]) => {
      const c = r.cells[b];
      return h("td", {}, c ? meter(c[k], lower) : "–");
    })))));
  document.getElementById("hb-table").replaceChildren(h("thead", {}, head1, head2), body);
  document.getElementById("hb-notes").replaceChildren(
    ...["hb_n1", "hb_n2", "hb_n3", "hb_n4", "hb_n5"].map((k) => h("li", { text: t(k, { attempt: src.attempt || "1" }) })),
    h("li", {}, t("hb_data"), " ", link(src.data, src.data) || ""));
}

const PAGES = { methodology: renderMethodology, edits: renderEdits, harnesses: renderHarnesses };

fetch("data/index.json")
  .then((r) => { if (!r.ok) throw new Error(`data/index.json: HTTP ${r.status}`); return r.json(); })
  .then((data) => {
    const draw = () => {
      applyStaticText(data);
      setMeta(data);
      (PAGES[document.body.dataset.page] || renderBoard)(data);
    };
    languageMenu(draw);
    draw();
  })
  .catch((err) => { document.querySelector("main").append(h("p", { class: "note", text: "Could not load the board: " + err.message })); });
