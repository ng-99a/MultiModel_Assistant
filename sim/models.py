import json, pathlib, urllib.request
HERE = pathlib.Path(__file__).parent
REG = json.loads((HERE / "models.json").read_text())

def conn(name):
    """(base, token) for a model, or None if it is not reachable (e.g. no Kaggle state file yet)."""
    m = REG[name]
    if "state" in m:
        p = HERE / m["state"]
        if not p.exists():
            return None
        s = json.loads(p.read_text())
        return s["base"], s.get("token")
    return m["base"], None

def chat(name, prompt, system=None, max_tokens=3000):
    if name.startswith("pool"):  # "pool" or "pool:code": free-API pool with key rotation, local qwen3:8b if every key is down
        import pool
        t = name.split(":", 1)[1] if ":" in name else "auto"
        return pool.Pool().ask(prompt, task=t, system=system, max_tokens=max_tokens, local=lambda p: chat("qwen3:8b", p, system, max_tokens))["text"]
    base, tok = conn(name)
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt + (" /no_think" if REG[name].get("nothink") else "")}]
    req = urllib.request.Request(base + "/chat/completions", json.dumps({"model": name, "messages": msgs, "temperature": 0, "max_tokens": max_tokens, **({"reasoning_effort": REG[name]["effort"]} if "effort" in REG[name] else {"reasoning_effort": "none"} if REG[name].get("nothink") else {})}).encode(),
                                 {"Content-Type": "application/json", **({"Authorization": f"Bearer {tok}"} if tok else {})})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["choices"][0]["message"]["content"]
