"""Remote page test with a stub pool. python3 -I bench/remote_test.py [--mutate noauth|nolock|body]"""
import json, pathlib, sys, threading, urllib.request, urllib.error
sys.path[:0] = [str(pathlib.Path(__file__).resolve().parent.parent / "sim")]
import pool, remote
MUT = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--mutate" else None
class Stub:
    resets = 0
    def status(self): return [{"key": "g/1", "mask": "gsk…st", "state": "ready", "ok": 1, "fail": 0}]
    def reset(self, k=None): Stub.resets += 1
    def ask(self, prompt, task="auto", local=None, **k):
        if "password" in prompt: raise pool.PoolError("blocked: prompt looks private")
        if "down" in prompt: raise pool.PoolError("no provider answered; tried g/1:429")
        return {"text": "echo:" + prompt, "provider": "g", "model": "m", "key": "g/1", "task": task if task != "auto" else "fast"}
TOK = "s3cret-token"
class StubBrain:
    def answer(self, p):
        if "password" in p: return {"error": "blocked: private"}
        return {"answer": "B:" + p, "plan": "planned", "parts": [1, 2], "calls": 3, "secs": 1.5}
srv = remote.make_server("127.0.0.1", 0, Stub(), TOK, brain=StubBrain()); threading.Thread(target=srv.serve_forever, daemon=True).start()
B = f"http://127.0.0.1:{srv.server_port}"
if MUT == "noauth":
    remote.hmac.compare_digest = lambda a, b: True
if MUT == "body": remote.MAXBODY = 10**9
def req(path, body=None, tok=None):
    r = urllib.request.Request(B + path, json.dumps(body).encode() if body is not None else None, {"Authorization": f"Bearer {tok}"} if tok else {})
    try:
        with urllib.request.urlopen(r) as x: return x.status, x.read().decode()
    except urllib.error.HTTPError as e: return e.code, e.read().decode()
res = []
def check(n, c): res.append(bool(c)); print(("PASS " if c else "FAIL ") + n)
s, page = req("/")
check("page loads without token and has no secret", s == 200 and TOK not in page and "<textarea" in page)
check("status without token is 401", req("/api/status")[0] == 401)
check("ask without token is 401", req("/api/ask", {"prompt": "hi"})[0] == 401)
s, b = req("/api/status", tok=TOK); check("status with token", s == 200 and json.loads(b)["rows"][0]["mask"] == "gsk…st")
s, b = req("/api/ask", {"prompt": "hello", "task": "code"}, TOK); check("ask with token", s == 200 and json.loads(b)["text"] == "echo:hello")
check("bad task rejected", req("/api/ask", {"prompt": "hi", "task": "rm -rf"}, TOK)[0] == 400)
check("empty prompt rejected", req("/api/ask", {"prompt": " "}, TOK)[0] == 400)
s, b = req("/api/ask", {"prompt": "my password is x"}, TOK); check("private prompt -> 400", s == 400 and "blocked" in b)
check("pool failure -> 502", req("/api/ask", {"prompt": "down"}, TOK)[0] == 502)
check("oversize body -> 413", req("/api/ask", {"prompt": "a" * 30000}, TOK)[0] == 413)
s, b = req("/api/ask", {"prompt": "big job", "task": "brain"}, TOK); check("brain mode answers with plan info", s == 200 and json.loads(b)["text"] == "B:big job" and "2 part" in json.loads(b)["model"])
check("brain mode keeps the privacy block", req("/api/ask", {"prompt": "my password", "task": "brain"}, TOK)[0] == 400)
check("reset works", req("/api/reset", {}, TOK)[0] == 200 and Stub.resets == 1)
check("unknown path 404", req("/etc/passwd")[0] == 404 and req("/api/shell", {"cmd": "id"}, TOK)[0] == 404)
codes = [req("/api/status", tok="wrong")[0] for _ in range(6)]
check("5 wrong tries then lockout (429)", codes[:4] == [401] * 4 and codes[5] == 429)
check("locked sender cannot use the right token", req("/api/status", tok=TOK)[0] == 429)
print(f"remote: {sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
