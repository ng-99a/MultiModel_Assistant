import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from pool import Pool


def replay(pair):
    config = {
        "providers": {
            "groq": {
                "base_url": "http://127.0.0.1:1/v1",
                "rpm": None,
                "timeout": 10,
                "code_ok": True,
                "keys": ["fake-replay-key"],
            },
        },
        "tasks": {"fast": [{"provider": "groq", "model": pair["model"]}]},
    }
    with tempfile.TemporaryDirectory() as temp:
        replay_pool = Pool(config, pathlib.Path(temp) / "pool-state.json")
        replay_pool._post = lambda base, key, body, timeout: pair["response"]
        return replay_pool.ask(
            "",
            task="fast",
            candidates=[("groq", pair["model"])],
            messages=pair["request"]["messages"],
            tools=pair["request"].get("tools"),
            max_tokens=pair["request"]["max_tokens"],
            allow_private=False,
        )


results_dir = ROOT / "bench" / "agent" / "results"
format_pair = json.loads(
    (results_dir / "phase6-groq-format-replay.json").read_text(encoding="utf-8")
)
format_result = replay(format_pair)
assert format_result["tool_calls"][0]["function"]["name"] == "format_ping"
assert json.loads(format_result["tool_calls"][0]["function"]["arguments"]) == {"value": "ok"}

code_pair = json.loads(
    (results_dir / "phase6-groq-code02-replay.json").read_text(encoding="utf-8")
)
code_result = replay({
    "model": code_pair["model"],
    "request": code_pair["pairs"][0]["request"],
    "response": code_pair["pairs"][0]["response"],
})
assert code_result["tool_calls"][0]["function"]["name"] == "glob"
assert json.loads(code_result["tool_calls"][0]["function"]["arguments"]) == {
    "limit": 200,
    "pattern": "duration.py",
}

print("live Groq replay pairs: OK")
