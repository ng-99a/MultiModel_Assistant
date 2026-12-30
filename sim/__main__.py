"""python3 sim chat "task" | find DIR "question" | tidy DIR "instruction" [--yes] | undo DIR | code "task" | run "task" [--yes] | pool status|models PROVIDER|ask|reset | brain "task"|plan|calibrate|board"""
import json, os, pathlib, sys
import system, tools
a = [x for x in sys.argv[1:] if x != "--yes"]
yes = "--yes" in sys.argv
cmd = a[0] if a else ""
if cmd == "find":
    print(json.dumps(system.locate(tools.scan(a[1]), a[2]), indent=1))
elif cmd == "tidy":
    r = system.tidy(tools.scan(a[1]), a[2], times=tools.mtimes(a[1]))
    print(json.dumps(r, ensure_ascii=False, indent=1))
    if yes and r["moves"]:
        tools.apply_moves(a[1], [(m["src"], m["dst"]) for m in r["moves"]], pathlib.Path(a[1], ".sim_undo.json"))
        print("applied; undo with: python3 sim undo", a[1])
    elif r["moves"]:
        print("dry run; add --yes to apply")
elif cmd == "undo":
    tools.undo(a[1], pathlib.Path(a[1], ".sim_undo.json")); print("undone")
elif cmd == "brain":
    import brain
    brain.main(a[1:])
elif cmd == "chat":
    import chat
    sys.exit(chat.main(a[1:]))
elif cmd == "agent":
    from agent.cli import main
    sys.exit(main(a[1:] + (["--yes"] if yes else [])))
elif cmd == "pool":
    import pool
    if not pool.CFG.exists():
        sys.exit(f"no {pool.CFG.name}: run  cp sim/pool.example.json sim/pool.json && chmod 600 sim/pool.json  then put your keys in it")
    P = pool.Pool()
    if len(a) > 1 and a[1] == "status":
        for pv in P.cfg["providers"]:
            if not P.keys(pv): print(f"{pv:<22} no key set")
        for r in P.status(): print(f"{r['key']:<22} {r['mask']:<9} {r['state']:<14} ok={r['ok']} fail={r['fail']}")
    elif len(a) > 2 and a[1] == "models":
        import urllib.request
        k = P.keys(a[2])[0]
        rq = urllib.request.Request(P.cfg["providers"][a[2]]["base_url"].rstrip("/") + "/models", headers={"Authorization": "Bearer " + k["key"], "User-Agent": "sim-pool/1"})
        print("\n".join(sorted(m["id"] for m in json.load(urllib.request.urlopen(rq, timeout=30))["data"])))
    elif len(a) > 2 and a[1] == "kaggle":
        import subprocess
        sys.exit(subprocess.run([sys.executable, str(pathlib.Path(__file__).parent / "kaggle_host.py"), *a[2:]]).returncode)
    elif len(a) > 1 and a[1] == "host":
        import math, time, urllib.request, re as _re
        cfgp = pool.CFG
        d = json.loads(cfgp.read_text())
        sub = a[2] if len(a) > 2 else ""
        if sub == "add" and len(a) >= 5:
            name, url, key = a[3], a[4].rstrip("/"), a[5] if len(a) > 5 else "none"
            if not _re.fullmatch(r"[\w-]+", name) or not url.startswith(("http://", "https://")):
                sys.exit("name must be letters/digits/-/_ and url must start with http(s)://")
            if not url.endswith("/v1"): url += "/v1"
            rq = urllib.request.Request(url + "/models", headers={"Authorization": "Bearer " + key, "User-Agent": "sim-pool/1"})
            try:
                ids = sorted(m["id"] for m in json.load(urllib.request.urlopen(rq, timeout=30))["data"])
            except Exception as e:
                sys.exit(f"could not reach {url}/models ({type(e).__name__}); is the host running and is the token right?")
            model = a[a.index("--model") + 1] if "--model" in a else ids[0]
            tasks = a[a.index("--tasks") + 1].split(",") if "--tasks" in a else ["code", "reason", "long"]
            expires_at = None
            if "--expires-at" in a:
                try:
                    expires_at = float(a[a.index("--expires-at") + 1])
                except ValueError:
                    sys.exit("--expires-at must be a positive Unix timestamp")
                if not math.isfinite(expires_at) or expires_at <= time.time():
                    sys.exit("--expires-at must be a future Unix timestamp")
            elif "--hours" in a:
                try:
                    hours = float(a[a.index("--hours") + 1])
                except ValueError:
                    sys.exit("--hours must be a finite positive number")
                if not math.isfinite(hours) or hours <= 0:
                    sys.exit("--hours must be a finite positive number")
                expires_at = time.time() + hours * 3600
            d["providers"][name] = {
                "base_url": url,
                "rpm": 30,
                "timeout": 240,
                "ephemeral": True,
                "code_ok": "code" in tasks,
                "private_ok": False,
                "expires_at": expires_at,
                "keys": [{"key": key, "label": "host"}],
            }
            for t in tasks:
                d["tasks"].setdefault(t, [])
                d["tasks"][t] = [c for c in d["tasks"][t] if c.get("provider") != name]
                d["tasks"][t].insert(0, {"provider": name, "model": model})
            d["catalog"] = [c for c in d.get("catalog", []) if c.get("provider") != name] + [{"provider": name, "model": model}]
            cfgp.write_text(json.dumps(d, indent=1)); os.chmod(cfgp, 0o600)
            print(f"added host {name}: model {model}, first choice for {', '.join(tasks)}; models there: {', '.join(ids)}")
        elif sub == "remove" and len(a) > 3:
            d["providers"].pop(a[3], None); d["catalog"] = [c for c in d.get("catalog", []) if c.get("provider") != a[3]]
            for t in d["tasks"]: d["tasks"][t] = [c for c in d["tasks"][t] if c.get("provider") != a[3]]
            cfgp.write_text(json.dumps(d, indent=1)); print("removed", a[3])
        elif sub == "list":
            for n, v in d["providers"].items():
                if v.get("ephemeral"):
                    expiry = v.get("expires_at")
                    print(n, v["base_url"], "expires_at=" + str(expiry) if expiry is not None else "no expiry configured")
        else:
            print("pool host add NAME URL [TOKEN] [--model M] [--tasks code,reason] [--hours N|--expires-at UNIX] | host remove NAME | host list")
    elif len(a) > 1 and a[1] == "reset":
        P.reset(a[2] if len(a) > 2 else None); print("reset")
    elif len(a) > 2 and a[1] == "ask":
        t = "auto"
        if a[2].startswith("--task="): t, a = a[2][7:], a[:2] + a[3:]
        from models import chat
        r = P.ask(a[2], task=t, local=lambda p: chat("qwen3:8b", p))
        print(f"[{r['provider']}/{r['model']} via {r['key']}, task={r['task']}]\n{r['text']}")
    else:
        print("pool status | pool reset [key] | pool ask [--task=code|reason|long|fast] \"prompt\"")
elif cmd == "code":
    print(system.code(a[1], ladder=["gpt-oss:20b"])["code"])
else:
    from agents import orchestrate
    print(json.dumps(orchestrate(" ".join(a[1:] if cmd == "run" else a), approve=yes), ensure_ascii=False, indent=1))
