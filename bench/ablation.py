"""Ablation of the SIM system per task. python3 bench/ablation.py --role code --cfg direct:qwen3:8b ... --out f.json"""
import argparse, json, pathlib, re, sys, time
H = pathlib.Path(__file__).parent
sys.path[:0] = [str(H), str(H.parent / "sim")]
import importlib
import system, tools
from models import chat

def files_resp(i, cfg):
    lv, n = i["level"], int(i["id"].rsplit("-", 1)[1])
    files, marker, code = importlib.import_module("files").build(lv, n - 1)
    ladder = cfg["ladder"]
    if n == 1:
        return json.dumps({"path": system.locate(files, f"Which file contains the code word {code} (exact)?", ladder)["path"]})
    instr = importlib.import_module("files").INSTR.split("\n")[0]
    return json.dumps({"moves": system.tidy(files, instr, ladder)["moves"]})

def code_resp(i, cfg):
    return "```python\n" + system.code(i["prompt"], cfg["ladder"], cfg.get("tries", 3))["code"] + "\n```"

def tool_resp(i, cfg):
    d = system.toolcall(i["prompt"], cfg["ladder"])
    return json.dumps(d)

def direct(i, cfg):
    return chat(cfg["ladder"][0], i["prompt"], max_tokens=4000)

def parse(c):
    mode, models = c.split(":", 1)
    return dict(mode=mode, ladder=models.split(","))

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--role", required=True)
    ap.add_argument("--cfg", required=True)  # direct:qwen3:8b | sys:qwen3:8b,gpt-oss:20b
    ap.add_argument("--levels", default="1-10")
    ap.add_argument("--out")
    a = ap.parse_args()
    cfg = parse(a.cfg)
    if cfg["mode"] == "sysT":
        system.CODE += " Shortest correct code wins: no input validation, no defensive checks, no helper functions, no type hints."
    lo, hi = map(int, a.levels.split("-"))
    its = [i for i in importlib.import_module(a.role).items() if lo <= i["level"] <= hi]
    fn = direct if cfg["mode"] == "direct" else {"files": files_resp, "code": code_resp, "toolcall": tool_resp}[a.role]
    rows = []
    for i in its:
        t = time.time()
        try:
            r = fn(i, cfg)
        except Exception as e:
            r = f"ERROR {e}"
        ok = bool(i["check"](r))
        rows.append(dict(id=i["id"], level=i["level"], ok=ok, secs=round(time.time() - t, 1), resp=r[:1500]))
        print(i["id"], "PASS" if ok else "fail", rows[-1]["secs"], flush=True)
    print("TOTAL", sum(x["ok"] for x in rows), "/", len(rows), a.role, a.cfg)
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
