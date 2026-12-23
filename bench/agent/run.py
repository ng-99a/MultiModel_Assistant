"""Agent benchmark runner (stdlib only).
  python3 -I bench/agent/run.py --selftest
  python3 -I bench/agent/run.py --agent "python3 bench/agent/adapters/single_shot.py --prompt-file {prompt_file} --workdir {workdir}" --out bench/agent/results/baseline-single-shot.json
The agent command gets the question in {prompt_file} and a private {workdir}; it must print a final line 'ANSWER: <letter>'."""
import argparse, importlib.util, json, math, pathlib, re, shlex, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
ANSWER_RE = re.compile(r"ANSWER:\s*\(?\s*([A-D])\s*\)?", re.I)
LEVELS_RE = re.compile(r"^(\d+)-(\d+)$")


def load_items():
    spec = importlib.util.spec_from_file_location("items", HERE / "items.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.ITEMS


def build_prompt(item):
    opts = "\n".join(f"{k}) {v}" for k, v in sorted(item["options"].items()))
    return ("Answer the multiple-choice question. Reason as needed, then end your reply with a final line:\n"
            "ANSWER: <letter>\n\n" f"{item['q']}\n\n{opts}\n")


def parse(text):
    if not text:
        return None
    found = ANSWER_RE.findall(text)
    return found[-1].upper() if found else None


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def selftest(items):
    bad = 0
    ids = [i["id"] for i in items]
    if len(set(ids)) != len(ids):
        print("FAIL duplicate ids")
        bad += 1
    for it in items:
        problems = []
        if sorted(it["options"]) != ["A", "B", "C", "D"]:
            problems.append("needs options A-D")
        if it["answer"] not in it["options"]:
            problems.append("gold letter missing")
        try:
            r = subprocess.run([sys.executable, "-I", "-c", it["verify"]], capture_output=True, text=True, timeout=30)
            out = r.stdout.strip() if r.returncode == 0 else f"<exit {r.returncode}: {r.stderr.strip()[-120:]}>"
        except subprocess.TimeoutExpired:
            out = "<timeout>"
        if out != it["options"].get(it["answer"], "").strip():
            problems.append(f"verify printed {out!r}")
        if parse("") is not None or parse("I do not know.") is not None:
            problems.append("junk parses as an answer")
        wrong = "B" if it["answer"] != "B" else "A"
        if parse(f"ANSWER: {wrong}") == it["answer"]:
            problems.append("wrong letter graded as correct")
        ok = not problems
        bad += not ok
        status = "OK" if ok else "FAIL: " + "; ".join(problems)
        print(f"{it['id']:9} L{it['level']:<2} {status}")
    print(f"\n{len(items) - bad}/{len(items)} items OK")
    return bad == 0


def run_agent(items, template, out, timeout):
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for n, it in enumerate(items, 1):
            wd = pathlib.Path(tmp) / it["id"]
            wd.mkdir()
            pf = wd / "prompt.txt"
            pf.write_text(build_prompt(it), encoding="utf-8")
            cmd = template.format(prompt_file=shlex.quote(str(pf)), workdir=shlex.quote(str(wd)))
            t0 = time.time()
            err = ""
            try:
                r = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=timeout)
                text = r.stdout
                if r.returncode:
                    err = r.stderr.strip()[-300:]
            except subprocess.TimeoutExpired:
                text, err = "", "timeout"
            pred = parse(text)
            ok = pred == it["answer"]
            rows.append(dict(id=it["id"], level=it["level"], cat=it["cat"], gold=it["answer"], pred=pred,
                             correct=ok, seconds=round(time.time() - t0, 1), error=err))
            print(f"[{n:2}/{len(items)}] {it['id']:9} gold={it['answer']} pred={pred} {'OK' if ok else 'MISS'}")
    solved = sum(r["correct"] for r in rows)
    lo, hi = wilson(solved, len(rows))
    summary = dict(agent=template, n=len(rows), solved=solved,
                   accuracy=round(solved / len(rows), 3) if rows else 0.0,
                   ci95=[round(lo, 3), round(hi, 3)], finished_at=time.strftime("%Y-%m-%d %H:%M:%S"), items=rows)
    if out:
        p = pathlib.Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nsolved {solved}/{len(rows)}  accuracy {summary['accuracy']}  95% CI [{lo:.3f}, {hi:.3f}]")
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--agent", help="command template with {prompt_file} and {workdir}")
    ap.add_argument("--out", help="write JSON results here")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per item")
    ap.add_argument("--levels", help="inclusive level range, e.g. 2-5")
    a = ap.parse_args()
    items = load_items()
    if a.selftest:
        sys.exit(0 if selftest(items) else 1)
    if not a.agent:
        ap.error("give --selftest or --agent")
    if a.levels:
        match = LEVELS_RE.fullmatch(a.levels)
        if not match or int(match[1]) < 1 or int(match[2]) < int(match[1]):
            ap.error("--levels must be an inclusive range such as 2-5")
        low, high = map(int, match.groups())
        items = [item for item in items if low <= item["level"] <= high]
        if not items:
            ap.error("--levels selected no benchmark items")
    run_agent(items, a.agent, a.out, a.timeout)


if __name__ == "__main__":
    main()
