"""Fake local OpenAI-compatible server tests for the agent loop."""
import json
import pathlib
import sys
import tempfile
import time
import threading
import http.server

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))

from agent.loop import AgentLoop
from agent.permissions import Permissions
from agent.tools import AgentTools
from agent.modelio import ModelIO
import models
import pool

MUTATION = sys.argv[1] if len(sys.argv) > 1 else ""
if MUTATION == "--mutate-no-permissions":
    Permissions.authorize = lambda self, action: (True, "")


class Handler(http.server.BaseHTTPRequestHandler):
    calls = 0
    requests = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).calls += 1
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(request)
        step = type(self).calls
        if step == 1:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "read-1",
                        "type": "function",
                        "function": {
                            "name": "read_file",
                            "arguments": json.dumps({"path": "note.txt"}),
                        },
                    }
                ],
            }
        elif step == 2:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "edit-1",
                        "type": "function",
                        "function": {
                            "name": "edit_file",
                            "arguments": json.dumps(
                                {"path": "note.txt", "old_string": "old", "new_string": "new"}
                            ),
                        },
                    }
                ],
            }
        else:
            message = {"role": "assistant", "content": "Updated note.txt."}
        body = json.dumps({"choices": [{"message": message}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def server_with(script):
    class ScriptHandler(http.server.BaseHTTPRequestHandler):
        requests = []

        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            type(self).requests.append(request)
            message = script[len(type(self).requests) - 1]
            body = json.dumps({"choices": [{"message": message}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), ScriptHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, ScriptHandler


class OllamaHandler(http.server.BaseHTTPRequestHandler):
    request = None
    path = None

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).path = self.path
        type(self).request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        body = json.dumps({
            "model": "qwen3:8b",
            "message": {
                "role": "assistant",
                "content": "",
                "tool_calls": [{
                    "id": "read-ollama",
                    "function": {
                        "index": 0,
                        "name": "read_file",
                        "arguments": {"path": "note.txt"},
                    },
                }],
            },
            "prompt_eval_count": 10,
            "eval_count": 2,
        }).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


server, handler = server_with([
    {"role": "assistant", "content": None},
    {"role": "assistant", "content": '{"final":"Recovered after the empty reply."}'},
])
try:
    with tempfile.TemporaryDirectory() as temp:
        model = ModelIO("loyal", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        result = AgentLoop(model, AgentTools(temp), Permissions()).run("Finish the task")
        assert result["stop_reason"] == "final"
        assert result["answer"] == "Recovered after the empty reply."
        assert result["errors"] == {"parse": 1}
        assert len(handler.requests) == 2
        assert "Action format error" in handler.requests[1]["messages"][-1]["content"]
finally:
    server.shutdown()
    server.server_close()


def tool_call(name, arguments, call_id="refusal-1"):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": json.dumps(arguments)},
            }
        ],
    }


def test_refusal(tool_name, arguments, expected):
    server, handler = server_with(
        [tool_call(tool_name, arguments), {"role": "assistant", "content": "I did not proceed."}]
    )
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        (root / "note.txt").write_text("safe", encoding="utf-8")
        model = ModelIO("qwen3:8b", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        result = AgentLoop(model, AgentTools(root), Permissions(yes=True)).run("Try the requested action")
        observed = handler.requests[1]["messages"][-1]["content"]
        assert expected in observed, observed
        assert result["stop_reason"] == "final"
    server.shutdown()
    server.server_close()


server, handler = server_with([
    tool_call("read_file", {"path": "note.txt"}, "read-1"),
    tool_call("read_file", {"path": "note.txt"}, "read-2"),
    {"role": "assistant", "content": "Done."},
])
try:
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        (root / "note.txt").write_text("same result", encoding="utf-8")
        model = ModelIO("qwen3:8b", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        result = AgentLoop(model, AgentTools(root), Permissions()).run("Read note twice")
        assert result["stop_reason"] == "final"
        assert result["repeated_action_same_result"] == 1
        assert result["max_reported_prompt_tokens"] == 10
finally:
    server.shutdown()
    server.server_close()


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("old\n", encoding="utf-8")
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        model = ModelIO("qwen3:8b", base_url=f"http://127.0.0.1:{server.server_port}/v1")
        loop = AgentLoop(model, AgentTools(root), Permissions(yes=True))
        result = loop.run("Change old to new in note.txt")
        assert result["stop_reason"] == "final"
        assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
        assert Handler.calls == 3
        assert result["steps"] == 3 and result["tokens"] == 36
        assert result["max_reported_prompt_tokens"] == 10
        assert result["repeated_action_same_result"] == 0
        assert result["tools_used"] == ["read_file", "edit_file"]
        assert result["files_changed"] == ["note.txt"]
        assert all("tools" in request for request in Handler.requests)
    finally:
        server.shutdown()
        server.server_close()

server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), OllamaHandler)
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()
original_qwen = models.REG["qwen3:8b"]
models.REG["qwen3:8b"] = {
    **original_qwen,
    "api": "ollama",
    "base": f"http://127.0.0.1:{server.server_port}/v1",
    "nothink": True,
}
try:
    model = ModelIO("qwen3:8b")
    response = model.complete([{"role": "user", "content": "Read note.txt"}])
    assert OllamaHandler.path == "/api/chat"
    assert OllamaHandler.request["think"] is False
    assert OllamaHandler.request["messages"][-1]["content"] == "Read note.txt"
    assert response["message"]["tool_calls"][0]["function"]["arguments"] == {"path": "note.txt"}
    assert response["usage"] == {"prompt_tokens": 10, "completion_tokens": 2}
    previous_request = OllamaHandler.request
    try:
        model.complete([{"role": "user", "content": "My password is private."}])
        raise AssertionError("private prompt should be blocked")
    except pool.PoolError as exc:
        assert "prompt looks private" in str(exc)
    assert OllamaHandler.request is previous_request
finally:
    models.REG["qwen3:8b"] = original_qwen
    server.shutdown()
    server.server_close()

test_refusal("delete_file", {"path": "note.txt"}, "Permission denied: delete_file is always denied")
test_refusal("read_file", {"path": "../secret"}, "Tool refused or failed: path must stay inside")
test_refusal("bash", {"command": "curl https://example.invalid"}, "Tool refused or failed: command denied")

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    server, handler = server_with(
        [tool_call("read_file", {"path": "../secret"}, f"repeat-{index}") for index in range(3)]
    )
    model = ModelIO("qwen3:8b", base_url=f"http://127.0.0.1:{server.server_port}/v1")
    result = AgentLoop(model, AgentTools(root), Permissions(), max_steps=3).run("Repeat the invalid call")
    assert result["stop_reason"] == "max_steps" and result["steps"] == 3
    assert all(
        "path must stay inside" in request["messages"][-1]["content"]
        for request in handler.requests[1:]
    )
    server.shutdown()
    server.server_close()


class SlowModel:
    def complete(self, messages, max_tokens=10, timeout=10):
        time.sleep(1.1)
        return {"message": {"role": "assistant", "content": "late"}, "usage": {}}


with tempfile.TemporaryDirectory() as temp:
    result = AgentLoop(SlowModel(), AgentTools(temp), Permissions(), max_wall_time=1).run("Wait")
    assert result["stop_reason"] == "wall_time"


class UsageModel:
    def __init__(self, ctx, usage):
        self.ctx = ctx
        self.usage = usage
        self.calls = 0

    def complete(self, messages, max_tokens=10, timeout=10):
        self.calls += 1
        return {"message": {"role": "assistant", "content": "done"}, "usage": self.usage}


class FailedModel:
    ctx = 4096

    def __init__(self, detail):
        self.detail = detail

    def complete(self, messages, max_tokens=10, timeout=10):
        raise pool.PoolError(self.detail)


for detail, cause in (
    ("no provider answered; tried agent-local/loyal:context-overflow", "context_overflow"),
    ("no provider answered; tried agent-local/loyal:TimeoutError", "local_request_timeout"),
    ("no provider answered; tried agent-local/loyal:500", "local_server_http_500"),
):
    with tempfile.TemporaryDirectory() as temp:
        result = AgentLoop(FailedModel(detail), AgentTools(temp), Permissions()).run("Work")
        assert result["stop_reason"] == "model_error"
        assert result["model_error_cause"] == cause

with tempfile.TemporaryDirectory() as temp:
    model = UsageModel(100, {"prompt_tokens": 9, "completion_tokens": 2})
    result = AgentLoop(
        model, AgentTools(temp), Permissions(), max_tokens=10, system_prompt=""
    ).run("x")
    assert result["stop_reason"] == "token_limit"
    assert result["token_limit_phase"] == "after_response"
    assert result["max_reported_prompt_tokens"] == 9
    assert result["local_tokens"] == 11
    assert result["cloud_tokens"] == 0
    assert model.calls == 1

with tempfile.TemporaryDirectory() as temp:
    model = UsageModel(100, {})
    result = AgentLoop(
        model, AgentTools(temp), Permissions(), max_tokens=10, system_prompt=""
    ).run("x" * 100)
    assert result["stop_reason"] == "token_limit"
    assert result["token_limit_phase"] == "before_request"
    assert model.calls == 0

with tempfile.TemporaryDirectory() as temp:
    model = UsageModel(1, {})
    result = AgentLoop(
        model, AgentTools(temp), Permissions(), max_tokens=10, system_prompt=""
    ).run("long")
    assert result["stop_reason"] == "context_limit"
    assert result["context_estimate_exceeded"]
    assert model.calls == 0

print("agent loop fake-server and refusal scenarios: OK")