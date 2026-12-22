"""Sort-by-month tidy test with an independent oracle (datetime, not the tool's code)."""
import os, random, tempfile, pathlib, datetime, sys
H = pathlib.Path(__file__).resolve().parent; sys.path[:0] = [str(H), str(H.parent / "sim")]
import tools, system
INSTR = "Sort this folder by the month each file was last modified: one YYYY-MM folder per month. Keep one copy of identical files; move extra copies, empty files and .DS_Store to _archive/<original path>."
BASE = datetime.datetime(2026, 1, 15).timestamp()

def build(root, level, seed):
    r = random.Random(level * 17 + seed); files = {}
    folders = ["", "a/", "b c/", "x/y/"]
    for k in range(4 + level * 4):
        p = r.choice(folders) + f"f{k % 5}_{r.randrange(9)}.{r.choice(['txt','png','pdf'])}"
        files.setdefault(p, f"c{k}")
    for p in r.sample(list(files), min(len(files), level)):
        files.setdefault(r.choice(folders) + "copy " + p.rsplit("/", 1)[-1], files[p])
    if level >= 3: files["a/.DS_Store"] = "x"; files["empty.txt"] = ""
    for p, c in files.items():
        f = pathlib.Path(root, p); f.parent.mkdir(parents=True, exist_ok=True); f.write_text(c)
        t = BASE + r.randrange(0, 300) * 86400; os.utime(f, (t, t))
    return files

def oracle(root, before_files, before_times, tool=tools):
    month = lambda t: datetime.datetime.fromtimestamp(t).strftime("%Y-%m")
    after = {str(p.relative_to(root)): p.read_text() for p in pathlib.Path(root).rglob("*") if p.is_file() and p.name != ".sim_undo.json"}
    if sorted(after.values()) != sorted(before_files.values()): return False
    live = {p: c for p, c in after.items() if not p.startswith("_archive/")}
    if any(c == "" or p.endswith(".DS_Store") for p, c in live.items()): return False
    want = {c for p, c in before_files.items() if c != "" and not p.endswith(".DS_Store")}
    for c in want:
        ps = [p for p, cc in live.items() if cc == c]
        if len(ps) != 1: return False
        orig = [q for q, cc in before_files.items() if cc == c]
        if ps[0].count("/") != 1: return False
        if ps[0].split("/")[0] not in {month(before_times[q]) for q in orig}: return False
    return True

def run(level, seed):
    d = tempfile.mkdtemp(); files = build(d, level, seed); times = tools.mtimes(d)
    r = system.tidy(tools.scan(d), INSTR, times=times)
    tools.apply_moves(d, [(m["src"], m["dst"]) for m in r["moves"]], pathlib.Path(d) / ".sim_undo.json")
    return oracle(d, files, times)

if __name__ == "__main__":
    res = [run(l, s) for l in range(1, 9) for s in (0, 1)]
    print(f"date tidy {sum(res)}/{len(res)}")
