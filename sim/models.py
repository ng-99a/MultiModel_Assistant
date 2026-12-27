import json, pathlib, urllib.request
from urllib.parse import urlsplit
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
    no_think_suffix = REG[name].get("nothink") and REG[name].get("api") != "ollama"
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt + (" /no_think" if no_think_suffix else "")}]
    if REG[name].get("api") == "ollama":
        result = ollama_chat(name, msgs, max_tokens=max_tokens)
        return result["message"].get("content") or ""
    body = {"model": name, "messages": msgs, "temperature": REG[name].get("temperature", 0), "max_tokens": max_tokens}
    if "presence_penalty" in REG[name]:
        body["presence_penalty"] = REG[name]["presence_penalty"]
    if "effort" in REG[name]:
        body["reasoning_effort"] = REG[name]["effort"]
    elif REG[name].get("nothink"):
        body["reasoning_effort"] = "none"
    req = urllib.request.Request(base + "/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **({"Authorization": f"Bearer {tok}"} if tok else {})})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.load(r)["choices"][0]["message"]["content"]


def ollama_chat(name, messages, max_tokens=3000, timeout=120, tools=None, base_url=None):
    entry = REG[name]
    if entry.get("api") != "ollama":
        raise ValueError(f"{name} is not configured for Ollama's native API")
    base = base_url or conn(name)[0]
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("invalid Ollama base URL")
    body = {
        "model": name,
        "messages": list(messages),
        "stream": False,
        "options": {
            "temperature": entry.get("temperature", 0),
            "num_predict": max_tokens,
        },
    }
    if entry.get("nothink"):
        body["think"] = False
    if "presence_penalty" in entry:
        body["options"]["presence_penalty"] = entry["presence_penalty"]
    if tools:
        body["tools"] = tools
    req = urllib.request.Request(
        f"{parsed.scheme}://{parsed.netloc}/api/chat",
        json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as response:
        result = json.load(response)
    raw_message = result.get("message")
    if not isinstance(raw_message, dict):
        raise ValueError("Ollama returned an invalid message")
    message = {"role": "assistant", "content": raw_message.get("content") or None}
    raw_calls = raw_message.get("tool_calls") or []
    if not isinstance(raw_calls, list):
        raise ValueError("Ollama returned invalid tool calls")
    if raw_calls:
        calls = []
        for call in raw_calls:
            function = call.get("function") if isinstance(call, dict) else None
            if not isinstance(function, dict) or not isinstance(function.get("name"), str):
                raise ValueError("Ollama returned an invalid tool call")
            normalized = {
                "type": "function",
                "function": {
                    "name": function["name"],
                    "arguments": function.get("arguments"),
                },
            }
            if isinstance(call.get("id"), str):
                normalized["id"] = call["id"]
            calls.append(normalized)
        message["tool_calls"] = calls
    usage = {
        "prompt_tokens": result.get("prompt_eval_count", 0),
        "completion_tokens": result.get("eval_count", 0),
    }
    return {"message": message, "usage": usage, "model": result.get("model", name)}
