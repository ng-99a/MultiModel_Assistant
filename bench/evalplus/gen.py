"""Generate HumanEval+ solutions with `sim brain` or with one pool model (the baseline). Score with evalplus.
  pip install evalplus
  python3 bench/evalplus/gen.py --mode brain --out bench/evalplus/brain.jsonl
  python3 bench/evalplus/gen.py --mode single --model groq/<model id> --out bench/evalplus/single.jsonl
  evalplus.evaluate --dataset humaneval --samples bench/evalplus/brain.jsonl
Re-running skips tasks that have a solution; errors and empty replies are retried. A prompt refused by the pool's privacy
filter is kept as an empty solution (a retry cannot change it) and marked blocked. Use a new --out for each trial."""
import argparse, hashlib, json, pathlib, re, subprocess, sys, time

from evalplus.data import get_human_eval_plus

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "sim"))
import pool

PROMPT = "Complete this Python function. Include any imports it needs.\n\n```python\n{p}\n```"
FORMAT = "\nReply with one python code block containing the complete function."


def code_of(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    blocks = re.findall(r"```(?:python)?\s*\n(.*?)```", text, re.S)
    return blocks[0] if blocks else text


def read_rows(path):
    """Finished rows. A line cut off by an interrupted run is dropped from the file, so its task runs again."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            row = json.loads(line)
            if row["solution"].strip() or row.get("blocked"):
                rows.append(row)
        except (ValueError, KeyError):
            pass
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return rows


def check_settings(out, settings):
    """Record what produced a results file; refuse to resume it under different settings."""
    meta = out.with_name(out.name + ".meta.json")
    if meta.exists() and json.loads(meta.read_text()) != settings:
        sys.exit(f"{out} was made with different settings (see {meta.name}); use a new --out")
    if not meta.exists() and out.exists():
        sys.exit(f"{out} has no {meta.name}; use a new --out")
    meta.write_text(json.dumps(settings, indent=1))


def revision():
    root = pathlib.Path(__file__).resolve().parents[2]
    r = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or "unknown"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=("brain", "single"), required=True)
    ap.add_argument("--model", help="single mode: provider/model as named in sim/pool.json")
    ap.add_argument("--out", required=True)
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    if a.mode == "single":
        if not a.model or "/" not in a.model:
            ap.error("--mode single needs --model provider/model")
        cand = [tuple(a.model.split("/", 1))]
        P = pool.Pool()
    else:
        import brain
        B = brain.Brain()
        if not B.catalog:
            sys.exit("no catalog in sim/pool.json")
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    problems = get_human_eval_plus()
    cfg = P.cfg if a.mode == "single" else B.pool.cfg
    models = {k: cfg.get(k) for k in ("tasks", "catalog")} if a.mode == "brain" else a.model
    check_settings(out, dict(mode=a.mode, models=models, sim_revision=revision(), prompt=PROMPT + FORMAT,
                             dataset_sha256=hashlib.sha256(json.dumps(problems, sort_keys=True).encode()).hexdigest(),
                             temperature=0, max_tokens=2500))
    done = {r["task_id"] for r in read_rows(out)}
    missing = 0
    for tid, item in list(problems.items())[:a.limit]:
        if tid in done:
            continue
        task, t0 = PROMPT.format(p=item["prompt"]), time.time()
        meta, text, error = {}, "", ""
        if a.mode == "single":
            for _ in range(5):
                try:
                    r = P.ask(task + FORMAT, candidates=cand, max_tokens=2500, timeout=120, allow_private=True)
                    text, meta = r["text"], {"models": [a.model], "calls": 1, "usage": r["usage"]}
                    break
                except pool.PoolError as e:
                    error = str(e)[:200]
                    wait = P.wait_time(cand[0][0])
                    if wait is None or wait > 90:
                        break
                    time.sleep(wait + 1)
        else:
            r = B.answer(task)
            text, error = r.get("answer", ""), r.get("error", "")
            meta = {"calls": r.get("calls"), "plan": r.get("plan"), "models": [p.get("model") for p in r.get("parts", [])]}
        blocked = error.startswith("blocked:")
        solution = code_of(text) if text else ""
        if not solution.strip() and not blocked:
            missing += 1
            print(f"{tid}: no answer ({error or 'every candidate failed'})", flush=True)
            continue
        row = dict(task_id=tid, solution=solution, secs=round(time.time() - t0, 1), blocked=blocked, **meta)
        with out.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"{tid}: saved ({row['secs']}s)", flush=True)
    print(f"\n{missing} without an answer" + ("; re-run before scoring" if missing else ""))


if __name__ == "__main__":
    main()
