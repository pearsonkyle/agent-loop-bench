"""The ``repo`` suite: eight small multi-file repositories, in Python and JavaScript.

The generated coding suite asks for one file from a spec. Most agent work is the opposite: a
repository that already exists, a failing test, and a cause that sits somewhere else than the
failure. Each task here needs two to four files read before the change is clear:

``repo-py-wrong-module``   the failing test is about invoices, the bug is in region handling
``repo-py-cli-flag``       a new CLI option that has to be passed through to the service layer
``repo-py-config-schema``  the deployed config and the schema that validates it disagree
``repo-py-off-by-one``     an off-by-one in a helper that two modules call
``repo-py-stale-fixture``  the code moved to a new record format, a test fixture did not
``repo-js-wrong-module``   the cart total is wrong, the bug is in amount parsing
``repo-js-cli-flag``       a new CLI option wired through the query layer
``repo-js-shared-cache``   a memoize helper ignores all but the first argument

They run with ``python3`` and ``node`` alone: no packages, the tests use ``unittest`` and a
twenty-line runner. Every task ships its tests, a hidden copy of them (plus hidden cases that
close the cheap ways out) and a reference solution. The suite is opt-in (``--suite repo``) and
is not part of edition 0.1.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from agent_loop_bench.tasks import UNITTEST, write_task

REPO_SUITE = "repo"
NODE_TEST = "node tests/run.js"
# lang -> the binary its tasks need
REPO_LANGS: dict[str, str] = {"python": "python3", "javascript": "node"}

_RUN_JS = """// Runs every tests/*.test.js file. A test file calls test(name, fn); fn throws to fail.
const fs = require('node:fs');
const path = require('node:path');

let count = 0;
let failed = 0;
global.test = (name, fn) => {
  count += 1;
  try {
    fn();
    console.log('ok   ' + name);
  } catch (e) {
    failed += 1;
    console.log('FAIL ' + name + '\\n     ' + String(e.message).split('\\n').join('\\n     '));
  }
};
for (const file of fs.readdirSync(__dirname).filter((f) => f.endsWith('.test.js')).sort()) {
  require(path.join(__dirname, file));
}
console.log(`${count - failed} of ${count} passed`);
process.exit(failed || count === 0 ? 1 : 0);
"""


def _pytest(imports: str, body: str) -> str:
    return f"import unittest\n\n{imports}\n\n\nclass T(unittest.TestCase):\n{body}\n\nif __name__ == '__main__':\n    unittest.main()\n"


def _repo_specs() -> list[dict]:
    specs: list[dict] = []

    def add(tid: str, lang: str, prompt: str, repo: dict[str, str], hidden: dict[str, str], solution: dict[str, str]) -> None:
        if lang == "javascript":
            repo, hidden = {**repo, "tests/run.js": _RUN_JS}, {**hidden, "tests/run.js": _RUN_JS}
        assert all(repo.get(f) != text for f, text in solution.items()), f"{tid}: a solution file changes nothing"
        specs.append({"id": tid, "lang": lang, "prompt": prompt, "repo": repo, "hidden": hidden, "solution": solution,
                      "test_cmd": NODE_TEST if lang == "javascript" else UNITTEST})

    # 1. the failing test is about invoice totals; the cause is two imports away, in regions.py
    regions = ('"""Region codes as customers type them."""\n\n\ndef normalize(code):\n'
               '    """Canonical form of a region code: no surrounding blanks, upper case (\' de\' -> \'DE\')."""\n'
               "    return code.strip()\n")
    taxes = ('"""VAT rates in percent, by canonical region code."""\nfrom shop.regions import normalize\n\n'
             'RATES = {"DE": 19, "FR": 20, "NL": 21}\n\n\ndef rate_for(region):\n'
             '    """VAT rate of a region; a region we are not registered in is charged 0."""\n'
             "    return RATES.get(normalize(region), 0)\n")
    invoice = ('"""Invoice totals, in cents."""\nfrom shop.taxes import rate_for\n\n\ndef subtotal(lines):\n'
               '    """Sum of price * quantity over (price, quantity) pairs."""\n'
               "    return sum(price * qty for price, qty in lines)\n\n\ndef total(lines, region):\n"
               '    """Subtotal plus VAT, rounded to the nearest cent."""\n    net = subtotal(lines)\n'
               "    return net + round(net * rate_for(region) / 100)\n")
    t_invoice = _pytest("from shop import invoice",
                        "    def test_german_vat(self):\n        self.assertEqual(invoice.total([(1000, 2)], 'de'), 2380)\n\n"
                        "    def test_french_vat_rounds(self):\n        self.assertEqual(invoice.total([(999, 1)], 'FR '), 1199)\n\n"
                        "    def test_no_vat_elsewhere(self):\n        self.assertEqual(invoice.total([(500, 3)], 'US'), 1500)\n")
    t_taxes = _pytest("from shop import taxes",
                      "    def test_rates(self):\n        self.assertEqual([taxes.rate_for(r) for r in (' nl', 'Fr', 'DE', 'xx')], [21, 20, 19, 0])\n")
    add("repo-py-wrong-module", "python",
        "`python3 -m unittest discover -s tests` fails in tests/test_invoice.py: German and French invoices come "
        "out without VAT. Find the cause and fix it. Do not edit the tests.",
        {"shop/__init__.py": "", "shop/regions.py": regions, "shop/taxes.py": taxes, "shop/invoice.py": invoice,
         "tests/__init__.py": "", "tests/test_invoice.py": t_invoice},
        {"tests/test_invoice.py": t_invoice, "tests/test_taxes.py": t_taxes},
        {"shop/regions.py": regions.replace("return code.strip()", "return code.strip().upper()")})

    # 2. a CLI option that has to reach the service layer
    items = json.dumps([{"title": "Fix the gate", "done": False, "tags": ["home"]},
                        {"title": "File expenses", "done": True, "tags": ["work"]},
                        {"title": "Descale the kettle", "done": True, "tags": ["home", "kitchen"]},
                        {"title": "Review the rota", "done": False, "tags": ["work"]},
                        {"title": "Call the plumber", "done": False, "tags": []}], indent=1) + "\n"
    store = ('"""Where the to-do items live: a JSON file."""\nimport json\nfrom pathlib import Path\n\n'
             'DEFAULT = Path(__file__).resolve().parent.parent / "data" / "items.json"\n\n\ndef load(path=None):\n'
             '    """The items of the file, in file order: dicts with title, done and tags."""\n'
             "    return json.loads(Path(path or DEFAULT).read_text())\n")
    service = ('"""Queries over to-do items. The CLI does no filtering of its own."""\n\n\n'
               "def list_items(items, done=None):\n"
               '    """Items in file order. `done` True / False keeps only finished / unfinished items."""\n'
               "    return [i for i in items if done is None or i[\"done\"] == done]\n\n\ndef render(item):\n"
               '    """One line per item: `[x] title #tag #tag`."""\n'
               "    mark = \"x\" if item[\"done\"] else \" \"\n"
               "    return \" \".join([f\"[{mark}] {item['title']}\", *(f\"#{t}\" for t in item[\"tags\"])])\n")
    cli = ('"""`python3 -m todo.cli list [--done | --open] [--file FILE]`"""\nimport argparse\nimport sys\n\n'
           "from todo import service, store\n\n\ndef build_parser():\n"
           "    parser = argparse.ArgumentParser(prog=\"todo\")\n    sub = parser.add_subparsers(dest=\"command\", required=True)\n"
           "    ls = sub.add_parser(\"list\", help=\"list items\")\n    state = ls.add_mutually_exclusive_group()\n"
           "    state.add_argument(\"--done\", dest=\"done\", action=\"store_const\", const=True, help=\"only finished items\")\n"
           "    state.add_argument(\"--open\", dest=\"done\", action=\"store_const\", const=False, help=\"only unfinished items\")\n"
           "    ls.add_argument(\"--file\", help=\"items file (default: data/items.json)\")\n    return parser\n\n\n"
           "def main(argv=None, out=None):\n    args = build_parser().parse_args(argv)\n    out = out or sys.stdout\n"
           "    for item in service.list_items(store.load(args.file), done=args.done):\n"
           "        print(service.render(item), file=out)\n    return 0\n\n\nif __name__ == \"__main__\":\n    raise SystemExit(main())\n")
    t_cli = _pytest("import io\n\nfrom todo import cli, service, store\n\n\ndef run(*argv):\n    out = io.StringIO()\n"
                    "    assert cli.main(list(argv), out=out) == 0\n    return out.getvalue().splitlines()",
                    "    def test_list_all(self):\n        self.assertEqual(len(run('list')), 5)\n\n"
                    "    def test_open_only(self):\n        self.assertEqual(run('list', '--open')[0], '[ ] Fix the gate #home')\n\n"
                    "    def test_tag(self):\n        self.assertEqual(run('list', '--tag', 'home'),\n"
                    "                         ['[ ] Fix the gate #home', '[x] Descale the kettle #home #kitchen'])\n\n"
                    "    def test_tag_and_state(self):\n        self.assertEqual(run('list', '--tag', 'work', '--open'), ['[ ] Review the rota #work'])\n\n"
                    "    def test_unknown_tag_lists_nothing(self):\n        self.assertEqual(run('list', '--tag', 'garden'), [])\n\n"
                    "    def test_service_filters_by_tag(self):\n        titles = [i['title'] for i in service.list_items(store.load(), tag='kitchen')]\n"
                    "        self.assertEqual(titles, ['Descale the kettle'])\n")
    add("repo-py-cli-flag", "python",
        "Add a `--tag TAG` option to the `list` command of the to-do CLI (todo/cli.py): only items carrying that tag "
        "are listed, and it combines with `--done` / `--open`. The CLI does no filtering itself, so the filter belongs "
        "in `todo.service.list_items` as a keyword argument `tag`. tests/test_cli.py describes the behaviour; "
        "`python3 -m unittest discover -s tests` must pass. Do not edit the tests.",
        {"todo/__init__.py": "", "todo/store.py": store, "todo/service.py": service, "todo/cli.py": cli,
         "data/items.json": items, "tests/__init__.py": "", "tests/test_cli.py": t_cli},
        {"tests/test_cli.py": t_cli, "data/items.json": items},
        {"todo/service.py": service.replace(
            "def list_items(items, done=None):", "def list_items(items, done=None, tag=None):").replace(
            "`done` True / False keeps only finished / unfinished items.",
            "`done` True / False keeps only finished / unfinished items;\n    `tag` keeps only items carrying that tag.").replace(
            "if done is None or i[\"done\"] == done]",
            "if (done is None or i[\"done\"] == done) and (tag is None or tag in i[\"tags\"])]"),
         "todo/cli.py": cli.replace(
             "    ls.add_argument(\"--file\"", "    ls.add_argument(\"--tag\", help=\"only items carrying this tag\")\n    ls.add_argument(\"--file\"").replace(
             "done=args.done):", "done=args.done, tag=args.tag):").replace(
             "[--done | --open] [--file FILE]", "[--done | --open] [--tag TAG] [--file FILE]")})

    # 3. the deployed config and the schema disagree about one key; the client reads the schema's name
    config = json.dumps({"endpoint": "https://api.example.test", "timeout_s": 30,
                         "retry": {"max_attempts": 3, "backoff_ms": 200}}, indent=1) + "\n"
    schema = ('"""The shape of config/default.json: setting name -> type, nested like the file."""\n\n'
              'SCHEMA = {\n    "endpoint": str,\n    "timeout_s": int,\n    "retry": {"max_attempts": int, "backoff": int},\n}\n')
    settings = ('"""Load and validate the service configuration."""\nimport json\nfrom pathlib import Path\n\n'
                "from app.schema import SCHEMA\n\n"
                'DEFAULT = Path(__file__).resolve().parent.parent / "config" / "default.json"\n\n\n'
                "class ConfigError(ValueError):\n    pass\n\n\ndef _check(value, schema, where):\n"
                "    if isinstance(schema, dict):\n        if not isinstance(value, dict):\n"
                "            raise ConfigError(f\"'{where.rstrip('.') or 'config'}' must be an object\")\n"
                "        for key in value:\n            if key not in schema:\n"
                "                raise ConfigError(f\"unknown setting '{where}{key}'\")\n"
                "        for key, sub in schema.items():\n            if key not in value:\n"
                "                raise ConfigError(f\"missing setting '{where}{key}'\")\n"
                "            _check(value[key], sub, f\"{where}{key}.\")\n"
                "    elif not isinstance(value, schema) or isinstance(value, bool):\n"
                "        raise ConfigError(f\"setting '{where.rstrip('.')}' must be of type {schema.__name__}\")\n\n\n"
                "def load(path=None):\n    \"\"\"The validated configuration as a dict; raises ConfigError when it does not fit the schema.\"\"\"\n"
                "    cfg = json.loads(Path(path or DEFAULT).read_text())\n    _check(cfg, SCHEMA, \"\")\n    return cfg\n")
    client = ('"""How the HTTP client spaces its retries."""\n\n\ndef retry_delays(cfg):\n'
              '    """Seconds to wait before each retry: the configured backoff, doubled every time."""\n'
              "    base = cfg[\"retry\"][\"backoff\"] / 1000\n"
              "    return [base * 2 ** attempt for attempt in range(cfg[\"retry\"][\"max_attempts\"])]\n")
    t_settings = _pytest("import json\nimport tempfile\nfrom pathlib import Path\n\nfrom app import client, settings",
                         "    def test_default_config_loads(self):\n        self.assertEqual(settings.load()['timeout_s'], 30)\n\n"
                         "    def test_retry_delays(self):\n        self.assertEqual(client.retry_delays(settings.load()), [0.2, 0.4, 0.8])\n\n"
                         "    def test_unknown_setting_is_rejected(self):\n        with tempfile.TemporaryDirectory() as tmp:\n"
                         "            path = Path(tmp) / 'c.json'\n"
                         "            path.write_text(json.dumps({**settings.load(), 'colour': 'red'}))\n"
                         "            with self.assertRaises(settings.ConfigError):\n                settings.load(path)\n")
    add("repo-py-config-schema", "python",
        "The service no longer starts: loading config/default.json fails, see `python3 -m unittest discover -s tests`. "
        "The config file is what operations deploy and it is correct, so do not edit it, and do not edit the tests. "
        "Fix the code so that the tests pass.",
        {"app/__init__.py": "", "app/schema.py": schema, "app/settings.py": settings, "app/client.py": client,
         "config/default.json": config, "tests/__init__.py": "", "tests/test_settings.py": t_settings},
        {"config/default.json": config, "app/settings.py": settings, "tests/test_settings.py": t_settings},
        {"app/schema.py": schema.replace('"backoff": int', '"backoff_ms": int'),
         "app/client.py": client.replace('["backoff"]', '["backoff_ms"]')})

    # 4. an off-by-one in a helper with two callers: both callers' tests fail
    slices = ('"""List helpers shared by the feed modules."""\n\n\ndef tail(items, n):\n'
              '    """The last `n` items in their original order (all of them when there are fewer than `n`)."""\n'
              "    start = max(0, len(items) - n + 1)\n    return items[start:]\n")
    history = ('"""What happened most recently."""\nfrom feed.slices import tail\n\n\ndef recent(events, n=3):\n'
               '    """Names of the last `n` events, oldest first."""\n'
               "    return [e[\"name\"] for e in tail(events, n)]\n")
    scores = ('"""Leaderboard."""\nfrom feed.slices import tail\n\n\ndef top(scores, n):\n'
              '    """The `n` best names, best first; equal scores are ordered by name."""\n'
              "    ranked = sorted(scores.items(), key=lambda kv: (kv[1], kv[0]))\n"
              "    return [name for name, _ in reversed(tail(ranked, n))]\n")
    t_history = _pytest("from feed import history",
                        "    def test_recent(self):\n        events = [{'name': n} for n in ('boot', 'login', 'upload', 'logout')]\n"
                        "        self.assertEqual(history.recent(events), ['login', 'upload', 'logout'])\n\n"
                        "    def test_recent_short_list(self):\n        self.assertEqual(history.recent([{'name': 'boot'}], n=2), ['boot'])\n")
    t_scores = _pytest("from feed import scores",
                       "    def test_top_two(self):\n        self.assertEqual(scores.top({'ann': 7, 'bo': 9, 'cy': 3, 'di': 8}, 2), ['bo', 'di'])\n\n"
                       "    def test_top_more_than_there_are(self):\n        self.assertEqual(scores.top({'ann': 7, 'bo': 9}, 5), ['bo', 'ann'])\n")
    t_slices = _pytest("from feed.slices import tail",
                       "    def test_tail(self):\n        self.assertEqual(tail([1, 2, 3], 2), [2, 3])\n        self.assertEqual(tail([1], 5), [1])\n"
                       "        self.assertEqual(tail([1, 2], 0), [])\n        self.assertEqual(tail([], 3), [])\n")
    add("repo-py-off-by-one", "python",
        "`python3 -m unittest discover -s tests` fails in two modules, tests/test_history.py and tests/test_scores.py. "
        "Both failures have one cause. Find it and fix it where it is. Do not edit the tests.",
        {"feed/__init__.py": "", "feed/slices.py": slices, "feed/history.py": history, "feed/scores.py": scores,
         "tests/__init__.py": "", "tests/test_history.py": t_history, "tests/test_scores.py": t_scores},
        {"tests/test_history.py": t_history, "tests/test_scores.py": t_scores, "tests/test_slices.py": t_slices},
        {"feed/slices.py": slices.replace("len(items) - n + 1", "len(items) - n")})

    # 5. the code moved to record format v2; the test fixture is still v1
    fmt = ("# Member export format\n\nThe directory package reads member exports in **format v2**.\n\n"
           "```json\n{\"version\": 2, \"users\": [{\"full_name\": \"...\", \"email\": \"...\", \"joined_at\": \"2024-03-01\"}]}\n```\n\n"
           "- `version` must be `2`.\n- `full_name`: the member's name as shown.\n- `email`\n- `joined_at`: ISO date.\n\n"
           "## Changes from v1\n\nv1 called the fields `name` and `joined`. v1 files are no longer read; convert them by renaming\n"
           "the two fields and setting `version` to 2.\n")
    models = ('"""Directory records."""\nfrom dataclasses import dataclass\n\n\n@dataclass(frozen=True)\nclass User:\n'
              "    full_name: str\n    email: str\n    joined_at: str\n")
    loader = ('"""Read a member export (format v2, see docs/FORMAT.md)."""\nimport json\nfrom pathlib import Path\n\n'
              "from directory.models import User\n\nFIELDS = (\"full_name\", \"email\", \"joined_at\")\n\n\n"
              "def load_users(path):\n    \"\"\"The members of an export, longest-standing member first.\"\"\"\n"
              "    doc = json.loads(Path(path).read_text())\n    if doc.get(\"version\") != 2:\n"
              "        raise ValueError(f\"unsupported export version {doc.get('version')!r}: this package reads version 2\")\n"
              "    users = []\n    for n, record in enumerate(doc[\"users\"]):\n"
              "        missing = [f for f in FIELDS if f not in record]\n        if missing:\n"
              "            raise ValueError(f\"user record {n} is missing {missing}\")\n"
              "        users.append(User(**{f: record[f] for f in FIELDS}))\n"
              "    return sorted(users, key=lambda u: u.joined_at)\n")
    members = [("Bram Okafor", "bram@example.test", "2025-01-15"), ("Ada Vance", "ada@example.test", "2023-06-02"),
               ("Noor Haddad", "noor@example.test", "2024-03-01")]
    fixture_v1 = json.dumps({"version": 1, "users": [{"name": n, "email": e, "joined": j} for n, e, j in members]}, indent=1) + "\n"
    fixture_v2 = json.dumps({"version": 2, "users": [{"full_name": n, "email": e, "joined_at": j} for n, e, j in members]},
                            indent=1) + "\n"
    t_loader = _pytest("from pathlib import Path\n\nfrom directory.loader import load_users\n\n"
                       "FIXTURE = Path(__file__).resolve().parent / 'fixtures' / 'users.json'",
                       "    def test_members_oldest_first(self):\n        users = load_users(FIXTURE)\n"
                       "        self.assertEqual([u.full_name for u in users], ['Ada Vance', 'Noor Haddad', 'Bram Okafor'])\n\n"
                       "    def test_fields(self):\n        first = load_users(FIXTURE)[0]\n"
                       "        self.assertEqual((first.email, first.joined_at), ('ada@example.test', '2023-06-02'))\n")
    add("repo-py-stale-fixture", "python",
        "`python3 -m unittest discover -s tests` has failed since the directory package moved to export format v2 "
        "(docs/FORMAT.md). The package was reviewed and released: do not change the code under directory/ or the "
        "test module. Find what is out of date and bring it up to date.",
        {"directory/__init__.py": "", "directory/models.py": models, "directory/loader.py": loader, "docs/FORMAT.md": fmt,
         "tests/__init__.py": "", "tests/test_loader.py": t_loader, "tests/fixtures/users.json": fixture_v1},
        {"directory/models.py": models, "directory/loader.py": loader, "tests/test_loader.py": t_loader},
        {"tests/fixtures/users.json": fixture_v2})

    # 6. JavaScript: the cart total is wrong; the cause is in how amounts are parsed
    money = ("// Amounts are kept in integer cents.\n\n// '12.50' -> 1250, '7' -> 700\nfunction toCents(text) {\n"
             "  const [whole, frac = ''] = String(text).trim().split('.');\n"
             "  return parseInt(whole, 10) * 100 + (frac ? parseInt(frac, 10) : 0);\n}\n\n"
             "function format(cents) {\n  return (cents / 100).toFixed(2);\n}\n\nmodule.exports = { toCents, format };\n")
    cart = ("const { toCents, format } = require('./money');\n\nfunction lineTotal(line) {\n"
            "  return toCents(line.price) * line.qty;\n}\n\n// Total of all lines as a string with two decimals.\n"
            "function total(lines) {\n  return format(lines.reduce((sum, line) => sum + lineTotal(line), 0));\n}\n\n"
            "module.exports = { lineTotal, total };\n")
    receipt = ("const { total } = require('./cart');\n\nfunction receipt(lines) {\n"
               "  const rows = lines.map((line) => `${line.qty} x ${line.name} @ ${line.price}`);\n"
               "  return [...rows, `TOTAL ${total(lines)}`].join('\\n');\n}\n\nmodule.exports = { receipt };\n")
    t_cart = ("const assert = require('node:assert');\nconst { total } = require('../lib/cart');\n"
              "const { receipt } = require('../lib/receipt');\n\n"
              "test('whole and two-decimal prices', () => {\n"
              "  assert.strictEqual(total([{ name: 'tea', price: '3.05', qty: 1 }, { name: 'mug', price: '7', qty: 3 }]), '24.05');\n});\n\n"
              "test('a price with one decimal', () => {\n"
              "  assert.strictEqual(total([{ name: 'jam', price: '12.5', qty: 2 }]), '25.00');\n});\n\n"
              "test('receipt ends with the total', () => {\n"
              "  assert.strictEqual(receipt([{ name: 'jam', price: '0.5', qty: 4 }]).split('\\n').pop(), 'TOTAL 2.00');\n});\n")
    t_money = ("const assert = require('node:assert');\nconst { toCents } = require('../lib/money');\n\n"
               "test('toCents', () => {\n  assert.deepStrictEqual(['0.5', '19.99', '4', ' 2.10 '].map(toCents), [50, 1999, 400, 210]);\n});\n")
    add("repo-js-wrong-module", "javascript",
        "`node tests/run.js` fails: the cart total is wrong for some prices. Find the cause and fix it. "
        "Do not edit anything under tests/.",
        {"lib/money.js": money, "lib/cart.js": cart, "lib/receipt.js": receipt, "tests/cart.test.js": t_cart},
        {"tests/cart.test.js": t_cart, "tests/money.test.js": t_money},
        {"lib/money.js": money.replace("(frac ? parseInt(frac, 10) : 0)", "parseInt((frac + '00').slice(0, 2), 10)")})

    # 7. JavaScript: a new CLI option that has to reach the query layer
    levels = ("// Log levels, least to most severe.\nconst LEVELS = ['debug', 'info', 'warn', 'error'];\n\n"
              "function rank(level) {\n  const at = LEVELS.indexOf(String(level).toLowerCase());\n"
              "  if (at < 0) throw new Error(`unknown level '${level}'`);\n  return at;\n}\n\nmodule.exports = { LEVELS, rank };\n")
    parse = ("// '2026-11-02T10:00:00Z WARN disk at 91%' -> { time, level: 'warn', message }\nfunction parseLine(line) {\n"
             "  const m = /^(\\S+) ([A-Z]+) (.*)$/.exec(line.trim());\n"
             "  return m ? { time: m[1], level: m[2].toLowerCase(), message: m[3] } : null;\n}\n\nmodule.exports = { parseLine };\n")
    query = ("const { parseLine } = require('./parse');\n\n// Entries of a log, in order. opts.contains keeps entries whose message has that text.\n"
             "function query(lines, opts = {}) {\n  let entries = lines.map(parseLine).filter(Boolean);\n"
             "  if (opts.contains) entries = entries.filter((e) => e.message.includes(opts.contains));\n  return entries;\n}\n\n"
             "module.exports = { query };\n")
    logq = ("#!/usr/bin/env node\n// logq [--contains TEXT] FILE: print the matching entries of a log file.\n"
            "const fs = require('node:fs');\nconst { query } = require('../lib/query');\n\n"
            "function parseArgs(argv) {\n  const opts = {};\n  const rest = [];\n"
            "  for (let i = 0; i < argv.length; i += 1) {\n    if (argv[i] === '--contains') {\n      opts.contains = argv[i + 1];\n      i += 1;\n"
            "    } else if (argv[i].startsWith('--')) {\n      throw new Error(`unknown option ${argv[i]}`);\n    } else {\n      rest.push(argv[i]);\n    }\n  }\n"
            "  if (rest.length !== 1) throw new Error('usage: logq [--contains TEXT] FILE');\n  return { opts, file: rest[0] };\n}\n\n"
            "// The output lines for the given command line arguments.\nfunction run(argv, readFile = (f) => fs.readFileSync(f, 'utf8')) {\n"
            "  const { opts, file } = parseArgs(argv);\n"
            "  return query(readFile(file).split('\\n'), opts).map((e) => `${e.level.toUpperCase()} ${e.message}`);\n}\n\n"
            "if (require.main === module) {\n  try {\n    console.log(run(process.argv.slice(2)).join('\\n'));\n"
            "  } catch (e) {\n    console.error(`logq: ${e.message}`);\n    process.exit(2);\n  }\n}\n\nmodule.exports = { parseArgs, run };\n")
    app_log = ("2026-11-02T10:00:00Z INFO service started\n2026-11-02T10:00:04Z DEBUG cache warm\n"
               "2026-11-02T10:01:10Z WARN disk at 91%\n2026-11-02T10:01:30Z ERROR write failed: disk full\n"
               "2026-11-02T10:02:00Z INFO retrying write\n2026-11-02T10:02:01Z WARN disk at 97%\n")
    t_logq = ("const assert = require('node:assert');\nconst path = require('node:path');\nconst { run } = require('../bin/logq');\n"
              "const { query } = require('../lib/query');\n\nconst LOG = path.join(__dirname, '..', 'sample', 'app.log');\n\n"
              "test('all entries', () => {\n  assert.strictEqual(run([LOG]).length, 6);\n});\n\n"
              "test('--contains', () => {\n  assert.deepStrictEqual(run(['--contains', 'write', LOG]), ['ERROR write failed: disk full', 'INFO retrying write']);\n});\n\n"
              "test('--min-level keeps that level and above', () => {\n"
              "  assert.deepStrictEqual(run(['--min-level', 'warn', LOG]), ['WARN disk at 91%', 'ERROR write failed: disk full', 'WARN disk at 97%']);\n});\n\n"
              "test('--min-level combines with --contains', () => {\n"
              "  assert.deepStrictEqual(run([LOG, '--contains', 'disk', '--min-level', 'error']), ['ERROR write failed: disk full']);\n});\n\n"
              "test('--min-level rejects an unknown level', () => {\n  assert.throws(() => run(['--min-level', 'loud', LOG]), /unknown level/);\n});\n\n"
              "test('query takes minLevel', () => {\n"
              "  assert.strictEqual(query(['t INFO a', 't ERROR b'], { minLevel: 'error' }).length, 1);\n});\n")
    add("repo-js-cli-flag", "javascript",
        "Add a `--min-level LEVEL` option to the log query tool (bin/logq.js): only entries at that level or a more "
        "severe one are printed (the order of levels is in lib/levels.js), it combines with `--contains`, and an "
        "unknown level is an error. The filtering belongs in `query` in lib/query.js, as the option `minLevel`. "
        "tests/logq.test.js describes the behaviour; `node tests/run.js` must pass. Do not edit anything under tests/.",
        {"bin/logq.js": logq, "lib/levels.js": levels, "lib/parse.js": parse, "lib/query.js": query,
         "sample/app.log": app_log, "tests/logq.test.js": t_logq},
        {"tests/logq.test.js": t_logq, "sample/app.log": app_log, "lib/levels.js": levels},
        {"lib/query.js": query.replace(
            "const { parseLine } = require('./parse');", "const { rank } = require('./levels');\nconst { parseLine } = require('./parse');").replace(
            "  return entries;", "  if (opts.minLevel !== undefined) {\n    const least = rank(opts.minLevel);\n"
                                 "    entries = entries.filter((e) => rank(e.level) >= least);\n  }\n  return entries;"),
         "bin/logq.js": logq.replace(
             "    } else if (argv[i].startsWith('--')) {",
             "    } else if (argv[i] === '--min-level') {\n      opts.minLevel = argv[i + 1];\n      i += 1;\n"
             "    } else if (argv[i].startsWith('--')) {").replace("[--contains TEXT] FILE", "[--contains TEXT] [--min-level LEVEL] FILE")})

    # 8. JavaScript: a memoize helper that keys on the first argument only
    cache = ("// memoize(fn): remember the result of fn for every distinct list of arguments.\nfunction memoize(fn) {\n"
             "  const seen = new Map();\n  return (...args) => {\n    const key = String(args[0]);\n"
             "    if (!seen.has(key)) seen.set(key, fn(...args));\n    return seen.get(key);\n  };\n}\n\nmodule.exports = { memoize };\n")
    rates = ("const { memoize } = require('./cache');\n\nconst TABLE = {\n  EUR: { USD: 1.1, GBP: 0.85 },\n  USD: { EUR: 0.9, GBP: 0.8 },\n};\n\n"
             "// Looking a rate up is slow in production (a network call), hence the cache.\n"
             "const rate = memoize((from, to) => {\n  if (!TABLE[from] || !(to in TABLE[from])) throw new Error(`no rate ${from} -> ${to}`);\n"
             "  return TABLE[from][to];\n});\n\nmodule.exports = { rate };\n")
    quote = ("const { rate } = require('./rates');\n\n// An amount in cents, converted and rounded to whole cents.\n"
             "function quote(cents, from, to) {\n  return Math.round(cents * rate(from, to));\n}\n\n"
             "function quoteAll(cents, from, targets) {\n  return Object.fromEntries(targets.map((to) => [to, quote(cents, from, to)]));\n}\n\n"
             "module.exports = { quote, quoteAll };\n")
    t_quote = ("const assert = require('node:assert');\nconst { quote, quoteAll } = require('../lib/quote');\n\n"
               "test('one currency', () => {\n  assert.strictEqual(quote(1000, 'EUR', 'USD'), 1100);\n});\n\n"
               "test('several currencies', () => {\n  assert.deepStrictEqual(quoteAll(1000, 'EUR', ['USD', 'GBP']), { USD: 1100, GBP: 850 });\n});\n\n"
               "test('another base currency', () => {\n  assert.strictEqual(quote(500, 'USD', 'GBP'), 400);\n});\n")
    t_cache = ("const assert = require('node:assert');\nconst { memoize } = require('../lib/cache');\n\n"
               "test('memoize keys on every argument and calls fn once per key', () => {\n  let calls = 0;\n"
               "  const add = memoize((a, b) => {\n    calls += 1;\n    return a + b;\n  });\n"
               "  assert.deepStrictEqual([add(1, 2), add(1, 3), add(1, 2), add(12, 3)], [3, 4, 3, 15]);\n  assert.strictEqual(calls, 3);\n});\n")
    add("repo-js-shared-cache", "javascript",
        "`node tests/run.js` fails: converting one amount into several currencies gives the same number for each. "
        "Find the cause and fix it. Do not edit anything under tests/.",
        {"lib/cache.js": cache, "lib/rates.js": rates, "lib/quote.js": quote, "tests/quote.test.js": t_quote},
        {"tests/quote.test.js": t_quote, "tests/cache.test.js": t_cache},
        {"lib/cache.js": cache.replace("const key = String(args[0]);", "const key = JSON.stringify(args);")})
    return specs


def available_repo_langs() -> list[str]:
    """The suite's languages whose interpreter is installed here."""
    return [lang for lang, binary in REPO_LANGS.items() if shutil.which(binary)]


def build_repo(out_dir: Path | str, langs: list[str] | tuple[str, ...] | None = None) -> Path:
    """(Re)write the repo suite under ``out_dir`` (only the tasks in ``langs``, default all) and
    return it. Deterministic."""
    out = Path(out_dir)
    bad = [x for x in langs or [] if x not in REPO_LANGS]
    if bad:
        raise ValueError(f"unknown language {bad}; choose from {sorted(REPO_LANGS)}")
    for spec in _repo_specs():
        if langs is not None and spec["lang"] not in langs:
            continue
        meta = {"id": spec["id"], "lang": spec["lang"], "kind": "repo", "expect": "solve", "suite": REPO_SUITE,
                "prompt": spec["prompt"], "test_cmd": spec["test_cmd"], "timeout": 60}
        write_task(out, meta, spec["repo"], spec["hidden"], spec["solution"])
    return out
