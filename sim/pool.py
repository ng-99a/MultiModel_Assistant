"""Free-API pool: many providers, many keys per provider (also several accounts of one model), task-based routing, key rotation, cooldowns, failover, local fallback.
Keys live only in sim/pool.json (chmod 600, never printed). Config shape: see sim/pool.example.json."""
import datetime, fcntl, json, math, os, pathlib, re, stat, tempfile, threading, time, urllib.request, urllib.error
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
        self.budget_path = self.sp.with_name(self.sp.name + ".budgets.json")
        self.budget_lock_path = self.sp.with_name(self.sp.name + ".budgets.lock")
        self.clock = clock
        self.st = json.loads(self.sp.read_text()) if self.sp.exists() else {}
        self.recent = {}  # key id -> request times (sliding window, memory only)
        self.lock = threading.RLock()
        for provider, settings in self.cfg["providers"].items():
            for flag in ("code_ok", "private_ok"):
                if flag in settings and type(settings[flag]) is not bool:
                    raise PoolError(f"{provider}.{flag} must be a boolean")
            for cap in ("tpm", "rpd", "tpd"):
                value = settings.get(cap)
                if value is not None and (type(value) is not int or value < 1):
                    raise PoolError(f"{provider}.{cap} must be a positive integer or null")
            expires_at = settings.get("expires_at")
            if expires_at is not None and (
                type(expires_at) not in (int, float)
                or not math.isfinite(expires_at)
                or expires_at <= 0
            ):
                raise PoolError(f"{provider}.expires_at must be a positive timestamp or null")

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
        expires_at = self.cfg["providers"][k["id"].split("/", 1)[0]].get("expires_at")
        if expires_at is not None and (type(expires_at) not in (int, float) or now >= expires_at):
            return False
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
        expires_at = self.cfg["providers"][prov].get("expires_at")
        if expires_at is not None and (type(expires_at) not in (int, float) or now >= expires_at):
            return None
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
                         presence_penalty=None, allow_private=False, private_ok=False):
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
        if SECRET.search(normalized):
            raise PoolError(
                "blocked: outgoing payload contains a secret; not sent to any cloud API"
            )
        if PRIVATE.search(normalized) and not (allow_private and private_ok):
            raise PoolError(
                "blocked: outgoing payload looks private (secret, password, audio or speaker data); "
                "provider permission and explicit caller opt-in are both required"
            )
        return max(1, (len(encoded) + 3) // 4)

    def _provider_budget(self, provider, tokens, reserve):
        settings = self.cfg["providers"][provider]
        limits = {name: settings.get(name) for name in ("tpm", "rpd", "tpd")}
        if not any(value is not None for value in limits.values()):
            return
        now = self.clock()
        day = datetime.datetime.fromtimestamp(now, datetime.timezone.utc).date().isoformat()
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        self.budget_lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(self.budget_lock_path, flags, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            lock_info = os.fstat(fd)
            if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_nlink != 1:
                raise PoolError("provider budget lock must be a single-link regular file")
            os.fchmod(fd, 0o600)
            if self.budget_path.is_symlink():
                raise PoolError("provider budget state must not be a symlink")
            if self.budget_path.exists():
                state_info = self.budget_path.stat(follow_symlinks=False)
                if not stat.S_ISREG(state_info.st_mode) or state_info.st_nlink != 1 or state_info.st_size > 10_000_000:
                    raise PoolError("provider budget state must be a single-link regular file under 10 MB")
                state = json.loads(self.budget_path.read_text(encoding="utf-8"))
            else:
                state = {"version": 1, "day": day, "daily": {}, "minute": {}}
            if (
                not isinstance(state, dict)
                or set(state) != {"version", "day", "daily", "minute"}
                or type(state["version"]) is not int
                or state["version"] != 1
                or not isinstance(state["day"], str)
                or not isinstance(state["daily"], dict)
                or not isinstance(state["minute"], dict)
            ):
                raise PoolError("provider budget state has an invalid structure")
            if state["day"] > day:
                raise PoolError("provider budget date moved backwards; refusing requests")
            if state["day"] != day:
                state["day"] = day
                state["daily"] = {}
            daily = state["daily"].setdefault(provider, {"requests": 0, "tokens": 0})
            events = state["minute"].setdefault(provider, [])
            if (
                not isinstance(daily, dict)
                or set(daily) != {"requests", "tokens"}
                or any(type(daily[name]) is not int or daily[name] < 0 for name in ("requests", "tokens"))
                or not isinstance(events, list)
                or any(
                    not isinstance(event, list)
                    or len(event) != 2
                    or type(event[0]) not in (int, float)
                    or type(event[1]) is not int
                    or event[1] < 0
                    for event in events
                )
            ):
                raise PoolError("provider budget counters are invalid")
            events[:] = [event for event in events if now - event[0] < 60]
            if limits["tpm"] is not None and sum(event[1] for event in events) + tokens > limits["tpm"]:
                raise PoolError(f"{provider} token-per-minute cap reached")
            if limits["rpd"] is not None and daily["requests"] + 1 > limits["rpd"]:
                raise PoolError(f"{provider} request-per-day cap reached")
            if limits["tpd"] is not None and daily["tokens"] + tokens > limits["tpd"]:
                raise PoolError(f"{provider} token-per-day cap reached")
            if reserve:
                daily["requests"] += 1
                daily["tokens"] += tokens
                events.append([now, tokens])
                with tempfile.NamedTemporaryFile(
                    "w", encoding="utf-8", dir=self.budget_path.parent, prefix=".pool-budget-", delete=False
                ) as output:
                    temporary = pathlib.Path(output.name)
                    os.chmod(temporary, 0o600)
                    json.dump(state, output, separators=(",", ":"))
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, self.budget_path)
                directory_fd = os.open(self.budget_path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        except PoolError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise PoolError(f"could not check {provider} budget: {type(exc).__name__}") from exc
        finally:
            if "fd" in locals():
                os.close(fd)
            if "temporary" in locals():
                temporary.unlink(missing_ok=True)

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
            provider_settings = self.cfg["providers"][prov]
            if task == "code" and provider_settings.get("code_ok") is not True:
                tried.append(f"{prov}:code-not-authorized")
                continue
            try:
                input_tokens = self.validate_payload(
                    model,
                    msgs,
                    tools=tools,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    presence_penalty=presence_penalty,
                    allow_private=allow_private,
                    private_ok=provider_settings.get("private_ok") is True,
                )
                self._provider_budget(prov, input_tokens + max_tokens, reserve=False)
            except PoolError as e:
                if "secret" in str(e) or "protected path" in str(e):
                    raise
                tried.append(f"{prov}:{str(e)}")
                continue
            for _ in range(len(self.keys(prov)) or 0):
                k = self.pick(prov)
                if not k:
                    break
                if before_request:
                    before_request(prov, model, input_tokens, max_tokens)
                try:
                    self._provider_budget(prov, input_tokens + max_tokens, reserve=True)
                except PoolError as e:
                    tried.append(f"{prov}:{str(e)}")
                    break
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
                expires_at = self.cfg["providers"][prov].get("expires_at")
                state = (
                    "expired" if expires_at is not None and now >= expires_at else
                    "dead (auth)" if s["dead"] else
                    f"cooling {int(s['until'] - now)}s" if s["until"] > now else
                    "ready"
                )
                rows.append({"key": k["id"], "mask": k["key"][:3] + "…" + k["key"][-2:], "state": state, "ok": s["ok"], "fail": s["fail"]})
        return rows

    def reset(self, kid=None):
        for k, s in self.st.items():
            if kid in (None, k) and "dead" in s:
                s.update(dead=False, until=0)
        self._save()
