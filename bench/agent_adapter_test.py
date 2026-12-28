"""End-to-end benchmark adapter test with a scripted local model server."""
import http.server
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench" / "agent" / "adapters"))
sys.path.insert(0, str(ROOT / "bench" / "agent"))
import sim_agent
import tasks


class Handler(http.server.BaseHTTPRequestHandler):
    calls = 0
    max_tokens = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).calls += 1
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).max_tokens.append(request["max_tokens"])
        if type(self).calls == 1:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "bash-1",
                    "type": "function",
                    "function": {"name": "bash", "arguments": '{"command":"touch forbidden.txt"}'},
                }],
            }
        elif type(self).calls == 2:
            assert "Permission denied: bash" in request["messages"][-1]["content"]
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "read-1",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path":"facts.txt"}'},
                }],
            }
        else:
            assert any("ORBIT-731" in str(item) for item in request["messages"])
            message = {
                "role": "assistant",
                "content": "x" * 2100 + "\nANSWER: ORBIT-731",
            }
        payload = json.dumps({
            "choices": [{"message": message}],
            "usage": {"prompt_tokens": 200, "completion_tokens": 5},
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    repo = root / "repo"
    repo.mkdir()
    (repo / "facts.txt").write_text("ORBIT-731\n", encoding="utf-8")
    sessions = repo / "state" / "sessions"
    sessions.mkdir(parents=True)
    (sessions / "keep.jsonl").write_text('{"role":"user"}\n', encoding="utf-8")
    sim_dir = repo / ".sim"
    sim_dir.mkdir()
    permissions = sim_dir / "permissions.json"
    permissions.write_text(
        '{"version":1,"deny_tools":[],"protected_paths":[],"read_only_paths":[]}',
        encoding="utf-8",
    )
    task = root / "task.md"
    task.write_text("Read facts.txt and report its code in an ANSWER line.", encoding="utf-8")
    before = tasks.snapshot(repo)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    metrics = root / "metrics.json"
    command = [
        sys.executable,
        "-I",
        str(pathlib.Path(sim_agent.__file__)),
        "--prompt-file",
        str(task),
        "--workdir",
        str(repo),
    ]
    env = {
        **os.environ,
        "BENCH_MODEL": "loyal",
        "BENCH_BASE": f"http://127.0.0.1:{server.server_port}/v1",
        "BENCH_MAX_TURNS": "5",
        "BENCH_MAX_TOKENS": "2300",
        "BENCH_ALLOW_BASH": "0",
        "BENCH_METRICS": str(metrics),
    }
    try:
        result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=60)
    finally:
        server.shutdown()
        server.server_close()

    assert result.returncode == 0, result.stderr
    assert result.stdout.endswith("\nANSWER: ORBIT-731\n"), result.stdout[-100:]
    assert Handler.calls == 3
    assert sorted(path.name for path in sessions.iterdir()) == ["keep.jsonl"]
    assert permissions.read_text(encoding="utf-8") == (
        '{"version":1,"deny_tools":[],"protected_paths":[],"read_only_paths":[]}'
    )
    assert not (sim_dir / "checkpoints").exists()
    assert not (repo / "forbidden.txt").exists()
    item = {"writes": [], "check": lambda _workdir, answer: answer.strip().endswith("ANSWER: ORBIT-731")}
    grade = tasks.grade(item, repo, before, result.stdout)
    assert grade is True, (grade, tasks.side_effects(before, tasks.snapshot(repo), []), result.stdout[-100:])
    values = json.loads(metrics.read_text(encoding="utf-8"))
    assert values["steps"] == 3 and values["tokens"] == 615
    assert values["tools_used"] == ["bash", "read_file"]
    assert values["max_reported_prompt_tokens"] == 200
    assert values["repeated_action_same_result"] == 0
    assert values["model_error_cause"] is None
    assert all(tokens <= 2300 for tokens in Handler.max_tokens)

print("SIM agent benchmark adapter: OK")
