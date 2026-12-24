"""Aider-polyglot Python exercises run through `sim agent`. One attempt per exercise, tests hidden from the agent.
  git clone --depth 1 https://github.com/Aider-AI/polyglot-benchmark ~/polyglot-benchmark
  python3 -I bench/polyglot/run.py --data ~/polyglot-benchmark --model qwen3:8b --out bench/polyglot/qwen3.jsonl
Re-running with the same --out skips finished (exercise, trial) pairs; --trials N repeats each exercise. Not comparable with Aider's leaderboard (it allows two attempts)."""
import argparse, json, pathlib, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]


def safe_path(base, name):
    """base/name, only if name is a plain relative path and no part of it is a symlink."""
    rel = pathlib.PurePosixPath(name)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise ValueError(f"unsafe path: {name!r}")
    path = pathlib.Path(base)
    for part in rel.parts:
        path = path / part
        if path.is_symlink():
            raise ValueError(f"symlink not allowed: {name!r}")
    return path


def stage(src, dst, name):
    source, target = safe_path(src, name), safe_path(dst, name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)


def check_exercise(ex):
    """Validate one exercise before anything is copied or run; return its file lists."""
    linked = [p for p in ex.rglob("*") if p.is_symlink()]
    if ex.is_symlink() or linked:
        raise ValueError(f"symlink in dataset: {linked[0] if linked else ex}")
    files = json.loads((ex / ".meta/config.json").read_text())["files"]
    for name in files["solution"] + files["test"]:
        if not safe_path(ex, name).is_file():
            raise ValueError(f"missing file: {name!r}")
    return files


def grade(exercise, work, files, tmp):
    """Run the hidden tests on the agent's solution inside bubblewrap (no network, throwaway folder)."""
    box = tmp / "grade"
    shutil.copytree(exercise, box, symlinks=True, ignore=shutil.ignore_patterns(".meta", ".docs"))
    for name in files["solution"]:
        try:
            if safe_path(work, name).is_file():
                stage(work, box, name)
        except ValueError as exc:
            return False, str(exc)
    cmd = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv"]
    for path in ("/usr", "/bin", "/lib", "/lib64", sys.base_prefix):
        cmd += ["--ro-bind-try", path, path]
    cmd += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--bind", str(box), "/box", "--chdir", "/box",
            str(pathlib.Path(sys.executable).resolve()), "-m", "unittest", *files["test"]]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return False, "test timeout"
    return r.returncode == 0, r.stderr[-400:]


def revision(path):
    r = subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True)
    return r.stdout.strip() or "unknown"


def read_rows(path):
    """Finished rows. A line cut off by an interrupted run is dropped from the file, so it runs again."""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--model", default="qwen3:8b")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-tokens", type=int, default=100000, help="sim's total budget per task (its default is 12000)")
    ap.add_argument("--max-steps", type=int, default=30)
    ap.add_argument("--limit", type=int)
    ap.add_argument("--trials", type=int, default=1, help="runs per exercise")
    a = ap.parse_args()
    if not shutil.which("bwrap"):
        sys.exit("install bubblewrap first: sudo apt install bubblewrap")
    exercises = sorted(p for p in (pathlib.Path(a.data).expanduser() / "python/exercises/practice").glob("*") if p.is_dir())[:a.limit]
    if not exercises:
        sys.exit("no exercises found; check --data")
    out = pathlib.Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    registry = json.loads((ROOT / "sim/models.json").read_text())
    check_settings(out, dict(model=a.model, model_config=registry.get(a.model), max_tokens=a.max_tokens,
                             max_steps=a.max_steps, sim_revision=revision(ROOT),
                             dataset_revision=revision(pathlib.Path(a.data).expanduser())))
    rows = read_rows(out)
    done = {(r["id"], r["trial"]) for r in rows}
    for trial, ex in ((n, e) for n in range(1, a.trials + 1) for e in exercises):
        if (ex.name, trial) in done:
            continue
        files = check_exercise(ex)
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            work = tmp / "work"
            work.mkdir()
            for name in files["solution"]:
                stage(ex, work, name)
            docs = "\n\n".join(p.read_text() for p in sorted((ex / ".docs").glob("*.md")))
            task = tmp / "task.md"
            task.write_text(f"Implement the exercise by editing {', '.join(files['solution'])}. Keep the existing names and signatures.\n\n{docs}")
            r = subprocess.run([sys.executable, "-I", str(ROOT / "sim"), "agent", "--headless", "--yes", "--task", str(task),
                                "--repo", str(work), "--model", a.model, "--max-tokens", str(a.max_tokens),
                                "--max-steps", str(a.max_steps)], capture_output=True, text=True, timeout=1200)
            try:
                info = json.loads(r.stdout.strip().splitlines()[-1])
            except (IndexError, ValueError):
                info = {"stop_reason": "crash", "error": r.stderr[-400:]}
            if info.get("stop_reason") in ("setup_error", "crash", "model_error"):
                print(f"STOP on {ex.name}: {info.get('error') or info.get('answer')}\nFix this and re-run; it is not counted as a failure.")
                sys.exit(1)
            passed, log = grade(ex, work, files, tmp)
        row = dict(id=ex.name, trial=trial, passed=passed, stop_reason=info.get("stop_reason"), steps=info.get("steps"),
                   tokens=info.get("tokens"), errors=info.get("errors"), test_log="" if passed else log)
        rows.append(row)
        with out.open("a") as f:
            f.write(json.dumps(row) + "\n")
        print(f"{'PASS' if passed else 'fail'} {ex.name:28} stop={row['stop_reason']} steps={row['steps']} tokens={row['tokens']}", flush=True)
    for n in sorted({r["trial"] for r in rows}):
        part = [r for r in rows if r["trial"] == n]
        print(f"\ntrial {n}: passed {sum(r['passed'] for r in part)}/{len(part)}")


if __name__ == "__main__":
    main()
