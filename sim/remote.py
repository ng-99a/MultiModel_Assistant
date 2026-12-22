"""Remote control page for the pool. python3 sim/remote.py [--host 127.0.0.1] [--port 8765] [--local]
Only pool actions (status, ask, reset). No shell, no files. Every call needs the token; 5 wrong tries lock the sender out for 60 s."""
import hmac, json, os, pathlib, secrets, sys, time, http.server, threading
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import pool
TOKEN_FILE = pathlib.Path(os.environ.get("SIM_REMOTE_TOKEN", pathlib.Path(__file__).parent.parent / "state" / "remote_token"))
MAXBODY = 20000
PAGE = (pathlib.Path(__file__).parent / "remote_page.html").read_text()

def token():
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
    t = secrets.token_urlsafe(24)
    fd = os.open(TOKEN_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(t)
    return t

def make_server(host, port, P, tok, local=None, clock=time.time, brain=None):
    fails, lock = {}, threading.Lock()
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def send(self, code, obj, ctype="application/json"):
            b = (obj if isinstance(obj, str) else json.dumps(obj)).encode()
            self.send_response(code); self.send_header("Content-Type", ctype + "; charset=utf-8"); self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "no-store"); self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers(); self.wfile.write(b)
        def authed(self):
            ip, now = self.client_address[0], clock()
            with lock:
                n, until = fails.get(ip, (0, 0))
                if until > now:
                    self.send(429, {"error": "too many wrong tries; wait a minute"}); return False
            got = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            if got and hmac.compare_digest(got.encode(), tok.encode()):
                with lock: fails.pop(ip, None)
                return True
            with lock:
                n += 1; fails[ip] = (n, now + 60 if n >= 5 else 0)
            self.send(401, {"error": "bad token"}); return False
        def do_GET(self):
            if self.path == "/":
                return self.send(200, PAGE, "text/html")
            if self.path == "/api/status" and self.authed():
                return self.send(200, {"rows": P.status()})
            if self.path != "/api/status":
                self.send(404, {"error": "not found"})
        def do_POST(self):
            if self.path not in ("/api/ask", "/api/reset") or not self.authed():
                return self.send(404, {"error": "not found"}) if self.path not in ("/api/ask", "/api/reset") else None
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAXBODY:
                return self.send(413, {"error": "too large"})
            try: body = json.loads(self.rfile.read(n) or b"{}")
            except Exception: return self.send(400, {"error": "bad json"})
            if self.path == "/api/reset":
                P.reset(); return self.send(200, {"ok": True})
            prompt, task = str(body.get("prompt", "")).strip(), body.get("task", "auto")
            if not prompt or task not in ("auto", "fast", "code", "reason", "long", "brain"):
                return self.send(400, {"error": "need a prompt and a valid task"})
            if task == "brain":
                if not brain: return self.send(400, {"error": "brain is not enabled on this server"})
                r = brain.answer(prompt)
                if "error" in r: return self.send(400 if r["error"].startswith("blocked") else 502, {"error": r["error"]})
                return self.send(200, {"text": r["answer"], "provider": "brain", "model": f"{len(r['parts'])} part(s), {r['calls']} calls, {r['secs']}s", "key": r["plan"], "task": "plan+combine"})
            try:
                self.send(200, P.ask(prompt, task=task, local=local))
            except pool.PoolError as e:
                self.send(400 if str(e).startswith("blocked") else 502, {"error": str(e)})
    return http.server.ThreadingHTTPServer((host, port), H)

if __name__ == "__main__":
    a = sys.argv[1:]
    host = a[a.index("--host") + 1] if "--host" in a else "127.0.0.1"
    port = int(a[a.index("--port") + 1]) if "--port" in a else 8765
    local = None
    if "--local" in a:
        from models import chat
        local = lambda p: chat("qwen3:8b", p)
    tok = token()
    print(f"SIM pool remote on http://{host}:{port}  (token in {TOKEN_FILE}, not printed)", flush=True)
    if host not in ("127.0.0.1", "localhost"):
        print("warning: listening beyond this laptop; plain HTTP, use only on a network you trust or behind a tunnel", flush=True)
    br = None
    try:
        import brain
        br = brain.Brain(local=local)
    except Exception:
        pass
    make_server(host, port, pool.Pool(), tok, local, brain=br).serve_forever()
