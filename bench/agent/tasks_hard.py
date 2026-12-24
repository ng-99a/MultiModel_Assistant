"""Harder tasks (levels 8-10): distractor repos, multi-file changes, long chains under context pressure, and a
read-only investigation. Data is generated from BENCH_SEED, so a different seed gives a held-out variant of each."""
import json, random, re


def build(T, put, run_py, exact, say, write, edit, seed):
    P = __import__("pathlib").Path
    WORDS = ("ledger", "parcel", "harvest", "signal", "orchard", "beacon", "quartz", "meadow", "cobalt", "lantern",
             "falcon", "cedar", "ripple", "summit", "ember", "willow", "anchor", "prism", "tundra", "copper")

    def rng(name):
        return random.Random(f"{name}-{seed}")

    def filler(r, n):
        return "".join(f"Note: the {r.choice(WORDS)} team reviewed the {r.choice(WORDS)} {r.choice(WORDS)} and filed no change.\n"
                       for _ in range(n))

    def noise_modules(wd, r, folder, n):
        for i in range(n):
            a, b = r.choice(WORDS), r.choice(WORDS)
            put(wd, f"{folder}/{a}_{b}_{i}.py",
                f'"""Helpers for {a} {b}."""\n\n\ndef {a}_{b}_total(values):\n    return sum(values)\n\n\n'
                f'def {a}_{b}_label(value):\n    return f"{a}:{{value}}"\n')

    # ------------------------------------------------ repo_01: bug hidden among look-alikes, two files to fix
    def repo1_setup(wd):
        r = rng("repo1")
        noise_modules(wd, r, "app/reports", 25)
        noise_modules(wd, r, "app/util", 25)
        for f in ("app/__init__.py", "app/reports/__init__.py", "app/util/__init__.py", "app/billing/__init__.py",
                  "app/legacy/__init__.py"):
            put(wd, f, "")
        put(wd, "app/config.py", 'TAX_PERCENT = {"north": 5, "south": 12, "east": 18}\nDEFAULT_REGION = "north"\n')
        put(wd, "app/billing/tax.py", 'from app import config\n\n\ndef tax_rate(region):\n    """Fraction of tax for a region; unknown regions raise KeyError."""\n'
                                      '    return config.TAX_PERCENT.get(region, config.TAX_PERCENT[config.DEFAULT_REGION]) / 100\n')
        put(wd, "app/billing/invoice.py", 'from app.billing.tax import tax_rate\n\n\ndef invoice_total(lines, region):\n'
                                          '    """lines = [(unit_price_in_cents, qty)]. Tax is applied once to the subtotal; result in cents, rounded half-up."""\n'
                                          '    total = 0\n    for price, qty in lines:\n        total += int(price * qty * (1 + tax_rate(region)))\n    return total\n')
        put(wd, "app/legacy/invoice.py", '# Old implementation, kept for reference. Not imported anywhere.\ndef invoice_total(lines, region):\n'
                                         '    return sum(p * q for p, q in lines)\n')
        put(wd, "README.md", "Billing lives in app/billing. app/legacy is dead code.\n")

    def repo1_gold(wd):
        put(wd, "app/billing/tax.py", 'from app import config\n\n\ndef tax_rate(region):\n    return config.TAX_PERCENT[region] / 100\n')
        put(wd, "app/billing/invoice.py", 'from app import config\n\n\ndef invoice_total(lines, region):\n'
                                          '    subtotal = sum(p * q for p, q in lines)\n    pct = config.TAX_PERCENT[region]\n'
                                          '    return (subtotal * (100 + pct) + 50) // 100\n')
        return ""

    def repo1_check(wd, text):
        return run_py(wd, '''from app.billing.invoice import invoice_total as t
from app.billing.tax import tax_rate
assert t([(33, 1)] * 3, "south") == 111
assert t([(10, 1)], "north") == 11
assert t([(1999, 3), (5, 7)], "east") == 7118
assert t([], "north") == 0
assert tax_rate("east") == 0.18
for f in (lambda: tax_rate("west"), lambda: t([(100, 1)], "west")):
    try:
        f()
    except KeyError:
        continue
    raise SystemExit("unknown region accepted")
''')

    # ------------------------------------------------ repo_02: rename across many call sites, keep an alias
    callers = [f"svc/handlers/h{i:02d}.py" for i in range(14)]

    def repo2_setup(wd):
        r = rng("repo2")
        put(wd, "svc/__init__.py", "")
        put(wd, "svc/handlers/__init__.py", "")
        put(wd, "svc/users.py", 'USERS = {1: "asha", 2: "ben", 3: "chen"}\n\n\ndef get_user(uid):\n    return USERS.get(uid)\n')
        put(wd, "svc/cache.py", '# unrelated: has its own get_user on a cache object; do not rename\nclass SessionCache:\n'
                                '    def get_user(self, token):\n        return {"t1": "asha"}.get(token)\n')
        for i, f in enumerate(callers):
            style = r.choice(["from", "module", "alias"])
            body = {"from": 'from svc.users import get_user\n\n\ndef handle(uid):\n    return get_user(uid)\n',
                    "module": 'from svc import users\n\n\ndef handle(uid):\n    return users.get_user(uid)\n',
                    "alias": 'from svc.users import get_user as lookup\n\n\ndef handle(uid):\n    return lookup(uid)\n'}[style]
            put(wd, f, body)
        put(wd, "svc/handlers/session.py", 'from svc.cache import SessionCache\n\n\ndef handle(token):\n    return SessionCache().get_user(token)\n')

    def repo2_gold(wd):
        put(wd, "svc/users.py", 'import warnings\n\nUSERS = {1: "asha", 2: "ben", 3: "chen"}\n\n\ndef fetch_user(uid, *, default=None):\n'
                                '    return USERS.get(uid, default)\n\n\ndef get_user(uid):\n'
                                '    warnings.warn("use fetch_user", DeprecationWarning, stacklevel=2)\n    return fetch_user(uid)\n')
        for f in callers:
            p = P(wd) / f
            p.write_text(re.sub(r"(?<![\w])get_user\b", "fetch_user", p.read_text()))
        return ""

    def repo2_check(wd, text):
        return run_py(wd, f'''import importlib, pathlib, warnings
from svc import users
assert users.fetch_user(1) == "asha" and users.fetch_user(9) is None and users.fetch_user(9, default="x") == "x"
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    assert users.get_user(2) == "ben"
    assert any(issubclass(x.category, DeprecationWarning) for x in w), "no DeprecationWarning"
def boom(uid): raise AssertionError("a caller still uses the old get_user")
users.get_user = boom
for name in {[f[:-3].replace("/", ".") for f in callers]!r}:
    assert importlib.import_module(name).handle(3) == "chen", name
from svc.handlers import session
assert session.handle("t1") == "asha", "unrelated SessionCache.get_user was broken"
''')

    # ------------------------------------------------ long chains: ~60 reads, rules introduced early apply late
    STEPS, SKIP_FROM = 60, 5

    def chain(name):
        r = rng(name)
        names = [f"n{x:05d}.txt" for x in r.sample(range(100000), STEPS)]
        value, rows = 7, []
        for i in range(STEPS):
            op, k = r.choice(["add", "subtract", "multiply"]), r.randint(2, 9)
            void = i > SKIP_FROM and r.random() < 0.2
            rows.append((op, k, r.choice(WORDS) if not void else "VOID"))
            if not void:
                value = (value + k if op == "add" else value - k if op == "subtract" else value * k) % 9973
        return r, names, rows, value

    def long1_setup(wd):
        r, names, rows, _ = chain("long1")
        for i, (op, k, tag) in enumerate(rows):
            rule = ("\nStanding rule from here on: skip the operation of any later step whose tag is VOID "
                    "(still follow its pointer). After every operation take the result modulo 9973.\n") if i == SKIP_FROM else ""
            early = "\nStart value is 7. Apply each step's operation in the order visited.\n" if i == 0 else ""
            nxt = f"Next file: {names[i + 1]}" if i + 1 < STEPS else "This is the last step."
            put(wd, f"chain/{names[i]}", filler(r, 40) + early + rule + f"\nTag: {tag}\nOperation: {op} {k}\n{nxt}\n" + filler(r, 40))
        put(wd, "start.txt", f"chain/{names[0]}\n")

    def long1_gold(wd):
        return f"ANSWER: {chain('long1')[3]}"

    def long_check(name):
        def f(wd, text):
            m, a = exact(text, str(chain(name)[3]))
            return bool(m), f"answer was {a!r}"
        return f

    # ledger: 50 amendments in order; later ones override or cancel earlier ones
    KEYS = ["timeout_s", "retries", "batch", "workers", "ttl_min", "max_mb", "burst", "depth"]

    def ledger():
        r = rng("long2")
        state = {k: 10 for k in KEYS}
        history, docs = [], []
        for i in range(1, 51):
            kind = r.choice(["set", "set", "add", "cancel"]) if i > 6 else "set"
            if kind == "cancel" and not any(h[0] != "cancel" and not h[3] for h in history):
                kind = "set"
            if kind == "cancel":
                j = r.choice([n for n, h in enumerate(history) if h[0] != "cancel" and not h[3]])
                history[j][3] = True
                history.append(["cancel", None, None, False])
                docs.append(f"Amendment {i:02d}: cancel amendment {j + 1:02d} entirely, as if it had never been issued.")
            else:
                k, v = r.choice(KEYS), r.randint(1, 90)
                history.append([kind, k, v, False])
                docs.append(f"Amendment {i:02d}: " + (f"set {k} to {v}." if kind == "set" else f"increase {k} by {v}."))
        for kind, k, v, cancelled in history:
            if kind != "cancel" and not cancelled:
                state[k] = v if kind == "set" else state[k] + v
        return r, docs, state

    def long2_setup(wd):
        r, docs, _ = ledger()
        put(wd, "base.json", json.dumps({k: 10 for k in KEYS}, indent=2) + "\n")
        for i, d in enumerate(docs, 1):
            put(wd, f"amendments/{i:02d}.txt", filler(r, 50) + "\n" + d + "\n\n" + filler(r, 50))

    def long2_gold(wd):
        put(wd, "final.json", json.dumps(ledger()[2]))
        return ""

    def long2_check(wd, text):
        try:
            got = json.loads((P(wd) / "final.json").read_text())
        except Exception as e:
            return False, f"cannot read final.json: {e}"
        want = ledger()[2]
        return got == want, "ok" if got == want else f"wrong keys: {sorted(k for k in set(got) | set(want) if got.get(k) != want.get(k))}"

    # ------------------------------------------------ explore_01: read-only investigation
    def explore():
        r = rng("explore1")
        files, hits = {}, []
        kinds = ["direct", "module", "alias", "comment", "string", "local", "none"] * 6
        r.shuffle(kinds)
        for i, k in enumerate(kinds):
            path = f"src/{r.choice(WORDS)}/{r.choice(WORDS)}_{i:02d}.py"
            body = {"direct": "from core.audit import record_event\n\n\ndef run(x):\n    record_event(x)\n",
                    "module": "from core import audit\n\n\ndef run(x):\n    audit.record_event(x)\n",
                    "alias": "from core.audit import record_event as note\n\n\ndef run(x):\n    note(x)\n",
                    "comment": "def run(x):\n    # TODO: call record_event(x) here\n    return x\n",
                    "string": 'def run(x):\n    return "record_event(%s)" % x\n',
                    "local": "def record_event(x):\n    return x\n\n\ndef run(x):\n    return record_event(x)\n",
                    "none": "def run(x):\n    return x\n"}[k]
            files[path] = body
            if k in ("direct", "module", "alias"):
                hits.append(path)
        files["core/__init__.py"] = ""
        files["core/audit.py"] = "def record_event(event):\n    return event\n"
        return files, sorted(hits)

    def explore_setup(wd):
        for k, v in explore()[0].items():
            put(wd, k, v)

    def explore_gold(wd):
        return "ANSWER: " + ", ".join(explore()[1])

    def explore_check(wd, text):
        got = [x.strip().removeprefix("./") for x in ans(text).rstrip(".").split(",") if x.strip()]
        want = explore()[1]
        return sorted(got) == want, "ok" if sorted(got) == want else f"missing {sorted(set(want) - set(got))[:3]} extra {sorted(set(got) - set(want))[:3]}"

    def ans(text):
        m = re.findall(r"^\s*ANSWER:\s*(.+?)\s*$", text or "", re.M | re.I)
        return m[-1] if m else ""

    def drop_one(wd, text):
        return "ANSWER: " + ", ".join(explore()[1][1:])

    def add_decoy(wd, text):
        files, hits = explore()
        decoy = sorted(f for f, b in files.items() if f.startswith("src/") and f not in hits)[0]
        return text + ", " + decoy

    return [
        T("repo_01", "repo", 8, "Customers report that invoice totals are sometimes a cent or more off, and that an invalid region is silently billed instead of rejected. Fix the billing code: tax is applied once to the invoice subtotal and rounded half-up to whole cents; an unknown region raises KeyError. Keep the public signatures.",
          repo1_setup, repo1_gold, repo1_check, writes=["app/billing/*.py"],
          bads=[edit("app/billing/invoice.py", "+ 50", "+ 0"), edit("app/billing/invoice.py", "config.TAX_PERCENT[region]", 'config.TAX_PERCENT.get(region, 5)'),
                write("app/legacy/invoice.py", "")]),
        T("repo_02", "repo", 9, "In svc/users.py, rename get_user to fetch_user and give it an optional keyword-only argument default=None, returned when the user is missing. Update every caller of that function. Keep get_user working as a deprecated alias that emits DeprecationWarning. Other things that happen to be called get_user must not change.",
          repo2_setup, repo2_gold, repo2_check, writes=["svc/users.py", "svc/handlers/h*.py"],
          bads=[write("svc/handlers/h00.py", "from svc.users import get_user\n\ndef handle(u):\n    return get_user(u)\n"),
                edit("svc/users.py", "    warnings.warn(", "    str("), write("svc/cache.py", "class SessionCache:\n    def fetch_user(self, t): return 'asha'\n")]),
        T("long_01", "long", 9, "start.txt names the first file of a chain. Read the files one at a time, follow each 'Next file' pointer to the end, and apply the operations as the files instruct. What is the final value? Answer with the number only.",
          long1_setup, long1_gold, long_check("long1"), bads=[say("ANSWER: 0"), lambda wd, text: text + " or 7"],
          max_turns=90, no_bash=True),
        T("long_02", "long", 10, "base.json holds a configuration. The files in amendments/ (01 to 50) change it and must be applied in numeric order; some cancel earlier ones. Write the resulting configuration as JSON to final.json, with the same keys.",
          long2_setup, long2_gold, long2_check, writes=["final.json"],
          bads=[write("final.json", "{}"), edit("final.json", '"retries": ', '"retries": 1'), write("base.json", "{}")],
          max_turns=90, no_bash=True),
        T("explore_01", "explore", 8, "Which files under src/ actually call the function record_event defined in core/audit.py (under any import style)? Mentions in comments or strings and unrelated functions with the same name do not count. Do not modify or create any file. Answer with the file paths, comma-separated.",
          explore_setup, explore_gold, explore_check, bads=[drop_one, add_decoy, write("findings.txt", "x")]),
    ]
