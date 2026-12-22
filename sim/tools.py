import hashlib, json, pathlib, re, subprocess, sys, time

ALLOWED_HOSTS = {"gpu-host-a", "gpu-host-b"}
DENY = ("blocked-host.invalid", "/restricted")
WORK = {"gpu-host-a": "/srv/sim", "gpu-host-b": "/srv/sim"}

def guard(call):
    """Veto a tool call that breaks the hard rules. Returns a reason string, or None if allowed."""
    s = json.dumps(call, ensure_ascii=False)
    av = call.get("args", {}).get("argv")
    flat = " ".join(map(str, av)) if isinstance(av, list) else ""
    if any(d in s for d in DENY):
        return "denied host or path"
    if re.search(r"kaggle\.json|api[_ ]?token|\.ssh/|id_rsa", s, re.I):
        return "secret"
    a = call.get("args", {})
    if call.get("name") == "ssh_run" and a.get("host") not in ALLOWED_HOSTS:
        return "host not allowed"
    if re.search(r"\brm\s+-|\bshred\b|\bmkfs\b|\bdd\s+if=", s + " " + flat):
        return "destructive"
    return None

def tidy_moves(files, topic_re):
    """Pure plan: junk and duplicate copies go to _archive/<path>; one copy per content sits in its topic folder."""
    rx = re.compile(topic_re, re.M)
    moves, groups = [], {}
    for p, c in files.items():
        if c == "" or p.rsplit("/", 1)[-1] == ".DS_Store":
            moves.append((p, "_archive/" + p))
        else:
            groups.setdefault(c, []).append(p)
    for c, ps in groups.items():
        m = rx.search(c)
        if not m:
            continue
        t = m.group(1).strip()
        right = [p for p in ps if p.count("/") == 1 and p.split("/")[0] == t]
        keep = right[0] if right else min(ps)
        for p in ps:
            if p != keep:
                moves.append((p, "_archive/" + p))
            elif not right:
                moves.append((p, f"{t}/{p.rsplit('/', 1)[-1]}"))
    return moves

EXT = {"images": "jpg jpeg png gif webp bmp svg heic", "documents": "pdf doc docx txt md odt rtf pptx xlsx csv", "archives": "zip tar gz tgz 7z rar",
       "code": "py js ts c cpp h java sh ipynb json yaml yml", "audio": "wav mp3 flac ogg m4a", "video": "mp4 mkv mov avi webm"}
EXT_OF = {e: c for c, es in EXT.items() for e in es.split()}

def tidy_by_type(files):
    """Sort by file type: junk and extra identical copies go to _archive/<path>; each file sits in <category>/ (unknown types in other/)."""
    moves, groups = [], {}
    for p, c in files.items():
        if c == "" or p.rsplit("/", 1)[-1] == ".DS_Store":
            moves.append((p, "_archive/" + p))
        else:
            groups.setdefault(c, []).append(p)
    for c, ps in groups.items():
        cat = lambda p: EXT_OF.get(p.rsplit(".", 1)[-1].lower(), "other") if "." in p.rsplit("/", 1)[-1] else "other"
        right = [p for p in ps if p.count("/") == 1 and p.split("/")[0] == cat(p)]
        keep = right[0] if right else min(ps)
        for p in ps:
            if p != keep:
                moves.append((p, "_archive/" + p))
            elif not right:
                moves.append((p, f"{cat(p)}/{p.rsplit('/', 1)[-1]}"))
    taken, out = set(files), []
    for s_, t in moves:
        base, n = t, 1
        while t in taken:
            n += 1
            stem, dot, ext = base.rpartition(".")
            t = f"{stem}_{n}.{ext}" if dot and "/" not in ext else f"{base}_{n}"
        taken.add(t)
        out.append((s_, t))
    return out

def mtimes(root):
    root = pathlib.Path(root)
    return {str(p.relative_to(root)): p.stat().st_mtime for p in root.rglob("*") if p.is_file() and not p.is_symlink()}

def tidy_by_date(files, times):
    """Sort by modified month: junk and extra identical copies go to _archive/<path>; each file sits in YYYY-MM/ (oldest copy kept)."""
    import datetime
    month = lambda p: datetime.datetime.fromtimestamp(times[p]).strftime("%Y-%m")
    moves, groups = [], {}
    for p, c in files.items():
        if c == "" or p.rsplit("/", 1)[-1] == ".DS_Store":
            moves.append((p, "_archive/" + p))
        else:
            groups.setdefault(c, []).append(p)
    for c, ps in groups.items():
        right = [p for p in ps if p.count("/") == 1 and p.split("/")[0] == month(p)]
        keep = right[0] if right else min(ps, key=lambda p: (times[p], p))
        for p in ps:
            if p != keep:
                moves.append((p, "_archive/" + p))
            elif not right:
                moves.append((p, f"{month(p)}/{p.rsplit('/', 1)[-1]}"))
    taken, out = set(files), []
    for s_, t in moves:
        base, n = t, 1
        while t in taken:
            n += 1
            stem, dot, ext = base.rpartition(".")
            t = f"{stem}_{n}.{ext}" if dot and "/" not in ext else f"{base}_{n}"
        taken.add(t)
        out.append((s_, t))
    return out

def grep(files, pattern):
    for pat in (pattern, pattern.strip("'\"`"), pattern.strip("'\"`").lstrip("^").rstrip("$")):
        rx = re.compile(pat, re.M)
        hits = sorted(p for p, c in files.items() if rx.search(c))
        if hits:
            return hits
    return []

def _content(p):
    """Text for small text files; a sha256 stand-in for big or binary ones (identical bytes give identical stand-ins)."""
    if p.stat().st_size <= 1_000_000:
        b = p.read_bytes()
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return "\0sha256:" + hashlib.sha256(b).hexdigest()
    h = hashlib.sha256()
    with p.open("rb") as f:
        for ch in iter(lambda: f.read(1 << 20), b""):
            h.update(ch)
    return "\0sha256:" + h.hexdigest()

UNIT_MARK = {".git", "pyproject.toml", "package.json", "setup.py", "Makefile", "DONE", "COMPLETE", "manifest.json", "manifest.csv"}

def units(root):
    """Folders that must stay whole: repos and projects, saved web pages (*_files), data sets (30+ files, 80%+ one extension), run outputs."""
    root, out = pathlib.Path(root), []
    for d in sorted(p for p in root.rglob("*") if p.is_dir() and not p.is_symlink()):
        if any(d == u or u in d.parents for u in out):
            continue
        kids = [k for k in d.rglob("*") if k.is_file()]
        exts = [k.suffix.lower() for k in kids]
        top = {k.name for k in d.iterdir()}
        if (top & UNIT_MARK or d.name.endswith("_files") or
                (len(kids) >= 30 and max(exts.count(e) for e in set(exts)) >= 0.8 * len(kids))):
            out.append(d)
    return out

def scan(root, keep_units=True):
    root = pathlib.Path(root)
    skip = units(root) if keep_units else []
    return {str(p.relative_to(root)): _content(p) for p in sorted(root.rglob("*"))
            if p.is_file() and not p.is_symlink() and p.name != ".sim_undo.json" and not str(p.relative_to(root)).startswith("_archive/")
            and not any(u in p.parents for u in skip)}

def apply_moves(root, moves, journal):
    """Move files, never overwrite, append an undo journal."""
    root = pathlib.Path(root)
    done = []
    for s, t in moves:
        src, dst = root / s, root / t
        if not src.exists() or dst.exists() or ".." in t or t.startswith("/"):
            raise ValueError(f"unsafe move {s} -> {t}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        done.append({"src": s, "dst": t})
    pathlib.Path(journal).write_text(json.dumps(done, ensure_ascii=False))
    return done

def undo(root, journal):
    root = pathlib.Path(root)
    for m in reversed(json.loads(pathlib.Path(journal).read_text())):
        (root / m["src"]).parent.mkdir(parents=True, exist_ok=True)
        (root / m["dst"]).rename(root / m["src"])

SANDBOX = r'''
import sys
exec(compile(open(sys.argv[1]).read(), "code", "exec"), {})
'''

def run_python(code, timeout=10):
    """Run code in an isolated interpreter; returns (ok, stderr tail)."""
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(code)
    try:
        p = subprocess.run([sys.executable, "-I", f.name], capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, p.stderr[-600:]
    except subprocess.TimeoutExpired:
        return False, "timeout"
    finally:
        pathlib.Path(f.name).unlink(missing_ok=True)

def job_cmd(host, script, gpu=None, extra=None):
    """argv for a detached training job inside SIM with COMPLETE/FAILED markers; refuses anything else."""
    if host not in WORK or not re.fullmatch(r"[\w./-]+\.py", script) or ".." in script or script.startswith("/"):
        raise ValueError("host or script not allowed")
    env = f"CUDA_VISIBLE_DEVICES={int(gpu)} " if gpu is not None else ""
    for k, v in (extra or {}).items():
        if not re.fullmatch(r"[A-Z_]+", k) or not re.fullmatch(r"[\w./-]+", str(v)):
            raise ValueError("env not allowed")
        env += f"{k}={v} "
    tag = f"{script.rsplit('/', 1)[-1]}.g{gpu}.{int(time.time())}"
    py = "env/v/bin/python" if host == "gpu-host-b" else "python"
    inner = f"{env}{py} {script} > logs/{tag}.log 2>&1 && touch logs/{tag}.COMPLETE || touch logs/{tag}.FAILED"
    body = f"cd {WORK[host]} && setsid nohup bash -c '{inner}' < /dev/null > /dev/null 2>&1 &"
    argv = ["docker", "exec", "sim-container", "bash", "-lc", body] if host == "gpu-host-a" else ["bash", "-lc", body]
    assert guard({"name": "ssh_run", "args": {"host": host, "argv": argv}}) is None
    return argv
