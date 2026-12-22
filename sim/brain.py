"""Decision maker over the free-API pool: split a task into parts, give each part to the model that has measured best for that kind of work, run independent parts in parallel,
check each result (code is executed; reasoning gets a critic from another model family), retry on the next-best model, combine, and learn from every outcome.
  python3 sim brain "task"          answer
  python3 sim brain plan "task"     show the split and the model choices, call only the planner
  python3 sim brain calibrate       measure every model in the catalog on the bench (synthetic prompts only), fill state/scoreboard.json
  python3 sim brain board           show scores
Scores: Beta mean (ok + 2*prior) / (n + 2) per (provider/model, kind), plus a small exploration bonus for little-tested models and a latency penalty."""
import concurrent.futures as cf, importlib, json, math, os, pathlib, re, sys, threading, time
from typing import Annotated, TypedDict
from langgraph.graph import StateGraph, START, END
from langgraph.types import Send
from langsmith import traceable
# LangSmith tracing is off unless LANGSMITH_TRACING=true and LANGSMITH_API_KEY are set; prompt and answer text stay hidden by default.
os.environ.setdefault("LANGSMITH_HIDE_INPUTS", "true")
os.environ.setdefault("LANGSMITH_HIDE_OUTPUTS", "true")
HERE = pathlib.Path(__file__).parent
ST = pathlib.Path(os.environ.get("SIM_STATE", HERE.parent / "state"))
sys.path[:0] = [str(HERE), str(HERE.parent / "bench")]
import pool as poolmod
import tools
from common import J

KINDS = ["code", "reason", "classify", "tools", "long", "fast"]
PLAN = ('Split the task into the fewest subtasks (1 to 6) that separate AI calls can do. Reply JSON only: '
        '{"subtasks":[{"id":"a","kind":"code|reason|classify|tools|long|fast","prompt":"self-contained instruction for that part","deps":["ids whose output this part needs"],"verify":true}]}\n'
        "Use ONE subtask if the task is simple. Parts without deps run in parallel. kind: code = write or fix code; reason = maths, logic, analysis, planning; long = summarise or write at length; "
        "classify = label or route; tools = strict JSON or tool calls; fast = short facts or formatting. verify=true only where a mistake would be costly.\n\nTask: ")
CODE = ("Write the function and a few asserts that test it. Minimal code: no printing, no comments, no extra helpers or imports unless needed.\n"
        "Reply with exactly two python code blocks: first the function only, second the asserts only.")
CRITIC = "Task:\n{t}\n\nProposed answer:\n{a}\n\nIs the answer correct and complete? Reply on one line, exactly `PASS` or `FAIL: <short reason>`."
NEEDS_PLAN = re.compile(r"\b(and then|then|also|steps?|first|second|finally|compare|each|both|multiple|all of|as well as|plus)\b", re.I)

class PartState(TypedDict, total=False):
    """One part: attempt -> (verified or out of tries) ? end : attempt again."""
    sub: dict
    ctx: str
    msg: str
    tried: list
    trace: list
    best: tuple
    stop: bool

class TaskState(TypedDict, total=False):
    """Whole task: run every part whose dependencies are done, in parallel, until none are left."""
    subs: list
    results: Annotated[dict, lambda a, b: {**a, **b}]

class Board:
    """Scores per (provider/model, kind); saved to disk after every update."""
    def __init__(self, path):
        self.path, self.lock = pathlib.Path(path), threading.RLock()
        self.d = json.loads(self.path.read_text()) if self.path.exists() else {}

    def _m(self, key):
        return self.d.setdefault(key, {"k": {}, "secs": None, "down_until": 0, "prior": 0.5})

    def n(self, key, kind):
        return self._m(key)["k"].get(kind, [0, 0])[1]

    def score(self, key, kind):
        m = self._m(key); ok, n = m["k"].get(kind, [0, 0])
        if n == 0 and m["k"]:  # unseen kind: lean on how it did elsewhere
            ok, n = (sum(v[0] for v in m["k"].values()) * 0.8, sum(v[1] for v in m["k"].values()))
        return (ok + 2 * m["prior"]) / (n + 2)

    def record(self, key, kind, ok, secs=None):
        with self.lock:
            m = self._m(key); v = m["k"].setdefault(kind, [0, 0]); v[0] += bool(ok); v[1] += 1
            if secs is not None:
                m["secs"] = secs if m["secs"] is None else round(0.7 * m["secs"] + 0.3 * secs, 2)
            self.save()

    def down(self, key, secs=3600):
        with self.lock:
            self._m(key)["down_until"] = time.time() + secs; self.save()

    def is_down(self, key):
        return self._m(key)["down_until"] > time.time()

    def save(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp"); tmp.write_text(json.dumps(self.d, indent=1)); tmp.replace(self.path)

class Brain:
    MAX_TRIES = 3
    def __init__(self, pool=None, board=None, local=None, max_par=4):
        self.pool = pool or poolmod.Pool()
        self.board = board or Board(ST / "scoreboard.json")
        self.catalog = [(c["provider"], c["model"]) for c in self.pool.cfg.get("catalog", [])]
        self.local, self.max_par, self.calls = local, max_par, 0
        self.log = pathlib.Path(ST / "outcomes.jsonl")
        self.lock = threading.Lock()
        self._build_graphs()

    # ---- choosing
    def usable(self):
        out = []
        for p, m in self.catalog:
            if p in self.pool.cfg["providers"] and self.pool.capacity(p) and not self.board.is_down(f"{p}/{m}") \
                    and self.pool.st.get(f"bad/{p}/{m}", {}).get("until", 0) <= self.pool.clock():
                out.append((p, m))
        return out

    def rank(self, kind, exclude=(), avoid=None):
        """Best first. Score + exploration bonus for little-tested models - latency penalty; `avoid` (provider, model) is put last so a critic is a different model."""
        rows = []
        for p, m in self.usable():
            if (p, m) in exclude:
                continue
            key = f"{p}/{m}"; n = self.board.n(key, kind)
            s = self.board.score(key, kind) + 0.12 / math.sqrt(n + 1) - min((self.board._m(key)["secs"] or 0) / 400, 0.15)
            if avoid:
                s -= 0.5 if (p, m) == tuple(avoid) else 0.1 if p == avoid[0] else 0
            rows.append((s, p, m))
        rows.sort(reverse=True)
        return [(p, m) for _, p, m in rows]

    # ---- calling
    @traceable(run_type="llm", name="pool_ask")
    def _ask(self, cands, prompt, system=None, max_tokens=2500, wait=False, bench=False):
        if not cands:
            raise poolmod.PoolError("no usable model: add keys or run calibrate")
        while True:
            try:
                with self.lock: self.calls += 1
                return self.pool.ask(prompt, candidates=cands, system=system, max_tokens=max_tokens, timeout=120, local=self.local, allow_private=bench)
            except poolmod.PoolError as e:
                if not wait or "blocked" in str(e):
                    raise
                w = min([self.pool.wait_time(p) for p, _ in cands if self.pool.wait_time(p) is not None] or [None]) if hasattr(self.pool, "wait_time") else None
                if not w or w > 90:  # None: every key dead; 0: a key is free, so not a capacity problem; >90 s: a long rest (daily quota, no balance), do not sit and wait
                    raise
                time.sleep(min(w + 0.5, 70))

    def _note(self, key, kind, ok, secs, why=""):
        self.board.record(key, kind, ok, secs)
        with self.lock, open(self.log, "a") as f:
            f.write(json.dumps({"t": int(time.time()), "model": key, "kind": kind, "ok": bool(ok), "secs": secs, "why": why[:80]}) + "\n")

    # ---- planning
    def plan(self, task):
        kind = {"code": "code", "reason": "reason", "long": "long"}.get(poolmod.kind_of(task), "fast")
        single = [{"id": "a", "kind": kind, "prompt": task, "deps": [], "verify": kind in ("code", "reason")}]
        if len(task) < 240 and not NEEDS_PLAN.search(task):
            return single, "single (short, no sequence words)"
        try:
            r = self._ask(self.rank("reason")[:3], PLAN + task, max_tokens=1500)
            d = J(r["text"]) or {}
            subs = d.get("subtasks") or []
            ids = {s.get("id") for s in subs}
            ok = 1 <= len(subs) <= 6 and len(ids) == len(subs) and all(s.get("kind") in KINDS and isinstance(s.get("prompt"), str) and s["prompt"].strip() for s in subs) \
                and all(set(s.get("deps") or []) <= ids - {s["id"]} for s in subs)
            if ok:
                done, left = set(), list(subs)  # acyclic check
                while left:
                    ready = [s for s in left if set(s.get("deps") or []) <= done]
                    if not ready: ok = False; break
                    done |= {s["id"] for s in ready}; left = [s for s in left if s not in ready]
            if ok:
                return [{"id": s["id"], "kind": s["kind"], "prompt": s["prompt"], "deps": list(s.get("deps") or []), "verify": bool(s.get("verify")) or s["kind"] == "code"} for s in subs], f"planned by {r['provider']}/{r['model']}"
        except poolmod.PoolError as e:
            if "blocked" in str(e): raise
        return single, "single (planner failed or gave an invalid plan)"

    # ---- one part
    def _verify(self, sub, out, used):
        if sub["kind"] == "code":
            blocks = re.findall(r"```(?:python)?\s*(.*?)```", out, re.S)
            if len(blocks) < 2:
                return False, "reply needs two python blocks (function, asserts)"
            ok, err = tools.run_python(blocks[0].strip() + "\n" + blocks[1].strip())
            return ok, "" if ok else err[-400:]
        if sub.get("verify"):
            try:
                r = self._ask(self.rank("reason", avoid=used)[:2], CRITIC.format(t=sub["prompt"][:3000], a=out[:4000]), max_tokens=600)
            except poolmod.PoolError:
                return True, "critic unavailable"
            line = re.sub(r"<think>.*?</think>", "", r["text"], flags=re.S).strip()
            return line.upper().startswith("PASS"), line[:300]
        return bool(out.strip()), "" if out.strip() else "empty"

    def _attempt(self, st):
        sub, tried, trace = st["sub"], [tuple(t) for t in st["tried"]], st["trace"]
        kind, n = sub["kind"], len(trace) + 1
        prompt = (f"Context from earlier steps:\n{st['ctx']}\n\n" if st["ctx"] else "") + st["msg"] + ("\n" + CODE if kind == "code" else "")
        cands = self.rank(kind, exclude=tried)[:3]
        t = time.time()
        try:
            r = self._ask(cands, prompt)
        except poolmod.PoolError as e:
            return {"trace": trace + [{"try": n, "error": str(e)[:120]}], "stop": True}
        used = (r["provider"], r["model"]); key = f"{used[0]}/{used[1]}"; secs = round(time.time() - t, 1)
        out = re.sub(r"<think>.*?</think>", "", r["text"], flags=re.S).strip()
        ok, why = self._verify(sub, out, used)
        self._note(key, kind, ok, secs, why)
        return {"trace": trace + [{"try": n, "model": key, "ok": ok, "secs": secs}], "best": (out, key, ok), "stop": ok or n >= self.MAX_TRIES,
                "tried": tried + [used], "msg": sub["prompt"] + f"\n\nA previous attempt failed this check: {why}\nFix it."}

    def solve(self, sub, ctx=""):
        st = self.part_graph.invoke({"sub": sub, "ctx": ctx, "msg": sub["prompt"], "tried": [], "trace": []})
        best = st.get("best")
        return {"id": sub["id"], "kind": sub["kind"], "answer": best[0] if best else "", "model": best[1] if best else None,
                "verified": bool(best and best[2]), "trace": st["trace"]}

    # ---- graphs
    def _build_graphs(self):
        g = StateGraph(PartState)
        g.add_node("attempt", self._attempt)
        g.add_edge(START, "attempt")
        g.add_conditional_edges("attempt", lambda st: END if st.get("stop") else "attempt", ["attempt", END])
        self.part_graph = g.compile()

        def ready(st):
            done = st["results"]
            sends = [Send("part", {"sub": s, "ctx": "\n\n".join(f"[{d}] {done[d]['answer'][:3000]}" for d in s["deps"])})
                     for s in st["subs"] if s["id"] not in done and all(d in done for d in s["deps"])]
            return sends or END

        g = StateGraph(TaskState)
        g.add_node("wave", lambda st: {})
        g.add_node("part", lambda x: {"results": {x["sub"]["id"]: self.solve(x["sub"], x["ctx"])}})
        g.add_edge(START, "wave")
        g.add_conditional_edges("wave", ready, ["part", END])
        g.add_edge("part", "wave")
        self.task_graph = g.compile()

    # ---- whole task
    def answer(self, task):
        t0 = time.time(); self.calls = 0
        if poolmod.SECRET.search(task) or poolmod.PRIVATE.search(task):
            return {"error": "blocked: the task looks private (secret, password, audio or speaker data); nothing was sent to any cloud API"}
        try:
            subs, how = self.plan(task)
        except poolmod.PoolError as e:
            return {"error": str(e)}
        results = self.task_graph.invoke({"subs": subs, "results": {}}, {"max_concurrency": self.max_par})["results"]
        if len(subs) == 1:
            final = results[subs[0]["id"]]["answer"]
        else:
            body = "\n\n".join(f"[{s['id']}] ({s['kind']}) {results[s['id']]['answer'][:3500]}" for s in subs)
            try:
                final = self._ask(self.rank("long")[:3], f"Task: {task}\n\nResults of the parts:\n{body}\n\nCombine them into one final answer to the task. Add no facts that are not in the parts.", max_tokens=3000)["text"]
            except poolmod.PoolError:
                final = body
        lane = None
        try:
            import route; lane = route.rules_route(task)
        except Exception:
            pass
        return {"answer": final, "plan": how, "parts": [{k: v for k, v in r.items() if k != "answer"} | {"preview": r["answer"][:80]} for r in results.values()],
                "secs": round(time.time() - t0, 1), "calls": self.calls, "route_rules": lane}

    # ---- measuring
    def calibrate(self, levels=(2, 5, 8), per_level=2, only=None, say=print, force=False):
        """Smoke-test each catalog model, then run bench items (synthetic, no private data) and store pass rates per kind."""
        sets = []
        for role, kind in (("code", "code"), ("judge", "reason"), ("router", "classify"), ("toolcall", "tools")):
            its = importlib.import_module(role).items()
            pick = []
            for lv in levels:
                pick += [i for i in its if i["level"] == lv][:per_level]
            sets.append((kind, pick))
        by = {}
        for p, m in self.catalog:
            done = sum(v[1] for v in self.board._m(f"{p}/{m}")["k"].values())
            if only in (None, p) and (force or done < 24):
                by.setdefault(p, []).append(m)

        def work(p):
            for m in by[p]:
                key = f"{p}/{m}"
                try:
                    r = self._ask([(p, m)], "Reply with the single word: ok", max_tokens=200, wait=True)
                except poolmod.PoolError as e:
                    if "no usable keys" in str(e):  # resting key, not a broken model: leave it for a later run
                        say(f"{key}: deferred (key resting)"); continue
                    self.board.down(key); say(f"{key}: DOWN ({str(e)[:90]})"); continue
                say(f"{key}: up ({r['secs']}s)")
                res = {}
                for kind, its in sets:
                    for i in its:
                        try:
                            r = self._ask([(p, m)], i["prompt"], max_tokens=3000, wait=True, bench=True)
                            txt, secs = r["text"], r["secs"]
                        except poolmod.PoolError:
                            txt, secs = "", None  # no answer: counts as a failure, but says nothing about speed
                        ok = bool(i["check"](txt))
                        self.board.record(key, kind, ok, secs)
                        res[kind] = res.get(kind, 0) + ok
                say(f"{key}: " + " ".join(f"{k}={v}/{len(dict(sets)[k])}" for k, v in res.items()))
        with cf.ThreadPoolExecutor(max(1, len(by))) as ex:
            list(ex.map(work, by))

    def table(self):
        rows = []
        for key, m in sorted(self.board.d.items()):
            rows.append(f"{key:46} " + " ".join(f"{k}={m['k'][k][0]}/{m['k'][k][1]}" for k in KINDS if k in m["k"]) + (f"  {m['secs']}s" if m["secs"] else "") + ("  DOWN" if m["down_until"] > time.time() else ""))
        return "\n".join(rows)

def main(a):
    local = None
    if "--local" in a:
        from models import chat
        local = lambda p: chat("qwen3:8b", p); a = [x for x in a if x != "--local"]
    B = Brain(local=local)
    if not B.catalog:
        sys.exit("no catalog in sim/pool.json (see pool.example.json)")
    if a[0] == "calibrate":
        lv = tuple(int(x) for x in a[a.index("--levels") + 1].split(",")) if "--levels" in a else (2, 5, 8)
        B.calibrate(levels=lv, only=a[a.index("--only") + 1] if "--only" in a else None, force="--force" in a)
    elif a[0] == "board":
        print(B.table())
    elif a[0] == "plan":
        subs, how = B.plan(" ".join(a[1:]))
        print(how)
        for s in subs: print(f"  [{s['id']}] {s['kind']:8} deps={s['deps']} -> {', '.join(f'{p}/{m}' for p, m in B.rank(s['kind'])[:3])}\n       {s['prompt'][:100]}")
    else:
        r = B.answer(" ".join(a))
        print(json.dumps({k: v for k, v in r.items() if k != "answer"}, indent=1, ensure_ascii=False)); print("\n" + str(r.get("answer", r.get("error"))))

if __name__ == "__main__":
    main(sys.argv[1:])