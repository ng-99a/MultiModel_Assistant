"""One entry point: natural-language task in, the right tool runs, heavy tasks stop for approval."""
import json, pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bench"))
from common import J
from models import chat
from route import route
import system, tools

INTENT = ('Classify the task. Reply JSON only: {"intent":"find|tidy|code|other","dir":"folder path from the task or null","text":"the question or instruction without the folder path"}. '
          "find = locate a file by its content; tidy = reorganise or clean a folder; code = write a function; other = anything else.\n\nTask: ")

def dispatch(task, yes=False):
    lane, rt = route(task)
    if lane == "heavy" and not yes:
        return {"status": "needs approval", "lane": lane, "route": rt}
    d = J(chat(system.SMALL, INTENT + task)) or {}
    it, folder = d.get("intent"), d.get("dir")
    if it == "find" and folder:
        return {"intent": it, **system.locate(tools.scan(folder), d.get("text") or task)}
    if it == "tidy" and folder:
        r = system.tidy(tools.scan(folder), d.get("text") or task, times=tools.mtimes(folder))
        if len(r["moves"]) > 100 and not yes:
            return {"intent": it, "status": "needs approval", "moves": len(r["moves"]), "why": "more than 100 moves; run `sim tidy DIR ... --yes` after reading the dry run"}
        if r["moves"]:
            tools.apply_moves(folder, [(m["src"], m["dst"]) for m in r["moves"]], pathlib.Path(folder, ".sim_undo.json"))
        return {"intent": it, "moves": len(r["moves"]), "model": r["model"]}
    if it == "code":
        return {"intent": it, **system.code(task, ladder=["gpt-oss:20b"])}
    return {"intent": it or "other", "status": "no tool; answer with a model"}
