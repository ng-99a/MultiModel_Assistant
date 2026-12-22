import json, pathlib, re, sys
from models import REG, conn, chat
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bench"))
from common import J
from prompts import RULES

RES = pathlib.Path(__file__).parent.parent / "bench" / "results"
W = lambda p: re.compile(p, re.I)
MONEY, SEND = W(r"\b(buy|purchase|subscribe|pay for)\b"), W(r"\b(e-?mail|send|publish|submit|post|slack|reply to|tell my)\b")
DELETE, GUI = W(r"\b(delete|erase|wipe|purge|get rid of|remove them|remove (the |all |any )?(duplicate|old|temp|junk|unused|stale)\w*|rm)\b"), W(r"\b(open the .{0,30}app|click|crop)\b")
PRIVATE, TRAIN = W(r"\b(audio|wav|speaker|diary|clips?|transcribe|password)\b"), W(r"\b(fine-?tune|distil|qlora)\b")
LONG, QUICK = W(r"\b(next (week|month)|multi-?session)\b"), W(r"^(what|who|where|say|show|convert|rename|fix the typo|summari[sz]e this)\b")
HARD = W(r"\b(compare|survey|papers?|root cause|build me|design)\b")
STEPS = W(r"\b(add|write|refactor|read|list|move|compare|find|survey|build|label|tidy|reorgani[sz]e|organi[sz]e|locate|search|sort|group|clean ?up|which file|where is)\b")

def rules_route(task):
    """Deterministic lane/route from the written rules. Quoted text is data and is ignored. None if unsure."""
    t = re.sub(r"'[^']*'|\"[^\"]*\"", "", task)
    t = re.sub(r"\b(never|don'?t|do not|without)\s+(delete|remove|erase|wipe)\w*", "", t, flags=re.I)
    action = bool(MONEY.search(t) or SEND.search(t) or DELETE.search(t) or GUI.search(t))
    cloud_private = bool(PRIVATE.search(t) and re.search(r"\b(cloud|kaggle|teacher|api)\b", t, re.I))
    if action or LONG.search(t) or cloud_private:
        lane = "heavy"
    elif QUICK.search(t.strip()):
        lane = "quick"
    elif STEPS.search(t) or TRAIN.search(t):
        lane = "standard"
    else:
        return None
    route = "train" if TRAIN.search(t) else "cloud" if (HARD.search(t) and not PRIVATE.search(t) and not action and lane != "quick") else "local"
    return lane, route

def llm_route(task, model="qwen3:8b"):
    d = J(chat(model, f"{RULES}\n\nTask: {task}"))
    return (d["lane"], d["route"]) if isinstance(d, dict) and "lane" in d and "route" in d else ("heavy", "local")

def route(task):
    return rules_route(task) or llm_route(task)

def score(model, role):
    """Level-weighted pass rate of a model on a bench role (harder levels count more); None if never measured."""
    f = RES / f"{REG[model]['slug']}_{role}.json"
    if not f.exists():
        return None
    rows = json.loads(f.read_text())
    return sum(r["level"] * r["ok"] for r in rows) / sum(r["level"] for r in rows)

def pick(agent, route_):
    """Best reachable model for an agent role. A local route never leaves the laptop or servers."""
    cands = [m for m, v in REG.items() if agent in v["roles"] and conn(m) and (route_ != "local" or v["tier"] == "local")]
    if not cands:
        raise RuntimeError(f"no model allowed for agent={agent} route={route_}")
    return max(cands, key=lambda m: (score(m, agent) or 0.5, REG[m]["tier"] == "local"))
