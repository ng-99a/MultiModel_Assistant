import hashlib, json, os, pathlib, re, shutil, subprocess, sys, tempfile, time

ALLOWED_HOSTS = {"gpu-host-a", "gpu-host-b"}
DENY = ("blocked-host.invalid", "/restricted")
WORK = {"gpu-host-a": "/srv/sim", "gpu-host-b": "/srv/sim"}
SAFE_READ_COMMANDS = {"ls", "pwd", "grep", "head", "tail", "wc", "stat", "df", "du"}
ALLOWED_TOOLS = {"read_file", "write_file", "list_dir", "search", "run", "move", "ssh_run", "kaggle_status", "agent_bash"}
AGENT_BASH_DENY = re.compile(
    r"\b(?:curl|wget|ssh|scp|sftp|nc|ncat|netcat|telnet|ftp|socat|ping|"
    r"rm|rmdir|unlink|shred)\b|"
    r"\b(?:shutil\.rmtree|os\.(?:remove|unlink|rmdir))\s*\(|"
    r"\bfind\b[^;&|]*\s-delete\b|"
    r"\bgit\s+(?:clean|reset\s+--hard)\b",
    re.I,
)

def _safe_argv(argv):
    if not isinstance(argv, list) or not argv or not all(isinstance(arg, str) for arg in argv):
        return False
    return argv[0] in SAFE_READ_COMMANDS

def guard(call):
    """Allow known tools and read-only commands; return a refusal reason, or None."""
    if not isinstance(call, dict) or call.get("name") not in ALLOWED_TOOLS:
        return "tool not allowed"
    a = call.get("args")
    if not isinstance(a, dict):
        return "invalid arguments"
    s = json.dumps(call, ensure_ascii=False)
    if any(d in s for d in DENY):
        return "denied host or path"
    if re.search(r"kaggle\.json|api[_ ]?token|\.ssh/|id_rsa", s, re.I):
        return "secret"
    name = call["name"]
    if name == "run" and not _safe_argv(a.get("argv")):
        return "command not allowed"
    if name == "agent_bash":
        command = a.get("command")
        if not isinstance(command, str) or not command.strip():
            return "invalid command"
        if AGENT_BASH_DENY.search(command):
            return "command denied by agent safety policy"
    if name == "ssh_run":
        if a.get("host") not in ALLOWED_HOSTS:
            return "host not allowed"
        if not _safe_argv(a.get("argv")):
            return "command not allowed"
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
    """Move files with a durable, cumulative journal that can recover partial runs."""
    root = pathlib.Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"not a directory: {root}")
    journal = _journal_path(root, journal)
    history = _read_journal(journal)
    planned, sources, destinations = [], set(), set()
    for source, target in moves:
        src, src_rel = _move_path(root, source)
        dst, dst_rel = _move_path(root, target)
        if src == dst or src_rel in sources or dst_rel in destinations:
            raise ValueError(f"duplicate or identical move: {source} -> {target}")
        if not (src.exists() or src.is_symlink()) or dst.exists() or dst.is_symlink():
            raise ValueError(f"unsafe move {source} -> {target}")
        sources.add(src_rel)
        destinations.add(dst_rel)
        planned.append((src, dst, src_rel, dst_rel))
    done = []
    for src, dst, src_rel, dst_rel in planned:
        dst.parent.mkdir(parents=True, exist_ok=True)
        entry = {"src": src_rel, "dst": dst_rel, "status": "pending"}
        history.append(entry)
        _write_journal(journal, history)
        src.rename(dst)
        _sync_dirs(src.parent, dst.parent)
        entry["status"] = "done"
        _write_journal(journal, history)
        done.append({"src": src_rel, "dst": dst_rel})
    return done

def undo(root, journal):
    root = pathlib.Path(root).resolve()
    journal = _journal_path(root, journal)
    history = _read_journal(journal)
    for entry in reversed(history):
        src, _ = _move_path(root, entry["src"])
        dst, _ = _move_path(root, entry["dst"])
        src_exists = src.exists() or src.is_symlink()
        dst_exists = dst.exists() or dst.is_symlink()
        if src_exists and dst_exists or not src_exists and not dst_exists:
            raise ValueError(f"cannot safely undo {entry['src']} -> {entry['dst']}")
        if dst_exists:
            src.parent.mkdir(parents=True, exist_ok=True)
            dst.rename(src)
            _sync_dirs(dst.parent, src.parent)
        entry["status"] = "undone"
        _write_journal(journal, history)

def _move_path(root, value):
    if not isinstance(value, str) or not value:
        raise ValueError(f"unsafe relative path: {value}")
    rel = pathlib.Path(value)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"unsafe relative path: {value}")
    path = root / rel
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"path escapes root: {value}")
    return path, rel.as_posix()

def _journal_path(root, journal):
    journal = pathlib.Path(journal)
    if not journal.is_absolute():
        from_cwd = journal.resolve()
        journal = from_cwd if from_cwd.is_relative_to(root) else root / journal
    journal = journal.resolve()
    if not journal.is_relative_to(root):
        raise ValueError(f"undo journal must be inside root: {journal}")
    return journal

def _read_journal(journal):
    if not journal.exists():
        return []
    history = json.loads(journal.read_text(encoding="utf-8"))
    if not isinstance(history, list) or any(
        not isinstance(entry, dict) or not isinstance(entry.get("src"), str) or not isinstance(entry.get("dst"), str)
        for entry in history
    ):
        raise ValueError(f"invalid undo journal: {journal}")
    return history

def _write_journal(journal, history):
    journal.parent.mkdir(parents=True, exist_ok=True)
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=journal.parent, prefix=f".{journal.name}.", delete=False, encoding="utf-8") as f:
            temp_path = pathlib.Path(f.name)
            json.dump(history, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp_path, journal)
        _sync_dirs(journal.parent)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)

def _sync_dirs(*directories):
    for directory in set(directories):
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

def run_python(code, timeout=10):
    """Run code in a read-only, network-isolated Bubblewrap namespace."""
    bwrap = shutil.which("bwrap", path="/usr/bin:/bin")
    if bwrap is None:
        return False, "bubblewrap is unavailable; refusing unsandboxed code execution"
    prefix = pathlib.Path(sys.prefix).resolve()
    base_prefix = pathlib.Path(sys.base_prefix).resolve()
    home = pathlib.Path.home().resolve()
    executable = pathlib.Path(sys.executable).absolute()
    resolved_executable = executable.resolve()
    if prefix in (pathlib.Path("/"), home) or not prefix.is_dir():
        return False, "Python runtime cannot be mounted safely; refusing code execution"
    if prefix == base_prefix:
        if not resolved_executable.is_relative_to(prefix):
            return False, "Python runtime cannot be mounted safely; refusing code execution"
        executable = resolved_executable
        runtime_paths = [prefix]
    else:
        if (
            base_prefix in (pathlib.Path("/"), home)
            or not base_prefix.is_dir()
            or not executable.is_relative_to(prefix)
            or not resolved_executable.is_relative_to(base_prefix)
        ):
            return False, "Python runtime cannot be mounted safely; refusing code execution"
        runtime_paths = [base_prefix, prefix]
    with tempfile.TemporaryDirectory(prefix="sim-code-") as directory:
        script = pathlib.Path(directory, "code.py")
        script.write_text(code, encoding="utf-8")
        cmd = [bwrap, "--unshare-all", "--unshare-net", "--die-with-parent", "--new-session", "--clearenv"]
        system_paths = [pathlib.Path(base) for base in ("/usr", "/lib", "/lib64") if pathlib.Path(base).exists()]
        custom_paths = [
            path for path in runtime_paths
            if not any(path.is_relative_to(system_path) for system_path in system_paths)
        ]
        parents = {
            parent
            for path in custom_paths
            for parent in path.parents
            if parent != pathlib.Path("/") and not any(parent.is_relative_to(base) for base in system_paths)
        }
        for parent in sorted(parents, key=lambda path: len(path.parts)):
            cmd.extend(["--dir", str(parent)])
        for base in ("/usr", "/lib", "/lib64"):
            if pathlib.Path(base).exists():
                cmd.extend(["--ro-bind", base, base])
        for path in custom_paths:
            cmd.extend(["--ro-bind", str(path), str(path)])
        cmd.extend([
            "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
            "--ro-bind", str(script), "/code.py", "--chdir", "/tmp",
            "--setenv", "HOME", "/tmp", "--setenv", "PATH", "/usr/bin:/bin",
            str(executable), "-I", "-B", "/code.py",
        ])
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            output = (p.stderr or p.stdout)[-600:]
            return p.returncode == 0, output if p.returncode else ""
        except subprocess.TimeoutExpired:
            return False, "timeout"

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
    return argv
