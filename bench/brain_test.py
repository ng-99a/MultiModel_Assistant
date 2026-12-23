"""Decision-maker tests against a fake multi-model server. python3 -I bench/brain_test.py [--mutate rank|noretry|serial|nocritic]"""
import json, pathlib, re, sys, tempfile, threading, time, http.server
R = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(R / "sim"), str(R / "bench")]
import pool, brain
MUT = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--mutate" else None
LOG = []
GOOD = "```python\ndef add(a, b):\n    return a + b\n```\n```python\nassert add(1, 2) == 3\n```"
BAD = "```python\ndef add(a, b):\n    return a - b\n```\n```python\nassert add(1, 2) == 3\n```"
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); m = b["model"]; p = b["messages"][-1]["content"]; LOG.append((m, p))
        if m == "gone":
            self.send_response(404); self.end_headers(); self.wfile.write(b"no"); return
        smart = m.startswith("smart")
        if p.startswith("Split the task"):
            if "BADPLAN" in p: txt = "not json at all"
            elif "CYCLE" in p: txt = json.dumps({"subtasks": [{"id": "a", "kind": "fast", "prompt": "x", "deps": ["b"]}, {"id": "b", "kind": "fast", "prompt": "y", "deps": ["a"]}]})
            elif "ALPHA" in p: txt = json.dumps({"subtasks": [{"id": "a", "kind": "long", "prompt": "part A", "deps": []}, {"id": "b", "kind": "long", "prompt": "part B", "deps": []}, {"id": "c", "kind": "fast", "prompt": "merge them", "deps": ["a", "b"]}]})
            else: txt = json.dumps({"subtasks": [{"id": "a", "kind": "reason", "prompt": "RSN question", "deps": [], "verify": True}]})
        elif "Write the function and a few asserts" in p: txt = GOOD if smart else BAD
        elif "Proposed answer" in p: txt = ("PASS" if "RIGHT" in p.split("Proposed answer:")[1] else "FAIL: wrong") if smart else "PASS"
        elif "Combine them" in p: txt = "FINAL " + p.split("Results of the parts:")[1][:60]
        else:
            if m == "slowone": time.sleep(0.5)
            txt = "RIGHT " + p[-40:] if (smart or m == "slowone") else "WRONG"
        o = json.dumps({"choices": [{"message": {"content": txt}}]}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(o))); self.end_headers(); self.wfile.write(o)
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
def mk(seed=None, models=("smart1", "dumb1", "slowone")):
    tmp = pathlib.Path(tempfile.mkdtemp())
    cfg = {"providers": {"p1": {"base_url": base, "keys": ["k1", "k2"]}, "p2": {"base_url": base, "keys": ["k3"]}}, "tasks": {"fast": []},
           "catalog": [{"provider": "p1", "model": m} for m in models if m != "slowone"] + ([{"provider": "p2", "model": "slowone"}] if "slowone" in models else [])}
    B = brain.Brain(pool.Pool(cfg, tmp / "s.json"), brain.Board(tmp / "b.json"))
    B.log = tmp / "o.jsonl"
    for key, kinds in (seed or {}).items():
        for kind, (ok, n) in kinds.items():
            B.board._m(key)["k"][kind] = [ok, n]
    return B
if MUT == "serial": brain.Brain.__init__.__defaults__ = (None, None, None, 1)
if MUT == "noretry": brain.range = lambda n: [0] if n == 3 else list(__builtins__.range(n)) if hasattr(__builtins__, "range") else None
if MUT == "nocritic":
    verify = brain.Brain._verify
    def without_critic(self, sub, out, used):
        if sub["kind"] == "reason" and sub.get("verify"):
            return bool(out.strip()), ""
        return verify(self, sub, out, used)
    brain.Brain._verify = without_critic
res = []
def check(n, c): res.append(bool(c)); print(("PASS " if c else "FAIL ") + n)
SEED = {"p1/smart1": {"code": (9, 10), "reason": (9, 10), "long": (8, 10)}, "p1/dumb1": {"code": (1, 10), "reason": (2, 10), "long": (2, 10)}, "p2/slowone": {"long": (10, 10), "code": (5, 10), "reason": (1, 10)}}
B = mk(SEED)
if MUT == "rank": brain.Brain.rank = lambda self, kind, exclude=(), avoid=None: [e for e in self.usable() if e not in exclude]
r = B.rank("code")
check("ranks the model with the best record first", r[0] == ("p1", "smart1") and r[-1] == ("p1", "dumb1"))
B2 = mk(SEED)
for _ in range(40): B2.board.record("p1/smart1", "code", False); B2.board.record("p1/dumb1", "code", True)
check("ranking flips after the evidence changes (learning)", B2.rank("code")[0] == ("p1", "dumb1"))
# retry with the next model when the check fails (seed so the dumb one goes first)
S2 = json.loads(json.dumps(SEED)); S2["p1/dumb1"]["code"] = [10, 10]; S2["p1/smart1"]["code"] = [8, 10]
B = mk(S2); LOG.clear(); out = B.answer("write add(a, b) as a python function")
p = out["parts"][0]
check("code: wrong model fails its own asserts, next model passes", p["verified"] and p["model"] == "p1/smart1" and len(p["trace"]) == 2 and not p["trace"][0]["ok"])
check("failed attempt is recorded against the wrong model", B.board.d["p1/dumb1"]["k"]["code"][1] == 11 and B.board.d["p1/dumb1"]["k"]["code"][0] == 10)
check("outcome log has no prompt text", all("prompt" not in l for l in open(B.log).read().splitlines()) and len(open(B.log).read().splitlines()) == 2)
# planning, parallel waves, dependency context, synthesis
B = mk(SEED); LOG.clear(); t = time.time(); out = B.answer("ALPHA do part A and part B and then merge them")
dt = time.time() - t
check(f"plan with 3 parts, a and b (0.5 s each) run in parallel ({dt:.2f}s < 0.9)", len(out["parts"]) == 3 and dt < 0.9)
check("dependent part receives the outputs of a and b", any("[a]" in p and "[b]" in p and "Context from earlier steps" in p for m, p in LOG))
check("answer is the synthesis of the parts", out["answer"].startswith("FINAL"))
for bad, name in (("BADPLAN", "invalid JSON plan"), ("CYCLE", "cyclic plan")):
    B = mk(SEED); o = B.answer(f"{bad} first do something and then something else")
    check(f"{name} falls back to one step", len(o["parts"]) == 1 and "single" in o["plan"])
# critic from another model family
B = mk({**SEED, "p1/smart1": {"reason": (8, 10)}, "p1/dumb1": {"reason": (9, 10)}}); o = B.answer("prove RSNQ short question")
pt = o["parts"][0]
check("reason: critic rejects a wrong answer, retry gets a right one", pt["verified"] and pt["model"] != "p1/dumb1" and len(pt["trace"]) >= 2)
# private
B = mk(SEED); LOG.clear(); o = B.answer("my password is hunter2, help")
check("private prompt is blocked before any call", "error" in o and not LOG)
# everything down
B = mk(SEED); [B.board.down(f"{p}/{m}") for p, m in B.catalog]; o = B.answer("write add(a, b) as a python function")
check("all models down: clean error, no crash", "error" in o or (o["parts"] and not o["parts"][0]["verified"]))
# calibrate smoke: dead model is marked down, live model gets scored
B = mk(None, models=("smart1", "gone")); B.calibrate(levels=(1,), per_level=1, say=lambda *a: None)
check("calibrate marks a missing model DOWN and scores a live one", B.board.is_down("p1/gone") and sum(v[1] for v in B.board.d["p1/smart1"]["k"].values()) == 4)
print(f"brain: {sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
