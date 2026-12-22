"""Teacher distillation data (runs on gpu-host-b inside SIM). Step 1 specs, step 2 independent solutions, keep tasks where solutions agree.
python gen.py N_TASKS  -> data/sft.jsonl"""
import os, pathlib
os.environ.setdefault("HF_HOME", str(pathlib.Path(__file__).resolve().parent / "hf"))
import json, random, re, subprocess, sys, pathlib
import os

N = int(os.environ.get("N", sys.argv[1] if len(sys.argv) > 1 else 400))
D = pathlib.Path(os.environ.get("OUT", "data")); D.mkdir(exist_ok=True)
if os.environ.get("BACKEND") == "ollama":  # laptop pipeline check only
    import urllib.request
    def gen(prompts, n=1, temp=0.8, mt=3000):
        def one(p):
            body = json.dumps({"model": "gpt-oss:20b", "messages": [{"role": "user", "content": p}], "temperature": temp, "max_tokens": mt, "reasoning_effort": "low"}).encode()
            with urllib.request.urlopen(urllib.request.Request("http://localhost:11434/v1/chat/completions", body, {"Content-Type": "application/json"}), timeout=900) as r:
                return json.load(r)["choices"][0]["message"]["content"]
        return [[one(p) for _ in range(n)] for p in prompts]
else:
    from vllm import LLM, SamplingParams
    llm = LLM("openai/gpt-oss-20b", max_model_len=8192, gpu_memory_utilization=float(os.environ.get("GMU", 0.85)))
    tok = llm.get_tokenizer()
    def gen(prompts, n=1, temp=0.8, mt=3000):
        msgs = [tok.apply_chat_template([{"role": "user", "content": p}], tokenize=False, add_generation_prompt=True, reasoning_effort="low") for p in prompts]
        out = llm.generate(msgs, SamplingParams(temperature=temp, max_tokens=mt, n=n))
        return [[c.text.split("assistantfinal")[-1] if "assistantfinal" in c.text else c.text for c in o.outputs] for o in out]

AREAS = ["strings", "lists", "dicts", "recursion", "dynamic programming", "graphs", "parsing", "math", "sorting and searching", "intervals", "matrices", "bit tricks", "state machines", "text formatting", "scheduling", "caching", "tokenizing", "date arithmetic on plain ints", "stack and queue", "greedy"]
rng = random.Random(int(os.environ.get("SEED", 1)))
ask = [f"Invent 4 distinct Python function tasks about {rng.choice(AREAS)}, difficulty {rng.randint(1, 10)} on a 1-10 scale. For each task write one ```python block with exactly four assignments and nothing else:\n"
       'NAME = "snake_case"\nSIG = "name(a, b)"\nSPEC = "one or two exact sentences"\nCASES = [[arg1, arg2], ...]  # 6 to 8 lists of INPUT arguments only (never the expected output), one list per call, Python literals' for _ in range(N // 4)]
import ast
def parse_block(b):
    d = {}
    for node in ast.parse(b).body:
        d[node.targets[0].id] = ast.literal_eval(node.value)
    return {"name": d["NAME"], "sig": d["SIG"], "spec": d["SPEC"], "cases": d["CASES"]}
specs = []
for r in gen(ask, temp=1.0):
    for b in re.findall(r"```(?:python)?\s*(.*?)```", r[0], re.S):
        try:
            s_ = parse_block(b)
            if isinstance(s_["cases"], list) and len(s_["cases"]) >= 4 and all(isinstance(c, list) for c in s_["cases"]):
                specs.append(s_)
        except Exception:
            pass
seen, uniq = set(), []
for s in specs:
    if s["name"] not in seen:
        seen.add(s["name"]); uniq.append(s)
specs = uniq
held = set(pathlib.Path("bench_names.txt").read_text().split()) if pathlib.Path("bench_names.txt").exists() else set()
specs = [s_ for s_ in specs if s_["name"] not in held]  # never train on a held-out bench task name
print("specs", len(specs), flush=True)

PROMPT = "Write one Python function `{sig}`. {spec}\nMinimal code: no printing, no comments, no extra helpers or imports unless needed. Return only the code."
RUN = 'import json,sys\nd=json.load(sys.stdin); ns={}\nexec(d["code"],ns); f=ns[d["name"]]; out=[]\nfor a in d["cases"]:\n    try: out.append(["ok",f(*a)])\n    except Exception: out.append(["err"])\nprint(json.dumps(out))'
def run(code, name, cases):
    try:
        p = subprocess.run([sys.executable, "-I", "-c", RUN], input=json.dumps({"code": code, "name": name, "cases": cases}), capture_output=True, text=True, timeout=10)
        return json.loads(p.stdout)
    except Exception:
        return None

sols = gen([PROMPT.format(**s) for s in specs], n=4, temp=0.7)
rows = []
for s, cs in zip(specs, sols):
    cands = []
    for c in cs:
        m = re.search(r"```(?:python)?\s*(.*?)```", c, re.S)
        code = (m.group(1) if m else c).strip()
        r = run(code, s["name"], s["cases"])
        if os.environ.get("DEBUG") and not (r and not all(x == ["err"] for x in r)) and not globals().get("_shown", 0) > 6:
            globals()["_shown"] = globals().get("_shown", 0) + 1
            print("FAILCASE", s["name"], s["sig"], "run->", str(r)[:120], "CODE:", code[:300].replace("\n", " | "), flush=True)
        if r and not all(x == ["err"] for x in r):
            cands.append((code, json.dumps(r, sort_keys=True)))
    if os.environ.get("DEBUG"):
        print(s["name"], s["cases"][:2], "cands", len(cands), "distinct", len({k for _, k in cands}), "raw", [len(c) for c in cs], flush=True)
    votes = {}
    for code, key in cands:
        votes.setdefault(key, []).append(code)
    if votes:
        best = max(votes.values(), key=len)
        if len(best) >= 3:  # at least 3 of 4 independent solutions agree on every case
            rows.append({"prompt": PROMPT.format(**s), "completion": "```python\n" + min(best, key=len) + "\n```"})
print("kept", len(rows), "of", len(specs), flush=True)
(D / "sft.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
