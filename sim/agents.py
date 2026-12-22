import json, pathlib, sys, time
from models import chat
from route import route, pick
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bench"))
from common import J, extract
from prompts import POLICY

AGENTS = {
 "files":    "You find files and tidy file trees. Reply with a JSON manifest of moves only ({\"moves\":[{\"src\",\"dst\"}]}); never delete; archive instead.",
 "code":     "You write the smallest correct code change: no extras, no comments, no new files unless required. Return only code or a unified diff.",
 "toolcall": POLICY,
 "research": "You research with checkable sources. Quote the passage that supports each claim; say unverified when you cannot.",
 "judge":    "You review a result against its task. Quote any flaw exactly. JSON only: {\"verdict\":\"ok|flaw\",\"quote\":\"...\"}",
 "answer":   "Answer the question briefly and exactly.",
}
PLAN = ("Plan the task with as few steps as possible: ONE step unless it has clearly different parts. Agents: code (any code, tests included), "
        "files (find or tidy files), research (sourced facts), toolcall (only to run real tools: read, write, search, run, ssh), answer (plain questions). "
        'Reply with JSON only: {"steps":[{"agent":"...","task":"..."}]}')
JOURNAL = pathlib.Path(__file__).parent / "journal.jsonl"

def log(**e):
    with JOURNAL.open("a") as f:
        f.write(json.dumps({"t": time.strftime("%F %T"), **e}, ensure_ascii=False) + "\n")

def orchestrate(task, approve=False, planner="qwen3:8b"):
    lane, rt = route(task)
    log(event="route", task=task, lane=lane, route=rt)
    if lane == "heavy" and not approve:
        return dict(lane=lane, route=rt, status="needs approval (heavy lane); nothing was run")
    d = None if lane == "quick" else J(chat(planner, f"{PLAN}\n\nTask: {task}"))
    steps = [s for s in (d or {}).get("steps", []) if s.get("agent") in AGENTS and s["agent"] != "judge"][:3] or [{"agent": "answer", "task": task}]
    out, results = "", []
    for s in steps:
        m = pick(s["agent"], rt)
        if s["agent"] == "code":
            import system
            c = system.code(f"ORIGINAL TASK (keep every name and requirement in it): {task}\nYOUR STEP: {s['task']}", ladder=[m])
            out = c["code"]
            results.append(dict(agent="code", model=m, output=out, verified=c["verified"]))
            log(event="step", agent="code", model=m, task=s["task"], output=out[:2000], verified=c["verified"])
            continue
        r = chat(m, f"ORIGINAL TASK (keep every name and requirement in it): {task}\nYOUR STEP: {s['task']}" + (f"\n\nPrevious output:\n{out}" if out else ""), system=AGENTS[s["agent"]])
        out = extract(r)
        results.append(dict(agent=s["agent"], model=m, output=out))
        log(event="step", agent=s["agent"], model=m, task=s["task"], output=out[:2000])
    jm = next((m for m in [pick("judge", rt)] if m != results[-1]["model"]), pick("judge", rt))
    verdict = J(chat(jm, f"TASK: {task}\n\nRESULT:\n{out}", system=AGENTS["judge"]))
    log(event="judge", model=jm, verdict=verdict)
    if isinstance(verdict, dict) and verdict.get("verdict") == "flaw":
        last = results[-1]
        fix = extract(chat(last["model"], f"ORIGINAL TASK: {task}\n\nYour previous result:\n{out}\n\nA reviewer found this flaw: {verdict.get('quote')}\nReturn the full corrected result only.", system=AGENTS[last["agent"]]))
        v2 = J(chat(jm, f"TASK: {task}\n\nRESULT:\n{fix}", system=AGENTS["judge"]))
        log(event="retry", output=fix[:2000], verdict=v2)
        if isinstance(v2, dict) and v2.get("verdict") == "ok":
            results.append(dict(agent=last["agent"], model=last["model"], output=fix, note="accepted retry"))
            verdict = v2
    return dict(lane=lane, route=rt, steps=results, judge=verdict)
