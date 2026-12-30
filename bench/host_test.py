"""Hosted-endpoint path: auth proxy (hosts/start_host.py) -> pool host add -> pool ask, with a stub model server. python3 -I bench/host_test.py [--mutate noauth]"""
import json, os, pathlib, shutil, subprocess, sys, tempfile, threading, http.server, urllib.request, urllib.error
R = pathlib.Path(__file__).resolve().parent.parent
sys.path[:0] = [str(R / "hosts"), str(R / "sim")]
import start_host, pool
MUT = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--mutate" else None
if MUT == "noauth": start_host.hmac.compare_digest = lambda a, b: True
class Up(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        b = json.dumps({"data": [{"id": "stub-model"}]}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        b = json.dumps({"choices": [{"message": {"content": "hosted:" + d["messages"][-1]["content"]}}]}).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
up = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Up); threading.Thread(target=up.serve_forever, daemon=True).start()
TOK = "host-token-123"
px = start_host.make_proxy(f"http://127.0.0.1:{up.server_port}", TOK); threading.Thread(target=px.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{px.server_port}"
res = []
def check(n, c): res.append(bool(c)); print(("PASS " if c else "FAIL ") + n)
def get(path, tok=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(URL + path, headers={"Authorization": f"Bearer {tok}"} if tok else {})) as r: return r.status
    except urllib.error.HTTPError as e: return e.code
check("proxy: no token 401", get("/v1/models") == 401)
check("proxy: wrong token 401", get("/v1/models", "nope") == 401)
check("proxy: right token 200", get("/v1/models", TOK) == 200)
tmp = pathlib.Path(tempfile.mkdtemp()); cfg = tmp / "pool.json"
cfg.write_text(json.dumps({"providers": {}, "tasks": {"fast": [], "code": []}}))
env = {**os.environ, "SIM_POOL": str(cfg), "SIM_POOL_STATE": str(tmp / "s.json")}
cli = lambda *a: subprocess.run([sys.executable, str(R / "sim" / "__main__.py"), "pool", *a], capture_output=True, text=True, env=env, cwd=R / "sim")
r = cli("host", "add", "kag1", URL, TOK, "--tasks", "code,fast", "--hours", "10")
check("host add finds model and registers it", r.returncode == 0 and "stub-model" in r.stdout and json.loads(cfg.read_text())["tasks"]["code"][0]["provider"] == "kag1")
host_provider = json.loads(cfg.read_text())["providers"]["kag1"]
check("host policy allows code only for configured code task and expires", host_provider["code_ok"] and not host_provider["private_ok"] and isinstance(host_provider["expires_at"], float))
check("host add with a wrong token refuses", cli("host", "add", "bad", URL, "wrong").returncode != 0 and "bad" not in json.loads(cfg.read_text())["providers"])
check("host list shows it", "kag1" in cli("host", "list").stdout)
P = pool.Pool(json.loads(cfg.read_text()), tmp / "s2.json")
a = P.ask("write code for x", task="code")
check("pool ask goes through the host", a["provider"] == "kag1" and a["text"] == "hosted:write code for x")
try: P.ask("my password is hunter2", task="code"); ok = False
except pool.PoolError: ok = True
check("private prompt still blocked for hosts", ok)
px.shutdown(); px.server_close()
P2 = pool.Pool(json.loads(cfg.read_text()), tmp / "s3.json")
try: P2.ask("hello", task="code"); ok = False
except pool.PoolError: ok = True
check("host down: error, then 5-minute cooldown (ephemeral)", ok and 250 < P2._s("kag1/host")["until"] - P2.clock() <= 300)
check("local fallback when host down", P2.ask("hello", task="code", local=lambda p: "L")["provider"] == "local")
expired = pool.Pool(
    json.loads(cfg.read_text()),
    tmp / "expired-state.json",
    clock=lambda: host_provider["expires_at"] + 1,
)
try:
    expired.ask("hello", task="code")
    expiration_blocks = False
except pool.PoolError as e:
    expiration_blocks = "nothing (no usable keys)" in str(e)
check("expired registered host cannot receive new requests", expiration_blocks)
check("host remove cleans config", cli("host", "remove", "kag1").returncode == 0 and "kag1" not in json.loads(cfg.read_text())["providers"])
print(f"host: {sum(res)}/{len(res)}"); sys.exit(0 if all(res) else 1)
