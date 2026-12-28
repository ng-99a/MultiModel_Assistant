"""Pool test against a local fake OpenAI-style server with scripted per-key behaviour. python3 -I bench/pool_test.py [--mutate rotate|dead|cool|private]"""
import json, sys, threading, tempfile, pathlib, http.server, collections
sys.path[:0] = [str(pathlib.Path(__file__).resolve().parent.parent / "sim")]
import pool
MUT = sys.argv[2] if len(sys.argv) > 2 and sys.argv[1] == "--mutate" else None
hits = collections.Counter()
requests = []
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        key = self.headers["Authorization"].split()[-1]; body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        hits[key] += 1
        requests.append(body)
        def out(code, txt, hdr=None):
            self.send_response(code); [self.send_header(k, v) for k, v in (hdr or {}).items()]; self.end_headers(); self.wfile.write(txt.encode())
        if key.startswith("pay"): return out(402, "payment method required")
        if key.startswith("dead"): return out(401, "bad key")
        if key.startswith("limit"): return out(429, "slow down", {"Retry-After": "30"})
        if key.startswith("daily"): return out(429, "daily quota exceeded")
        if key.startswith("nobal"): return out(429, "insufficient balance, please top up")
        if key.startswith("boom"): return out(500, "oops")
        if body["model"] == "gone": return out(404, "no such model")
        if body["model"] == "context-overflow":
            return out(400, json.dumps({"error": {"type": "exceed_context_size_error", "message": "request (4562 tokens) exceeds the available context size (4096 tokens)"}}))
        out(200, json.dumps({"choices": [{"message": {"content": f"ok:{key}:{body['model']}"}}]}))
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_port}"
T = [0.0]; clock = lambda: T[0]
def mk(cfg):
    return pool.Pool(cfg, pathlib.Path(tempfile.mkdtemp()) / "s.json", clock)
if MUT == "rotate": pool.Pool.pick = lambda self, prov: next((k for k in self.keys(prov) if self.available(k)), None)
if MUT == "dead": pool.Pool._fail = lambda self, k, c, b, h: self._s(k["id"]).update(until=T[0] + 1)
if MUT == "cool": pool.Pool.available = lambda self, k: not self._s(k["id"])["dead"]
if MUT == "private": pool.SECRET = pool.PRIVATE = __import__("re").compile("$^")
if MUT == "no-privacy": pool.Pool.validate_payload = lambda *args, **kwargs: 1
res = []
def check(name, cond): res.append((name, bool(cond))); print(("PASS " if cond else "FAIL ") + name)
cfg = lambda **p: {"providers": p, "tasks": {"fast": [{"provider": n, "model": "m"} for n in p], "code": [{"provider": n, "model": "c"} for n in p]}}
# 1 rotation across accounts of the same provider
P = mk(cfg(a={"base_url": base, "keys": [{"key": "goodA", "label": "1"}, {"key": "goodB", "label": "2"}]}))
used = []
for _ in range(4): T[0] += 1; used.append(P.ask("hi", task="fast")["key"])
check("rotates between two accounts", used == ["a/1", "a/2", "a/1", "a/2"])
# 2 rate-limited key cools down, call still succeeds on the other account
hits.clear(); P = mk(cfg(a={"base_url": base, "keys": ["limit1", "goodC"]}))
r = P.ask("hi", task="fast"); T[0] += 1; r2 = P.ask("hi", task="fast")
check("429 key skipped, other account answers", r["key"] == "a/2" and r2["key"] == "a/2" and hits["limit1"] == 1)
T[0] += 31; P.ask("hi", task="fast"); P.ask("hi", task="fast")
check("cooldown expires, key returns", hits["limit1"] >= 2)
# 3 dead key never called again
hits.clear(); P = mk(cfg(a={"base_url": base, "keys": ["dead1", "goodD"]}))
for _ in range(3): T[0] += 1; P.ask("hi", task="fast")
check("401 key disabled after one call", hits["dead1"] == 1 and P.status()[0]["state"].startswith("dead"))
# 4 provider failover + 5 wrong model does not kill key
hits.clear(); cf = cfg(a={"base_url": base, "keys": ["dead2"]}, b={"base_url": base, "keys": ["goodE"]})
P = mk(cf); r = P.ask("hi", task="fast")
check("failover to next provider", r["provider"] == "b")
reservations = []
P = mk(cf)
r = P.ask(
    "hi",
    task="fast",
    before_request=lambda provider, model, input_tokens, output_tokens:
        reservations.append((provider, input_tokens, output_tokens)),
)
check(
    "budget preflight counts provider fallback attempts",
    r["provider"] == "b" and [item[0] for item in reservations] == ["a", "b"],
)
cf = {"providers": {"a": {"base_url": base, "keys": ["goodF"]}, "b": {"base_url": base, "keys": ["goodG"]}}, "tasks": {"fast": [{"provider": "a", "model": "gone"}, {"provider": "b", "model": "m"}]}}
P = mk(cf); r = P.ask("hi", task="fast")
check("wrong model: next candidate, key not blamed", r["provider"] == "b" and not P._s("a/1")["dead"] and P._s("a/1")["fail"] == 0)
P = mk(cfg(a={"base_url": base, "keys": ["good-context"]}))
try:
    P.ask("hi", task="fast", candidates=[("a", "context-overflow")])
    context_named = False
except pool.PoolError as e:
    context_named = "context-overflow" in str(e) and not P.st.get("bad/a/context-overflow")
check("context overflow is named and does not mark model or key bad", context_named and P._s("a/1")["fail"] == 0)
# 6 rpm cap
hits.clear(); P = mk(cfg(a={"base_url": base, "rpm": 2, "keys": ["goodH"]}, b={"base_url": base, "keys": ["goodI"]}))
pv = [P.ask("hi", task="fast")["provider"] for _ in range(4)]
check("rpm cap spills to next provider", pv == ["a", "a", "b", "b"])
# 7 daily quota long cooldown, 500 short cooldown
P = mk(cfg(a={"base_url": base, "keys": ["daily1"]}, b={"base_url": base, "keys": ["boom1"]}, c={"base_url": base, "keys": ["goodJ"]}))
r = P.ask("hi", task="fast")
check("daily quota 6h, 500 30s, third answers", r["provider"] == "c" and P._s("a/1")["until"] - T[0] > 5 * 3600 and 0 < P._s("b/1")["until"] - T[0] <= 30)
P = mk(cfg(a={"base_url": base, "keys": ["nobal1"]}, b={"base_url": base, "keys": ["goodM"]}))
r = P.ask("hi", task="fast")
check("no-balance 429 rests the key for hours", r["provider"] == "b" and P._s("a/1")["until"] - T[0] > 5 * 3600)
hits.clear(); P = mk(cfg(a={"base_url": base, "keys": ["env:goodN-with.dots_and-dashes"]}))
check("key pasted with env: prefix is used as the key", P.ask("hi", task="fast")["provider"] == "a" and hits["goodN-with.dots_and-dashes"] == 1)
P = mk(cfg(a={"base_url": base, "keys": ["pay1"]}, b={"base_url": base, "keys": ["goodO"]}))
r = P.ask("hi", task="fast")
check("402 payment-required key is disabled", r["provider"] == "b" and P._s("a/1")["dead"])
# 8 total failure + local fallback
P = mk(cfg(a={"base_url": base, "keys": ["dead3"]}))
try: P.ask("hi", task="fast"); ok = False
except pool.PoolError as e: ok = "dead3" not in str(e)
check("all fail raises PoolError without leaking keys", ok)
P = mk(cfg(a={"base_url": base, "keys": ["dead4"]}))
check("local fallback used", P.ask("hi", task="fast", local=lambda p: "L")["provider"] == "local")
# 9 private prompts never leave
hits.clear(); P = mk(cfg(a={"base_url": base, "keys": ["goodK"]}))
blocked = 0
for p in ("here is my password: hunter2", "transcribe this speaker audio", "key gsk_" + "a" * 30):
    try: P.ask(p, task="fast")
    except pool.PoolError: blocked += 1
check("secrets/private prompts blocked, nothing sent", blocked == 3 and hits["goodK"] == 0)
hits.clear()
P = mk(cfg(a={"base_url": base, "keys": ["good-budget"]}))
def reject_budget(*_):
    raise pool.PoolError("budget cap reached")

try:
    P.ask(
        "hi",
        task="fast",
        before_request=reject_budget,
    )
    budget_blocked = False
except pool.PoolError as exc:
    budget_blocked = "budget cap reached" in str(exc)
check("budget rejection occurs before provider request", budget_blocked and hits["good-budget"] == 0)
payloads = [
    {"messages": [{"role": "user", "content": "sk-abcdefghijklmnopqrstuvwxyz123456"}]},
    {"messages": [{"role": "tool", "content": "sk-abcdefghijklmnopqrstuvwxyz123456"}]},
    {"messages": [{"role": "assistant", "tool_calls": [{
        "id": "call-secret", "type": "function",
        "function": {"name": "write_file", "arguments": json.dumps({
            "path": "safe.txt", "content": "sk-abcdefghijklmnopqrstuvwxyz123456"
        })},
    }]}]},
    {"messages": [{"role": "assistant", "tool_calls": [{
        "id": "call-path", "type": "function",
        "function": {"name": "read_file", "arguments": json.dumps({"path": ".env"})},
    }]}]},
    {"messages": [{"role": "user", "content": r"Credentials are in C:\repo\state\credentials.json"}]},
]
hits.clear(); rejected = 0
for payload in payloads:
    try: P.ask("", task="fast", **payload)
    except pool.PoolError: rejected += 1
check(
    "complete payload secrets and protected paths blocked before request",
    rejected == len(payloads) and hits["goodK"] == 0,
)
try:
    P.ask("Read state/session.json", task="fast", allow_private=True)
    protected_bypass = False
except pool.PoolError as exc:
    protected_bypass = "protected path" in str(exc)
check("allow_private cannot bypass protected-path policy", protected_bypass and hits["goodK"] == 0)
# 10 state persistence, no keys stored, task kinds
P = mk(cfg(a={"base_url": base, "keys": ["dead5", "goodL"]})); P.ask("hi", task="fast")
raw = P.sp.read_text(); P2 = pool.Pool(P.cfg, P.sp, clock)
check("state saved without key text; dead flag persists", "dead5" not in raw and "goodL" not in raw and P2._s("a/1")["dead"])
P = mk(cfg(a={"base_url": base, "keys": ["goodQ"]}))
P.ask("hi", task="fast", temperature=1.0, presence_penalty=1.5)
check("per-model sampling options are sent", requests[-1]["temperature"] == 1.0 and requests[-1]["presence_penalty"] == 1.5)
check("task kinds", [pool.kind_of(x) for x in ("write a python function to sort", "prove that sqrt 2 is irrational", "what is the capital of France")] == ["code", "reason", "fast"])
print(f"pool: {sum(ok for _, ok in res)}/{len(res)}")
sys.exit(0 if all(ok for _, ok in res) else 1)
