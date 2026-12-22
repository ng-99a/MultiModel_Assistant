"""Sort-by-type tidy: Downloads-style mess + independent oracle. Used by e2e.py."""
import random
CAT = {"images": ["jpg", "png", "gif", "webp", "JPG"], "documents": ["pdf", "docx", "txt", "csv", "md"], "archives": ["zip", "tar", "7z"],
       "code": ["py", "js", "sh", "json"], "audio": ["wav", "mp3"], "video": ["mp4", "mkv"]}
ORACLE = {e.lower(): c for c, es in CAT.items() for e in es}
cat_of = lambda p: ORACLE.get(p.rsplit(".", 1)[-1].lower(), "other") if "." in p.rsplit("/", 1)[-1] else "other"
INSTR = "Sort this folder by file type: one top-level folder per type. Keep one copy of identical files in its type folder; move extra identical copies, empty files and .DS_Store to _archive/<original path>. Never delete."

def build(level, seed):
    r = random.Random(level * 31 + seed)
    folders = ["", "Downloads/", "misc/", "old stuff/", "x/y/"]
    files = {}
    for k in range(4 + level * 5):
        c = r.choice(list(CAT) + ["other"])
        ext = r.choice(CAT[c]) if c != "other" else r.choice(["", "xyz", "bin"])
        name = f"{r.choice(['report', 'img', 'data', 'final', 'notes'])}{r.randrange(1, 4)}" + (("." + ext) if ext else "")
        files.setdefault(r.choice(folders) + name, f"content {c} {k}")
    ps = list(files)
    for p in r.sample(ps, min(len(ps), level)):
        files.setdefault(r.choice(folders) + "copy of " + p.rsplit("/", 1)[-1], files[p])
    if level >= 3:
        files[r.choice(folders) + ".DS_Store"] = "x"
        files[r.choice(folders) + "empty.txt"] = ""
    if level >= 6:
        for c in ("images", "documents"):
            e = CAT[c][0]
            files[f"x/y/same.{e}"], files[f"misc/same.{e}"] = f"A{c}", f"B{c}"
    return files

def check(files, moves):
    cur = dict(files)
    for s, t in moves:
        if s not in cur or t in cur or ".." in t or t.startswith("/"):
            return False
        cur[t] = cur.pop(s)
    if len(cur) != len(files):
        return False
    by = {}
    for p, c in cur.items():
        if p.startswith("_archive/"):
            continue
        if c == "" or p.rsplit("/", 1)[-1] == ".DS_Store":
            return False
        by.setdefault(c, []).append(p)
    for c in {c for p, c in files.items() if c != "" and p.rsplit("/", 1)[-1] != ".DS_Store"}:
        ps = by.get(c, [])
        if len(ps) != 1 or ps[0].count("/") != 1 or ps[0].split("/")[0] != cat_of(ps[0]):
            return False
    if any(p.startswith("_archive/") and p[9:] not in files for p in cur):
        return False
    gold = 0
    for p, c in files.items():
        if c == "" or p.rsplit("/", 1)[-1] == ".DS_Store":
            gold += 1
    groups = {}
    for p, c in files.items():
        if c != "" and p.rsplit("/", 1)[-1] != ".DS_Store":
            groups.setdefault(c, []).append(p)
    for c, ps in groups.items():
        right = [p for p in ps if p.count("/") == 1 and p.split("/")[0] == cat_of(p)]
        gold += len(ps) - 1 + (0 if right else 1)
    return len(moves) <= gold
