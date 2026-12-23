"""Single-shot baseline: one chat-completion call per question, no tools.
Env: BENCH_MODEL (required), BENCH_BASE (default http://localhost:11434/v1, Ollama), BENCH_KEY (optional)."""
import argparse, json, os, pathlib, sys, urllib.request

p = argparse.ArgumentParser()
p.add_argument("--prompt-file", required=True)
p.add_argument("--workdir", required=True)  # unused here; kept so the same template works for tool agents
a = p.parse_args()
model = os.environ.get("BENCH_MODEL")
if not model:
    sys.exit("set BENCH_MODEL, e.g. BENCH_MODEL=qwen3:8b")
base = os.environ.get("BENCH_BASE", "http://localhost:11434/v1").rstrip("/")
prompt = pathlib.Path(a.prompt_file).read_text(encoding="utf-8")
body = json.dumps({"model": model, "messages": [{"role": "user", "content": prompt}],
                   "temperature": 0, "max_tokens": 4000}).encode()
headers = {"Content-Type": "application/json"}
if os.environ.get("BENCH_KEY"):
    headers["Authorization"] = "Bearer " + os.environ["BENCH_KEY"]
req = urllib.request.Request(base + "/chat/completions", body, headers)
with urllib.request.urlopen(req, timeout=600) as r:
    print(json.load(r)["choices"][0]["message"]["content"])
