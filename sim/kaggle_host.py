"""Launch a model host on a Kaggle GPU notebook and connect it to the pool.
  python3 sim pool kaggle launch NAME [--model gpt-oss:20b] [--hours 3]   push the script (private kernel, T4 GPU, Internet)
  python3 sim pool kaggle connect NAME                                     read the URL the host announced, register it in the pool
  python3 sim pool kaggle status NAME | stop NAME
The Kaggle token is read from state/kaggle_api_N (never printed). The host token and an unguessable announce topic are generated per launch and kept in state/khost_NAME/."""
import datetime, fcntl, json, math, os, pathlib, re, secrets, stat, subprocess, sys, tempfile, time, urllib.request
R = pathlib.Path(__file__).resolve().parent.parent
ST = R / "state"
KG = str(ST / "venv_kaggle" / "bin" / "kaggle")
USAGE = ST / "kaggle-host-usage.jsonl"

def _env():
    return {**os.environ, "KAGGLE_API_TOKEN": (ST / "kaggle_api_1").read_text().strip()}

def _kg(*a):
    p = subprocess.run([KG, *a], capture_output=True, text=True, env=_env())
    return (p.stdout + p.stderr).strip(), p.returncode

def _append_usage(event):
    USAGE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(USAGE, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SystemExit("Kaggle usage log must be a single-link regular file")
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        with os.fdopen(fd, "a", encoding="utf-8") as output:
            output.write(json.dumps(event, separators=(",", ":")) + "\n")
            output.flush()
            os.fsync(output.fileno())
    except OSError as exc:
        raise SystemExit(f"could not write Kaggle usage log ({type(exc).__name__})")

def _usage_events():
    if USAGE.is_symlink():
        raise SystemExit("Kaggle usage log must not be a symlink")
    if not USAGE.exists():
        return []
    info = USAGE.stat(follow_symlinks=False)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 10_000_000:
        raise SystemExit("Kaggle usage log must be a regular file under 10 MB")
    events = []
    for line in USAGE.read_text(encoding="utf-8").splitlines():
        item = json.loads(line)
        if not isinstance(item, dict):
            raise SystemExit("Kaggle usage log has an invalid record")
        events.append(item)
    return events

def _host_dir(name):
    if not re.fullmatch(r"[a-z0-9-]+", name):
        raise SystemExit("name: lowercase letters, digits, dashes")
    directory = ST / f"khost_{name}"
    if directory.is_symlink():
        raise SystemExit("host state directory must not be a symlink")
    return directory

def _sync_usage(name, info):
    try:
        raw = urllib.request.urlopen(
            f"https://ntfy.sh/{info['topic']}/json?poll=1&since=all",
            timeout=30,
        ).read().decode()
    except (OSError, urllib.error.URLError) as exc:
        raise SystemExit(f"could not reach the host lifecycle channel ({type(exc).__name__})")
    messages = [
        json.loads(line).get("message", "")
        for line in raw.splitlines()
        if line.strip()
    ]
    started = next((message.partition(":")[2] for message in messages if message.startswith("SIM_HOST_STARTED:")), None)
    stopped = next((message.partition(":")[2] for message in reversed(messages) if message.startswith("SIM_HOST_STOPPED:")), None)
    if started is None:
        raise SystemExit("host has not published its start time yet")
    try:
        started_at = float(started)
        stopped_at = float(stopped) if stopped is not None else None
    except ValueError as exc:
        raise SystemExit("host published an invalid lifecycle timestamp") from exc
    prior = _usage_events()
    known = {(entry.get("run_id"), entry.get("event")) for entry in prior}
    for event_name, timestamp in (("started", started_at), ("stopped", stopped_at)):
        if timestamp is not None and (info["run_id"], event_name) not in known:
            _append_usage({
                "run_id": info["run_id"],
                "host": name,
                "event": event_name,
                "at": timestamp,
            })
    info["started_at"] = started_at
    info["expires_at"] = started_at + info["hours"] * 3600
    info["stopped_at"] = stopped_at
    temp = None
    try:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ST / f"khost_{name}", delete=False) as output:
            temp = pathlib.Path(output.name)
            os.chmod(temp, 0o600)
            json.dump(info, output)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temp, ST / f"khost_{name}" / "info.json")
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return messages

def _weekly_usage(now=None):
    now = time.time() if now is None else now
    lower_bound = now - 7 * 24 * 3600
    events = _usage_events()
    planned_hours = {}
    starts = {}
    stops = {}
    seconds = 0.0
    for event in events:
        run_id = event.get("run_id")
        if event.get("event") == "submitted":
            planned_hours[run_id] = event.get("planned_hours")
        elif event.get("event") == "started":
            starts[run_id] = event.get("at")
        elif event.get("event") == "stopped":
            stops[run_id] = event.get("at")
    for run_id, start in starts.items():
        planned = planned_hours.get(run_id)
        if (
            not isinstance(start, (int, float))
            or type(planned) not in (int, float)
            or planned <= 0
        ):
            continue
        end = stops.get(run_id, now)
        if not isinstance(end, (int, float)):
            continue
        end = min(end, start + planned * 3600)
        if end > start:
            seconds += max(0.0, end - max(start, lower_bound))
    return seconds / 3600

def user():
    f = ST / "kaggle_user"
    if not f.exists():
        out, _ = _kg("kernels", "list", "--mine", "--page-size", "1")
        m = re.search(r"^([\w-]+)/", out.split("\n", 2)[-1], re.M)
        if not m: raise SystemExit("could not read the Kaggle user name")
        f.write_text(m.group(1))
    return f.read_text().strip()

def launch(name, model="gpt-oss:20b", hours=3):
    if not re.fullmatch(r"[a-z0-9-]+", name): raise SystemExit("name: lowercase letters, digits, dashes")
    if not isinstance(hours, (int, float)) or not math.isfinite(hours) or hours <= 0:
        raise SystemExit("--hours must be a finite positive number")
    d = _host_dir(name); d.mkdir(exist_ok=True, mode=0o700)
    if not d.resolve().is_relative_to(ST.resolve()):
        raise SystemExit("host state directory must stay inside state")
    tok, topic = secrets.token_urlsafe(24), "sim-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y")
    run_id = secrets.token_hex(12)
    head = f"import os, sys\nos.environ['HOST_TOKEN'] = {tok!r}\nsys.argv = ['start_host.py', '--model', {model!r}, '--hours', {str(hours)!r}, '--notify', {topic!r}]\n"
    (d / "host.py").write_text(head + (R / "hosts" / "start_host.py").read_text())
    (d / "kernel-metadata.json").write_text(json.dumps({"id": f"{user()}/sim-host-{name}", "title": f"sim-host-{name}", "code_file": "host.py", "language": "python", "kernel_type": "script",
                                                      "is_private": True, "enable_gpu": True, "enable_internet": True, "dataset_sources": [], "competition_sources": [], "kernel_sources": []}))
    info_path = d / "info.json"
    temp = None
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=d, prefix=".info-", delete=False) as output:
        temp = pathlib.Path(output.name)
        os.chmod(temp, 0o600)
        json.dump({
        "token": tok,
        "topic": topic,
        "model": model,
        "hours": hours,
        "run_id": run_id,
        "started_at": None,
        "expires_at": None,
        "stopped_at": None,
        }, output)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temp, info_path)
    if temp is not None:
        temp.unlink(missing_ok=True)
    os.chmod(d / "info.json", 0o600); os.chmod(d / "host.py", 0o600)
    out, rc = _kg("kernels", "push", "-p", str(d))
    print(out.replace(tok, "<hidden>"))
    if rc == 0:
        _append_usage({
            "run_id": run_id,
            "host": name,
            "event": "submitted",
            "at": time.time(),
            "planned_hours": hours,
        })
    return rc

def connect(name):
    d = _host_dir(name); info_path = d / "info.json"
    if info_path.is_symlink():
        raise SystemExit("host info file must not be a symlink")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    messages = _sync_usage(name, info)
    urls = [message for message in messages if isinstance(message, str)]
    urls = [u for u in urls if re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com/v1", u)]
    if not urls: raise SystemExit("host has not announced a URL yet (still queued or starting); try again in a minute")
    if info["stopped_at"] is not None or time.time() >= info["expires_at"]:
        raise SystemExit("host lifetime expired; refusing to register or use its endpoint")
    r = subprocess.run([
        sys.executable, str(R / "sim" / "__main__.py"), "pool", "host", "add",
        name, urls[-1], info["token"], "--model", info["model"],
        "--expires-at", str(info["expires_at"]),
    ], capture_output=True, text=True, cwd=R / "sim")
    print((r.stdout + r.stderr).strip().replace(info["token"], "<hidden>"))
    return r.returncode

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "launch":
        sys.exit(launch(a[1], a[a.index("--model") + 1] if "--model" in a else "gpt-oss:20b", float(a[a.index("--hours") + 1]) if "--hours" in a else 3))
    elif a[0] == "connect": sys.exit(connect(a[1]))
    elif a[0] == "status":
        name = a[1]
        print(_kg("kernels", "status", f"{user()}/sim-host-{name}")[0].split("has ")[-1])
        host_dir = _host_dir(name)
        info_path = host_dir / "info.json"
        if info_path.is_symlink():
            raise SystemExit("host info file must not be a symlink")
        info = json.loads(info_path.read_text(encoding="utf-8"))
        _sync_usage(name, info)
        print(f"observed Kaggle host runtime in the last 7 days: {_weekly_usage():.3f} hours (local lifecycle log; not Kaggle's quota meter)")
    elif a[0] == "usage":
        print(f"observed Kaggle host runtime in the last 7 days: {_weekly_usage():.3f} hours (local lifecycle log; not Kaggle's quota meter)")
    elif a[0] == "stop": print("Kaggle has no stop command in the CLI; stop it from the notebook page: https://www.kaggle.com/code/" + user() + "/sim-host-" + a[1])
