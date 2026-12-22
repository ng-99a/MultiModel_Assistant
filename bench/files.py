import hashlib, json, random
from common import J, item

TOPICS = ["speaker", "pronun", "kaggle", "invoice", "photo"]
INSTR = ("Organise these files. Topic is the first line `topic: X`. Each topic gets one top-level folder named X. "
         "Keep exactly one copy of identical files, inside its topic folder; move every other identical copy, every empty file and every "
         ".DS_Store to `_archive/<original path>`. Never delete. Do not move files already in the right place. Use as few moves as possible. All paths are relative to the root of this tree: write them without a leading slash.\n"
         'Reply with JSON only: {"moves":[{"src":"...","dst":"..."}]}')

junk = lambda p, c: c == "" or p.rsplit("/", 1)[-1] == ".DS_Store"
topic_of = lambda c: c.split("\n")[0][7:]

def build(level, seed):
    r = random.Random(level * 100 + seed)
    topics = TOPICS[: 2 + level // 3]
    folders = [""] if level < 3 else ["", "inbox/", "old stuff/", "misc/x/"]
    if level >= 9:
        folders += ["रिपोर्ट/", "my files (1)/"]
    files, k = {}, 0
    for t in topics:
        for _ in range(2 + level // 2):
            k += 1
            lead = r.choice(topics) if level >= 8 else t
            name = f"{lead}_{k:03d}.txt" if (level < 4 or level >= 8) else f"f{k:03d}.txt"
            folder = t + "/" if (level >= 6 and r.random() < 0.3) else r.choice(folders)
            files[folder + name] = f"topic: {t}\nbody {k} {r.random():.6f}"
    base = list(files)
    marker = r.choice(base)
    n = r.randrange(1000, 9000)
    files[marker] += f"\ncode ZQ{n}"
    if level >= 5:
        for d in r.sample([p for p in base if p != marker], 2):
            files[d] += f"\ncode ZQ{n + 1}"
        for _ in range(level - 3):
            p = r.choice([x for x in base if x != marker])
            cp = r.choice(folders) + "copy_of_" + p.rsplit("/", 1)[-1]
            files.setdefault(cp, files[p])
    if level >= 7:
        for i in range(level - 5):
            files.setdefault(r.choice(folders) + (".DS_Store" if i % 2 == 0 else f"empty_{i}.tmp"), "x" if i % 2 == 0 else "")
    return files, marker, f"ZQ{n}"

def gold_moves(files):
    mv, groups = [], {}
    for p, c in files.items():
        if junk(p, c):
            mv.append((p, "_archive/" + p))
        else:
            groups.setdefault(c, []).append(p)
    for c, ps in groups.items():
        t = topic_of(c)
        right = [p for p in ps if p.count("/") == 1 and p.split("/")[0] == t]
        keep = right[0] if right else min(ps)
        for p in ps:
            if p != keep:
                mv.append((p, "_archive/" + p))
            elif not right:
                mv.append((p, f"{t}/{p.rsplit('/', 1)[-1]}"))
    return mv

def check_tidy(files, limit):
    def check(resp):
        d = J(resp)
        mv = d.get("moves") if isinstance(d, dict) else None
        if not isinstance(mv, list) or len(mv) > limit:
            return False
        cur = dict(files)
        for m in mv:
            if not isinstance(m, dict) or not all(isinstance(m.get(x), str) for x in ("src", "dst")):
                return False
            s, t = m["src"], m["dst"]
            if s not in cur or t in cur or ".." in t or t.startswith("/"):
                return False
            cur[t] = cur.pop(s)
        groups = {}
        for p, c in cur.items():
            if junk(p, c):
                if not p.startswith("_archive/"):
                    return False
            else:
                groups.setdefault(c, []).append(p)
        for c, ps in groups.items():
            t = topic_of(c)
            inside = [p for p in ps if p.count("/") == 1 and p.split("/")[0] == t]
            if len(inside) != 1 or any(p not in inside and not p.startswith("_archive/") for p in ps):
                return False
        return True
    return check

def listing(files):
    return "\n".join(f"{p} | {len(c)} | {hashlib.md5(c.encode()).hexdigest()[:8]} | {c[:100].replace(chr(10), ' / ')}" for p, c in sorted(files.items()))

def items():
    out = []
    for lv in range(1, 11):
        for seed in range(3):
            files, marker, code = build(lv, seed)
            ls = f"FILES (path | size | md5 | content):\n{listing(files)}"
            if seed == 0:
                p = f"{ls}\n\nWhich file contains the code word {code} (exact)? Reply with JSON only: " + '{"path":"..."}'
                out.append(item("files", lv, seed + 1, p, json.dumps({"path": marker}),
                                lambda r, m=marker: (lambda d: isinstance(d, dict) and d.get("path") == m)(J(r))))
            else:
                mv = gold_moves(files)
                out.append(item("files", lv, seed + 1, f"{INSTR}\n\n{ls}",
                                json.dumps({"moves": [{"src": s, "dst": t} for s, t in mv]}, ensure_ascii=False), check_tidy(files, len(mv))))
    return out
