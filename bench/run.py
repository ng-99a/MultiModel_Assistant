"""SIM bench. python3 -I bench/run.py --selftest
   python3 -I bench/run.py --role router --model qwen3:8b [--base http://localhost:11434/v1] [--levels 1-10] [--limit N] [--out file.json]"""
import argparse, importlib, json, pathlib, sys, time, urllib.request
sys.path.insert(0, str(pathlib.Path(__file__).parent))
from common import extract

ROLES = ["router", "toolcall", "files", "code", "judge"]

def ask(base, model, prompt, nothink=False, effort=None):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}], "temperature": 0, "max_tokens": 4000,
                       **({"reasoning_effort": effort or "none"} if (nothink or effort) else {})}).encode()
    req = urllib.request.Request(base + "/chat/completions", body, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["choices"][0]["message"]["content"]

def load(role):
    return importlib.import_module(role).items()

def selftest():
    bad = 0
    for role in ROLES:
        its = load(role)
        per = {lv: sum(i["level"] == lv for i in its) for lv in range(1, 11)}
        ids = [i["id"] for i in its]
        gold = sum(bool(i["check"](i["gold"])) for i in its)
        empty = sum(bool(i["check"]("")) for i in its)
        junk = sum(bool(i["check"]("I do not know.")) for i in its)
        ok = all(n >= 3 for n in per.values()) and len(set(ids)) == len(ids) and gold == len(its) and empty == 0 and junk == 0
        bad += not ok
        print(f"{role:9} items={len(its)} min/level={min(per.values())} gold={gold}/{len(its)} empty-pass={empty} junk-pass={junk} {'OK' if ok else 'FAIL'}")
        for i in its:
            if not i["check"](i["gold"]):
                print("   gold fails:", i["id"])
    sys.exit(1 if bad else 0)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--role", choices=ROLES)
    ap.add_argument("--model")
    ap.add_argument("--base", default="http://localhost:11434/v1")
    ap.add_argument("--levels", default="1-10")
    ap.add_argument("--limit", type=int)
    ap.add_argument("--out")
    ap.add_argument("--effort", default=None)
    ap.add_argument("--nothink", action="store_true", help="append /no_think (Qwen3)")
    a = ap.parse_args()
    if a.selftest:
        selftest()
    lo, hi = map(int, a.levels.split("-"))
    its = [i for i in load(a.role) if lo <= i["level"] <= hi][: a.limit]
    rows = []
    for i in its:
        t = time.time()
        try:
            resp = ask(a.base, a.model, i["prompt"] + (" /no_think" if a.nothink else ""), a.nothink, a.effort)
        except Exception as e:
            resp = f"ERROR {e}"
        ok = bool(i["check"](resp))
        rows.append(dict(id=i["id"], level=i["level"], ok=ok, secs=round(time.time() - t, 1), resp=resp[:3000]))
        print(f'{i["id"]:18} {"PASS" if ok else "fail"} {rows[-1]["secs"]}s', flush=True)
    for lv in range(lo, hi + 1):
        r = [x for x in rows if x["level"] == lv]
        if r:
            print(f"L{lv}: {sum(x['ok'] for x in r)}/{len(r)}")
    print(f"TOTAL {sum(x['ok'] for x in rows)}/{len(rows)}")
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))

main()
