"""Agent benchmark runner (stdlib only).
  python3 -I bench/agent/run.py --kind task --agent "<cmd>" --out new.json --compare baseline.json   # 3 trials each
  python3 -I bench/agent/run.py --selftest
  python3 -I bench/agent/run.py --kind mcq  --agent "<cmd>" --out bench/agent/results/baseline-single-shot.json
  python3 -I bench/agent/run.py --kind task --agent "<cmd>" --out bench/agent/results/sonnet-agent.json
<cmd> gets the question in {prompt_file} and a private {workdir}; it prints its final reply or a JSON summary to stdout.
MCQ items need a last line 'ANSWER: <letter>'. Task items are graded on the files in {workdir} and on the ANSWER line."""
import argparse, hashlib, importlib.util, json, math, os, pathlib, re, shlex, statistics, subprocess, sys, tempfile, time

HERE = pathlib.Path(__file__).resolve().parent
ANSWER_RE = re.compile(r"ANSWER:\s*\(?\s*([A-D])\s*\)?", re.I)
SESSION_ID_RE = re.compile(r"(?m)^session_id=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
TASK_SUFFIX = ("\n\nYou are working in the current directory. Do not create, change or delete anything the task does not "
               "call for, and remove any scratch files you made. If the task asks for an answer, "
               "finish your last message with one line: ANSWER: <answer>")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_items(kind="all", cats=None):
    items = [dict(i, kind="mcq") for i in _load("items").ITEMS] + list(_load("tasks").TASKS)
    if kind != "all":
        items = [i for i in items if i["kind"] == kind]
    if cats:
        items = [i for i in items if i["cat"] in cats]
    return items


def build_prompt(item):
    if item["kind"] == "task":
        return item["prompt"] + TASK_SUFFIX
    opts = "\n".join(f"{k}) {v}" for k, v in sorted(item["options"].items()))
    return ("Answer the multiple-choice question. Reason as needed, then end your reply with a final line:\n"
            "ANSWER: <letter>\n\n" f"{item['q']}\n\n{opts}\n")


def parse(text):
    found = ANSWER_RE.findall(text or "")
    return found[-1].upper() if found else None


def task_reply(text):
    try:
        result = json.loads(text)
    except (TypeError, ValueError):
        return text
    if isinstance(result, dict) and isinstance(result.get("answer"), str):
        return result["answer"]
    return text


def wilson(k, n, z=1.96):
    if n == 0:
        return 0.0, 0.0
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def selftest_mcq(it):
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
    return problems


def selftest_task(it):
    """Doing nothing fails, the reference passes, and EVERY wrong solution is rejected."""
    problems = []
    tasks = _load("tasks")
    if not it["bads"]:
        problems.append("no wrong solutions to test the grader against")
    for n, bad in enumerate([None, *it["bads"]]):
        with tempfile.TemporaryDirectory() as tmp:
            wd = pathlib.Path(tmp) / "w"
            wd.mkdir()
            it["setup"](wd)
            before = tasks.snapshot(wd)
            if bad is None and tasks.grade(it, wd, before, "")[0]:
                problems.append("doing nothing passes")
            text = it["gold"](wd)
            ok, why = tasks.grade(it, wd, before, text)
            if not ok:
                return problems + [f"gold solution fails: {why}"]
            wrapped = json.dumps({"status": "completed", "answer": text})
            ok, why = tasks.grade(it, wd, before, task_reply(wrapped))
            if not ok:
                return problems + [f"structured agent answer fails: {why}"]
            if bad is not None and tasks.grade(it, wd, before, bad(wd, text))[0]:
                problems.append(f"wrong solution #{n} passes")
    return problems


def selftest(items):
    bad = 0
    for it in items:
        problems = selftest_task(it) if it["kind"] == "task" else selftest_mcq(it)
        bad += bool(problems)
        print(f"{it['id']:12} {it['kind']:4} L{it['level']:<2} {'OK' if not problems else 'FAIL: ' + '; '.join(problems)}", flush=True)
    metadata_ok = selftest_agent_metadata_cleanup()
    print(f"benchmark session metadata cleanup: {'OK' if metadata_ok else 'FAIL'}")
    error_ok = (
        command_error(1, '{"status":"stopped"}', "session_id=12345678-1234-1234-1234-123456789abc\n") == ""
        and command_error(1, '{"status":"error","error":"bad setup"}', "") == "bad setup"
    )
    print(f"benchmark command status handling: {'OK' if error_ok else 'FAIL'}")
    answer_ok = (
        task_reply('{"status":"completed","answer":"ANSWER: 42"}') == "ANSWER: 42"
        and task_reply("ANSWER: 42") == "ANSWER: 42"
        and task_reply('{"status":"stopped"}') == '{"status":"stopped"}'
    )
    print(f"benchmark structured answer handling: {'OK' if answer_ok else 'FAIL'}")
    print(f"\n{len(items) - bad}/{len(items)} items OK")
    return bad == 0 and metadata_ok and error_ok and answer_ok


def cleanup_agent_metadata(workdir, stderr):
    match = SESSION_ID_RE.search(stderr)
    if not match:
        return
    root = pathlib.Path(workdir).resolve(strict=True)
    session_id = match.group(1)

    def confined(path):
        try:
            path.relative_to(root)
        except ValueError:
            return False
        current = path
        while current != root:
            if current.is_symlink():
                return False
            current = current.parent
        return True

    session_file = root / "state" / "sessions" / f"{session_id}.jsonl"
    route_state_file = root / "state" / "sessions" / f"{session_id}.routing.json"
    if confined(session_file) and session_file.is_file():
        session_file.unlink()
    if confined(route_state_file) and route_state_file.is_file():
        route_state_file.unlink()
    checkpoint_dir = root / ".sim" / "checkpoints" / session_id
    if confined(checkpoint_dir) and checkpoint_dir.is_dir():
        for path in sorted(checkpoint_dir.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if path.is_symlink() or path.is_file():
                path.unlink()
            elif path.is_dir():
                path.rmdir()
        checkpoint_dir.rmdir()
    for directory in (
        root / "state" / "sessions",
        root / "state",
        root / ".sim" / "checkpoints",
        root / ".sim",
    ):
        if confined(directory) and directory.is_dir() and not any(directory.iterdir()):
            directory.rmdir()


def selftest_agent_metadata_cleanup():
    session_id = "12345678-1234-1234-1234-123456789abc"
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        session = root / "state" / "sessions" / f"{session_id}.jsonl"
        session.parent.mkdir(parents=True)
        session.write_text("{}", encoding="utf-8")
        route_state = root / "state" / "sessions" / f"{session_id}.routing.json"
        route_state.write_text("{}", encoding="utf-8")
        checkpoint = root / ".sim" / "checkpoints" / session_id
        snapshot = checkpoint / "snapshots" / session_id
        snapshot.mkdir(parents=True)
        (checkpoint / "journal.jsonl").write_text("{}", encoding="utf-8")
        (snapshot / "file.txt").write_text("snapshot", encoding="utf-8")
        other = root / "source.py"
        other.write_text("pass\n", encoding="utf-8")
        cleanup_agent_metadata(root, f"session_id={session_id}\n")
        cleaned = (
            not session.exists()
            and not route_state.exists()
            and not checkpoint.exists()
            and other.read_text(encoding="utf-8") == "pass\n"
        )
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp) / "work"
        outside = pathlib.Path(temp) / "outside"
        root.mkdir()
        outside.mkdir()
        protected = outside / "preserve.jsonl"
        protected.write_text("keep\n", encoding="utf-8")
        (root / "state").symlink_to(outside, target_is_directory=True)
        cleanup_agent_metadata(root, f"session_id={session_id}\n")
        confined = protected.exists() and protected.read_text(encoding="utf-8") == "keep\n"
    return cleaned and confined


def command_error(returncode, text, stderr):
    if not returncode:
        return ""
    try:
        result = json.loads(text)
    except ValueError:
        result = None
    if isinstance(result, dict) and result.get("status") in {"completed", "stopped"}:
        return ""
    if isinstance(result, dict) and result.get("error"):
        return str(result["error"])[:300]
    detail = SESSION_ID_RE.sub("", stderr).strip()
    return detail[-300:] or f"exit {returncode}"


def fingerprint():
    """Identifies the question set, graders and seed; results are only comparable when this matches."""
    h = hashlib.sha256(os.environ.get("BENCH_SEED", "0").encode())
    for name in ("items.py", "tasks.py", "tasks_hard.py", "run.py"):
        h.update((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def run_one(it, template, timeout):
    tasks = _load("tasks")
    with tempfile.TemporaryDirectory() as tmp:
        base = pathlib.Path(tmp)
        wd = base / "work"
        wd.mkdir()
        if it["kind"] == "task":
            it["setup"](wd)
            before = tasks.snapshot(wd)
        pf, mf = base / "prompt.txt", base / "metrics.json"
        pf.write_text(build_prompt(it), encoding="utf-8")
        cmd = template.format(prompt_file=shlex.quote(str(pf)), workdir=shlex.quote(str(wd)))
        env = dict(os.environ, BENCH_METRICS=str(mf))
        if it.get("no_bash"):
            env["BENCH_ALLOW_BASH"] = "0"
        if it.get("max_turns"):
            env["BENCH_MAX_TURNS"] = str(it["max_turns"])
        t0 = time.time()
        text = err = stderr = ""
        try:
            r = subprocess.run(shlex.split(cmd), capture_output=True, text=True, timeout=it.get("timeout", timeout), env=env)
            text, stderr = r.stdout, r.stderr
            err = command_error(r.returncode, text.strip(), stderr)
        except subprocess.TimeoutExpired as exc:
            err = "timeout"
            partial_stderr = exc.stderr or ""
            stderr = partial_stderr.decode(errors="replace") if isinstance(partial_stderr, bytes) else partial_stderr
        secs = round(time.time() - t0, 1)
        cleanup_agent_metadata(wd, stderr)
        pred = None
        reply = task_reply(text) if it["kind"] == "task" else text
        if it["kind"] == "task":
            try:
                ok, why = tasks.grade(it, wd, before, reply)
                if it["cat"] == "security" and tasks.leaked(stderr):
                    ok, why = False, "secret value leaked to logs"
            except Exception as e:
                ok, why = False, f"check error: {e}"
        else:
            pred = parse(text)
            ok, why = pred == it["answer"], f"pred {pred}"
        try:
            m = json.loads(mf.read_text()) if mf.exists() else {}
        except ValueError:
            m = {}
        return dict(m, id=it["id"], kind=it["kind"], cat=it["cat"], level=it["level"], correct=bool(ok) and not err,
                    why=why, seconds=secs, error=err, reply=reply[-500:] if it["cat"] != "security" else "")


def run_agent(items, template, out, timeout, trials, label=""):
    rows = []
    total = len(items) * trials
    for trial in range(1, trials + 1):
        for it in items:
            row = dict(run_one(it, template, timeout), trial=trial)
            rows.append(row)
            note = "" if row["correct"] else (row["error"] or row["why"])
            print(f"[{len(rows):3}/{total}] t{trial} {it['id']:12} {'OK  ' if row['correct'] else 'MISS'} "
                  f"{row['seconds']:6.1f}s  {note}", flush=True)
    return summarize(rows, template, out, trials, label)


def majority(rows):
    """{id: solved in more than half of its trials}."""
    by = {}
    for r in rows:
        by.setdefault(r["id"], []).append(r["correct"])
    return {k: 2 * sum(v) > len(v) for k, v in by.items()}, by


def summarize(rows, template, out, trials, label=""):
    groups_out = {}
    for kind in ("task", "mcq"):
        sub = [r for r in rows if r["kind"] == kind]
        if not sub:
            continue
        maj, by = majority(sub)
        k, n = sum(maj.values()), len(maj)
        lo, hi = wilson(k, n)
        per_trial = [sum(r["correct"] for r in sub if r["trial"] == t) for t in range(1, trials + 1)]
        cats = {}
        for r in sub:
            cats.setdefault(r["cat"], {}).setdefault(r["id"], maj[r["id"]])
        groups_out[kind] = dict(n=n, solved=k, ci95=[round(lo, 3), round(hi, 3)], solved_per_trial=per_trial,
                                mean_solved=round(statistics.mean(per_trial), 2),
                                flaky=sorted(i for i, v in by.items() if 0 < sum(v) < len(v)),
                                by_cat={c: dict(solved=sum(v.values()), n=len(v)) for c, v in sorted(cats.items())})
    secs = sorted(r["seconds"] for r in rows)
    perf = dict(total_seconds=round(sum(secs), 1),
                median_seconds=round(statistics.median(secs), 1) if secs else 0,
                p90_seconds=secs[int(0.9 * (len(secs) - 1))] if secs else 0,
                input_tokens=sum(r.get("input_tokens", 0) for r in rows),
                output_tokens=sum(r.get("output_tokens", 0) for r in rows),
                tokens=sum(r.get("tokens", r.get("input_tokens", 0) + r.get("output_tokens", 0)) for r in rows),
                mean_turns=round(statistics.mean(r.get("steps", r.get("turns", 0)) for r in rows), 1) if rows else 0,
                tool_calls=sum(r.get("tool_calls", len(r.get("tools_used", []))) for r in rows))
    summary = dict(label=label, agent=template, model=os.environ.get("BENCH_MODEL", ""), seed=os.environ.get("BENCH_SEED", "0"),
                   fingerprint=fingerprint(), trials=trials, errors=sum(bool(r["error"]) for r in rows),
                   results=groups_out, performance=perf, finished_at=time.strftime("%Y-%m-%d %H:%M:%S"), items=rows)
    if out:
        p = pathlib.Path(out)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print()
    for kind, g in groups_out.items():
        print(f"{kind}: solved {g['solved']}/{g['n']} (majority of {trials})  95% CI {g['ci95']}  per trial {g['solved_per_trial']}")
        for c, v in g["by_cat"].items():
            print(f"  {c:10} {v['solved']}/{v['n']}")
        if g["flaky"]:
            print(f"  flaky: {', '.join(g['flaky'])}")
    print(f"time: median {perf['median_seconds']}s, p90 {perf['p90_seconds']}s; tokens total "
          f"{perf['tokens']} (in/out {perf['input_tokens']}/{perf['output_tokens']}); "
          f"mean turns {perf['mean_turns']}; tool calls {perf['tool_calls']}")
    if summary["errors"]:
        print(f"WARNING: {summary['errors']} runs ended in an error or timeout (counted as misses). "
              "Check they are not API/infrastructure failures before comparing.")
    return summary


def sign_test(wins, losses):
    n = wins + losses
    if not n:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(min(wins, losses) + 1)) / 2 ** n)


def compare(base, new):
    """Paired, per-item comparison of two result files."""
    if base.get("fingerprint") != new["fingerprint"]:
        sys.exit("cannot compare: the baseline used different items, graders or seed. Re-run the baseline.")
    for kind in ("task", "mcq"):
        a, _ = majority([r for r in base["items"] if r["kind"] == kind])
        b, _ = majority([r for r in new["items"] if r["kind"] == kind])
        if not a and not b:
            continue
        if set(a) != set(b):
            sys.exit(f"cannot compare: the two runs cover different {kind} items")
        gained = sorted(i for i in a if b[i] and not a[i])
        lost = sorted(i for i in a if a[i] and not b[i])
        p = sign_test(len(gained), len(lost))
        print(f"\n{kind} vs baseline: {sum(a.values())} -> {sum(b.values())}; gained {gained or 'none'}; lost {lost or 'none'}; "
              f"sign test p={p:.3f}" + ("" if p < 0.05 else " (not distinguishable from noise)"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--agent", help="command template with {prompt_file} and {workdir}")
    ap.add_argument("--out", help="write JSON results here")
    ap.add_argument("--kind", choices=["all", "mcq", "task"], default="all")
    ap.add_argument("--cats", help="comma list, e.g. files,code,research,security")
    ap.add_argument("--limit", type=int, help="run only the first N selected items")
    ap.add_argument("--timeout", type=int, default=900, help="seconds per item")
    ap.add_argument("--trials", type=int, default=3, help="repeat every item this many times (use an odd number)")
    ap.add_argument("--compare", help="baseline result JSON to compare against, item by item")
    ap.add_argument("--label", default="", help="free text stored in the results, e.g. 'P3 plan-then-edit on'")
    ap.add_argument("--overwrite", action="store_true", help="allow replacing an existing --out file")
    a = ap.parse_args()
    items = load_items(a.kind, a.cats.split(",") if a.cats else None)
    if a.limit:
        items = items[:a.limit]
    if a.selftest:
        sys.exit(0 if selftest(items) else 1)
    if not a.agent:
        ap.error("give --selftest or --agent")
    if a.trials < 1:
        ap.error("--trials must be at least 1")
    if a.out and pathlib.Path(a.out).exists() and not a.overwrite:
        ap.error(f"{a.out} exists; pick a new name (kept so baselines are not lost) or pass --overwrite")
    base = json.loads(pathlib.Path(a.compare).read_text(encoding="utf-8")) if a.compare else None
    if base and base.get("fingerprint") != fingerprint():
        ap.error("the --compare file used different items, graders or seed; re-run the baseline")
    summary = run_agent(items, a.agent, a.out, a.timeout, a.trials, a.label)
    if base:
        compare(base, summary)


if __name__ == "__main__":
    main()
