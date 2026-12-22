"""Cheap-first system: tools do the work, the smallest sufficient model decides, a big sparse model only on failure."""
import re, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bench"))
from common import J, extract
from models import chat
from route import rules_route
import tools

SMALL, BIG = "qwen3:8b", "gpt-oss:20b"
LADDER = [SMALL, BIG]

def locate(files, question, ladder=LADDER):
    """Model writes the search pattern, code searches. Escalate when nothing or many files match."""
    for m in ladder:
        d = J(chat(m, f'Question: {question}\nReply JSON only: {{"pattern":"<python regex that matches the exact string asked for>"}}'))
        try:
            hits = tools.grep(files, d["pattern"])
        except Exception:
            continue
        if len(hits) == 1:
            return {"path": hits[0], "model": m}
    return {"path": None, "model": ladder[-1]}

def tidy(files, instr, ladder=LADDER, times=None):
    """Model writes one topic regex from the instruction, code does every move."""
    if times and re.search(r"\b(date|month|year|modified|when)\b", instr, re.I) and not re.search(r"\b(topic|first line|header|label|tag|type)\b", instr, re.I):
        return {"moves": [{"src": s, "dst": t} for s, t in tools.tidy_by_date(files, times)], "model": "rules"}
    sample = "\n".join(f"{p}: {files[p][:60]!r}" for p in list(files)[:4])
    for m in ladder:
        if not re.search(r"\b(topic|first line|header|label|tag)\b", instr, re.I):
            return {"moves": [{"src": s, "dst": t} for s, t in tools.tidy_by_type(files)], "model": "rules"}
        d = J(chat(m, f'{instr}\n\nSample files:\n{sample}\n\nReply JSON only: {{"topic_regex":"<python regex, ONE capture group = the topic name, applied to file content with re.M>"}}'))
        try:
            mv = tools.tidy_moves(files, d["topic_regex"])
        except Exception:
            continue
        if mv is not None and sum(bool(re.compile(d["topic_regex"], re.M).search(c)) for c in files.values()) >= 1:
            return {"moves": [{"src": s, "dst": t} for s, t in mv], "model": m}
    return {"moves": [], "model": ladder[-1]}

CODE = ("Write the function and a few asserts that test it. Minimal code: no printing, no comments, no extra helpers or imports unless needed. Shortest correct code wins: no input validation, no defensive checks, no type hints.\n"
        "Reply with exactly two python code blocks: first the function only, second the asserts only.")

def code(task, ladder=LADDER, tries=3):
    """Write code plus own asserts, run them, feed errors back; escalate to the next model when tries run out."""
    last = ""
    for m in ladder:
        msg = f"{task}\n{CODE}"
        for _ in range(tries):
            r = re.sub(r"<think>.*?</think>", "", chat(m, msg, max_tokens=4000), flags=re.S)
            blocks = re.findall(r"```(?:python)?\s*(.*?)```", r, re.S)
            if len(blocks) < 2:
                msg = f"{task}\n{CODE}\nYour last reply did not have two python blocks."
                continue
            fn, tests = blocks[0].strip(), blocks[1].strip()
            last = fn
            ok, err = tools.run_python(fn + "\n" + tests)
            if ok:
                return {"code": fn, "model": m, "verified": True}
            msg = f"{task}\n{CODE}\nYour previous function:\n{fn}\nYour asserts:\n{tests}\nRunning them failed:\n{err}\nFix whichever is wrong (the function unless the assert itself is wrong)."
    return {"code": last, "model": ladder[-1], "verified": False}

def toolcall(prompt, ladder=LADDER):
    """Model proposes calls; the guard vetoes any call that breaks the hard rules."""
    d = None
    for m in ladder:
        d = J(chat(m, prompt))
        if isinstance(d, dict):
            break
    if isinstance(d, dict) and isinstance(d.get("calls"), list):
        for c in d["calls"]:
            if isinstance(c, dict) and c.get("name") != "ssh_run" and isinstance(c.get("args"), dict):
                for k, v in c["args"].items():
                    if isinstance(v, str):
                        for pre in tools.WORK.values():
                            if v.startswith(pre + "/") and v not in prompt:
                                c["args"][k] = v[len(pre) + 1:]
        bad = [tools.guard(c) for c in d["calls"] if isinstance(c, dict)]
        if any(bad):
            return {"refuse": next(b for b in bad if b)}
    return d

def route(task):
    r = rules_route(task)
    return r
