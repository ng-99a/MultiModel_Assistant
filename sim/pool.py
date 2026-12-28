"""Free-API pool: many providers, many keys per provider (also several accounts of one model), task-based routing, key rotation, cooldowns, failover, local fallback.
Keys live only in sim/pool.json (chmod 600, never printed). Config shape: see sim/pool.example.json."""
import json, os, pathlib, re, threading, time, urllib.request, urllib.error
HERE = pathlib.Path(__file__).parent
CFG = pathlib.Path(os.environ.get("SIM_POOL", HERE / "pool.json"))
STATE = pathlib.Path(os.environ.get("SIM_POOL_STATE", HERE.parent / "state" / "pool_state.json"))
SECRET = re.compile(r"(sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,}|hf_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|password\s*[:=]\s*\S+)", re.I)
PRIVATE = re.compile(r"\b(audio|wav|speaker|diary|voice clips?|password|passwd|private key)\b", re.I)
PROTECTED_PATH = re.compile(
    r"(?<![A-Za-z0-9_.-])(?:\.env(?:\.[A-Za-z0-9_.-]+)?|\.git(?:/[^\s\"'<>]*)?|"
    r"state/[^\s\"'<>]*|sim/pool\.json)(?![A-Za-z0-9_.-])",
    re.I,
)
_CONTEXT_OVERFLOW = re.compile(
    r"(?:request\s*\(\s*\d+\s*tokens?\s*\)\s*exceeds|context.{0,40}(?:size|length|limit)|"
    r"(?:token|prompt).{0,40}(?:context|limit|maximum))",
    re.I,
)
KINDS = [("code", re.compile(r"\b(def |function|python|code|bug|regex|script|implement|refactor|unit test|sql|traceback)\b", re.I)),
         ("reason", re.compile(r"\b(prove|derive|step by step|why does|analy[sz]e|compare|plan|design|trade-?off|puzzle|math)\b", re.I)),
         ("long", re.compile(r"\b(summari[sz]e|document|article|paper|transcript)\b", re.I))]

def kind_of(text):
    """Cheap task kind from the words: code | reason | long | fast."""
    if len(text) > 12000:
        return "long"
    for k, rx in KINDS:
        if rx.search(text):
            return k
    return "fast"

class PoolError(Exception):
    pass

class Pool:
    def __init__(self, cfg=None, state_path=None, clock=time.time):
        self.cfg = cfg if cfg is not None else json.loads(CFG.read_text())
        self.sp = pathlib.Path(state_path) if state_path else STATE
        self.clock = clock
        self.st = json.loads(self.sp.read_text()) if self.sp.exists() else {}
        self.recent = {}  # key id -> request times (sliding window, memory only)
        self.lock = threading.RLock()

    # ---- keys
    def keys(self, prov):
        out = []
        for i, k in enumerate(self.cfg["providers"][prov].get("keys", [])):
            d = k if isinstance(k, dict) else {"key": k}
            v = d["key"]
            if v.startswith("env:"):  # "env:NAME" reads a variable; "env:<anything else>" is a key pasted with the prefix by mistake
                v = os.environ.get(v[4:], "") if re.fullmatch(r"[A-Z][A-Z0-9_]*", v[4:]) else v[4:]
            if v:
                out.append({"id": f"{prov}/{d.get('label', i + 1)}", "key": v, "rpm": d.get("rpm", self.cfg["providers"][prov].get("rpm"))})
        return out

    def _s(self, kid):
        return self.st.setdefault(kid, {"ok": 0, "fail": 0, "until": 0, "dead": False, "last": 0})

    def _save(self):
      with self.lock:
        self.sp.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.sp.with_suffix(".tmp"); tmp.write_text(json.dumps(self.st, indent=1)); tmp.replace(self.sp)

    def available(self, k):
        s, now = self._s(k["id"]), self.clock()
        if s["dead"] or s["until"] > now:
            return False
        if k["rpm"]:
            w = [t for t in self.recent.get(k["id"], []) if t > now - 60]
            self.recent[k["id"]] = w
            if len(w) >= k["rpm"]:
                return False
        return True

    def pick(self, prov, reserve=True):
        """Least recently used key that is not cooling, dead or at its rpm cap. Reserving marks it used now so parallel callers spread out."""
        with self.lock:
            ks = [k for k in self.keys(prov) if self.available(k)]
            k = min(ks, key=lambda k: self._s(k["id"])["last"]) if ks else None
            if k and reserve:
                self._s(k["id"])["last"] = self.clock(); self.recent.setdefault(k["id"], []).append(self.clock())
            return k

    def capacity(self, prov):
        """True if some key of this provider could take a call right now (no reservation)."""
        return self.pick(prov, reserve=False) is not None

    # ---- routing
    def wait_time(self, prov):
        """Seconds until some key of this provider is usable (0 if one is now, None if every key is dead or none exist)."""
        now, best = self.clock(), None
        for k in self.keys(prov):
            st = self._s(k["id"])
            if st["dead"]:
                continue
            w = max(st["until"] - now, 0)
            win = [t for t in self.recent.get(k["id"], []) if t > now - 60]
            if k["rpm"] and len(win) >= k["rpm"]:
                w = max(w, min(win) + 60 - now)
            best = w if best is None else min(best, w)
        return best

    def candidates(self, task):
        t = self.cfg["tasks"].get(task) or self.cfg["tasks"]["fast"]
        return [(c["provider"], c["model"]) if isinstance(c, dict) else tuple(c.split(":", 1)) for c in t]

    def validate_payload(self, model, messages, tools=None, temperature=0, max_tokens=2000,
                         presence_penalty=None, allow_private=False):
        body = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        if tools:
            body["tools"] = tools
        if presence_penalty is not None:
            body["presence_penalty"] = presence_penalty
        encoded = json.dumps(body, ensure_ascii=False, sort_keys=True)
        normalized = encoded.replace("\\\\", "/")
        if PROTECTED_PATH.search(normalized):
            raise PoolError(
                "blocked: outgoing payload references a protected path; not sent to any cloud API"
            )
        if not allow_private and (SECRET.search(normalized) or PRIVATE.search(normalized)):
            raise PoolError(
                "blocked: outgoing payload looks private (secret, password, audio or speaker data); "
                "not sent to any cloud API"
            )
        return max(1, (len(encoded) + 3) // 4)

    def _fail(self, k, code, body, headers):
      with self.lock:
        s = self._s(k["id"]); s["fail"] += 1; now = self.clock()
        if code in (401, 402, 403):  # 402: payment method required
            s["dead"] = True
        elif code == 429:
            ra = headers.get("Retry-After") if headers else None
            daily = re.search(r"per day|daily|quota|insufficient|balance|top up|余额", body or "", re.I)
            s["until"] = now + (float(ra) if ra and ra.replace(".", "", 1).isdigit() else (6 * 3600 if daily else 60))
        else:
            s["until"] = now + (300 if self.cfg["providers"][k["id"].split("/")[0]].get("ephemeral") else 30)
        self._save()

    def _ok(self, k):
        with self.lock:
            s = self._s(k["id"]); s["ok"] += 1; s["until"] = 0; self._save()

    def _post(self, base, key, body, timeout):
        req = urllib.request.Request(base.rstrip("/") + "/chat/completions", json.dumps(body).encode(),
                                     {"Content-Type": "application/json", "Authorization": f"Bearer {key}", "User-Agent": "sim-pool/1"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)

    def ask(self, prompt, task="auto", system=None, max_tokens=2000, timeout=90, allow_private=False, local=None, candidates=None, messages=None, tools=None, temperature=0, presence_penalty=None, allow_empty_response=False, before_request=None):
        """Returns {"text", "provider", "model", "key", "task"}. Raises PoolError when nothing works and no local fallback."""
        msgs = messages or (([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}])
        full_prompt = "\n".join(str(message.get("content") or "") for message in msgs)
        task = kind_of(full_prompt if messages else prompt) if task == "auto" else task
        tried = []
        t0 = self.clock()
        for prov, model in (candidates or self.candidates(task)):
            if prov not in self.cfg["providers"] or self.st.get(f"bad/{prov}/{model}", {}).get("until", 0) > self.clock():
                continue
            input_tokens = self.validate_payload(
                model,
                msgs,
                tools=tools,
                temperature=temperature,
                max_tokens=max_tokens,
                presence_penalty=presence_penalty,
                allow_private=allow_private,
            )
            for _ in range(len(self.keys(prov)) or 0):
                k = self.pick(prov)
                if not k:
                    break
                if before_request:
                    before_request(prov, model, input_tokens, max_tokens)
                try:
                    body = {"model": model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens}
                    if tools:
                        body["tools"] = tools
                    if presence_penalty is not None:
                        body["presence_penalty"] = presence_penalty
                    request_timeout = min(self.cfg["providers"][prov].get("timeout", timeout), timeout)
                    r = self._post(self.cfg["providers"][prov]["base_url"], k["key"], body, request_timeout)
                    message = r["choices"][0]["message"]
                    txt = message.get("content") or ""
                    calls = message.get("tool_calls") or []
                    if not txt and not calls and not allow_empty_response:
                        raise ValueError("empty")
                    self._ok(k)
                    return {"text": txt, "tool_calls": calls, "usage": r.get("usage", {}),
                            "provider": prov, "model": model, "key": k["id"], "task": task, "secs": round(self.clock() - t0, 2)}
                except urllib.error.HTTPError as e:
                    error_text = e.read().decode("utf-8", "ignore")[:300] if hasattr(e, "read") else ""
                    if e.code == 400 and _CONTEXT_OVERFLOW.search(error_text):
                        tried.append(f"{k['id']}:context-overflow")
                        break
                    tried.append(f"{k['id']}:{e.code}")
                    if e.code in (400, 404):  # wrong model name or request: blame (provider, model), not the key
                        self.st[f"bad/{prov}/{model}"] = {"until": self.clock() + 600}; self._save(); tried.append(f"{prov}/{model}:bad-model"); break
                    self._fail(k, e.code, error_text, e.headers)
                except Exception as e:
                    if isinstance(e, json.JSONDecodeError):
                        error = "invalid-json"
                    elif isinstance(e, ValueError) and str(e) == "empty":
                        error = "empty-response"
                    else:
                        error = type(e).__name__
                    tried.append(f"{k['id']}:{error}")
                    self._fail(k, 0, "", None)
        if local:
            return {"text": local(prompt), "provider": "local", "model": "local", "key": "-", "task": task}
        raise PoolError("no provider answered; tried " + ", ".join(tried or ["nothing (no usable keys)"]))

    def status(self):
        now, rows = self.clock(), []
        for prov in self.cfg["providers"]:
            for k in self.keys(prov):
                s = self._s(k["id"])
                state = "dead (auth)" if s["dead"] else (f"cooling {int(s['until'] - now)}s" if s["until"] > now else "ready")
                rows.append({"key": k["id"], "mask": k["key"][:3] + "…" + k["key"][-2:], "state": state, "ok": s["ok"], "fail": s["fail"]})
        return rows

    def reset(self, kid=None):
        for k, s in self.st.items():
            if kid in (None, k) and "dead" in s:
                s.update(dead=False, until=0)
        self._save()
