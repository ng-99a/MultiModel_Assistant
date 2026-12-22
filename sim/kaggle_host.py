"""Launch a model host on a Kaggle GPU notebook and connect it to the pool.
  python3 sim pool kaggle launch NAME [--model gpt-oss:20b] [--hours 3]   push the script (private kernel, T4 GPU, Internet)
  python3 sim pool kaggle connect NAME                                     read the URL the host announced, register it in the pool
  python3 sim pool kaggle status NAME | stop NAME
The Kaggle token is read from state/kaggle_api_N (never printed). The host token and an unguessable announce topic are generated per launch and kept in state/khost_NAME/."""
import json, os, pathlib, re, secrets, subprocess, sys, urllib.request
R = pathlib.Path(__file__).resolve().parent.parent
ST = R / "state"
KG = str(ST / "venv_kaggle" / "bin" / "kaggle")

def _env():
    return {**os.environ, "KAGGLE_API_TOKEN": (ST / "kaggle_api_1").read_text().strip()}

def _kg(*a):
    p = subprocess.run([KG, *a], capture_output=True, text=True, env=_env())
    return (p.stdout + p.stderr).strip(), p.returncode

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
    d = ST / f"khost_{name}"; d.mkdir(exist_ok=True, mode=0o700)
    tok, topic = secrets.token_urlsafe(24), "sim-" + secrets.token_urlsafe(12).replace("_", "x").replace("-", "y")
    head = f"import os, sys\nos.environ['HOST_TOKEN'] = {tok!r}\nsys.argv = ['start_host.py', '--model', {model!r}, '--hours', {str(hours)!r}, '--notify', {topic!r}]\n"
    (d / "host.py").write_text(head + (R / "hosts" / "start_host.py").read_text())
    (d / "kernel-metadata.json").write_text(json.dumps({"id": f"{user()}/sim-host-{name}", "title": f"sim-host-{name}", "code_file": "host.py", "language": "python", "kernel_type": "script",
                                                      "is_private": True, "enable_gpu": True, "enable_internet": True, "dataset_sources": [], "competition_sources": [], "kernel_sources": []}))
    (d / "info.json").write_text(json.dumps({"token": tok, "topic": topic, "model": model, "hours": hours}))
    os.chmod(d / "info.json", 0o600); os.chmod(d / "host.py", 0o600)
    out, rc = _kg("kernels", "push", "-p", str(d))
    print(out.replace(tok, "<hidden>"))
    return rc

def connect(name):
    d = ST / f"khost_{name}"; info = json.loads((d / "info.json").read_text())
    try:
        raw = urllib.request.urlopen(f"https://ntfy.sh/{info['topic']}/json?poll=1&since=all", timeout=30).read().decode()
    except Exception as e:
        raise SystemExit(f"could not reach the announce channel ({type(e).__name__})")
    urls = [json.loads(l).get("message", "") for l in raw.splitlines() if l.strip()]
    urls = [u for u in urls if re.fullmatch(r"https://[a-z0-9-]+\.trycloudflare\.com/v1", u)]
    if not urls: raise SystemExit("host has not announced a URL yet (still queued or starting); try again in a minute")
    r = subprocess.run([sys.executable, str(R / "sim" / "__main__.py"), "pool", "host", "add", name, urls[-1], info["token"], "--model", info["model"]], capture_output=True, text=True, cwd=R / "sim")
    print((r.stdout + r.stderr).strip().replace(info["token"], "<hidden>"))
    return r.returncode

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "launch":
        sys.exit(launch(a[1], a[a.index("--model") + 1] if "--model" in a else "gpt-oss:20b", float(a[a.index("--hours") + 1]) if "--hours" in a else 3))
    elif a[0] == "connect": sys.exit(connect(a[1]))
    elif a[0] == "status": print(_kg("kernels", "status", f"{user()}/sim-host-{a[1]}")[0].split("has ")[-1])
    elif a[0] == "stop": print("Kaggle has no stop command in the CLI; stop it from the notebook page: https://www.kaggle.com/code/" + user() + "/sim-host-" + a[1])
