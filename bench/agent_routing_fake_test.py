"""End-to-end hybrid handoff and resume using loopback-only fake servers."""
import http.server
import json
import pathlib
import sys
import tempfile
import threading
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sim.agent.budget import CloudBudget
from sim.agent.checkpoints import CheckpointManager
from sim.agent.loop import AgentLoop
from sim.agent.modelio import ModelIO
from sim.agent.permissions import Permissions
from sim.agent.routing import RoutedModel, load_routing_config
from sim.agent.session import SessionStore
from sim.agent.tools import AgentTools
from sim import pool


class LocalHandler(http.server.BaseHTTPRequestHandler):
    calls = 0
    requests = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).calls += 1
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(request)
        if type(self).calls == 1:
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "write-once",
                    "type": "function",
                    "function": {
                        "name": "write_file",
                        "arguments": json.dumps({"path": "created.txt", "content": "created once\n"}),
                    },
                }],
            }
            self._json(200, {"choices": [{"message": message}], "usage": {
                "prompt_tokens": 20, "completion_tokens": 5,
            }})
        else:
            self._json(400, {"error": {
                "type": "exceed_context_size_error",
                "message": "request (5000 tokens) exceeds the available context size (4096 tokens)",
            }})

    def _json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class CloudHandler(http.server.BaseHTTPRequestHandler):
    calls = 0
    requests = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        type(self).calls += 1
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).requests.append(request)
        if type(self).calls == 1:
            self._json(500, {"error": "temporary fake-provider failure"})
        else:
            self._json(200, {
                "choices": [{"message": {"role": "assistant", "content": "Finished after resume."}}],
                "usage": {"prompt_tokens": 40, "completion_tokens": 7},
            })

    def _json(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


local_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler)
cloud_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), CloudHandler)
threads = [
    threading.Thread(target=local_server.serve_forever, daemon=True),
    threading.Thread(target=cloud_server.serve_forever, daemon=True),
]
for thread in threads:
    thread.start()

try:
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        sim_dir = root / ".sim"
        sim_dir.mkdir()
        settings = {
            "version": 1,
            "cloud_enabled": True,
            "default_route": "hybrid",
            "providers": {"fake-cloud": {"allow_code": True}},
            "agent_candidates": [{
                "provider": "fake-cloud",
                "model": "tool-model",
                "supports_tool_calls": True,
            }],
            "budgets": {
                "per_task": {"requests": 4, "tokens": 50000},
                "per_day": {"requests": 8, "tokens": 100000},
            },
            "escalation": {"same_action_repeats": None, "failed_tool_errors": None},
            "handoff_history": "compact",
        }
        (sim_dir / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
        session = SessionStore(root)
        tools = AgentTools(root, CheckpointManager(root, session.session_id))
        local_model = ModelIO(
            "qwen3:8b",
            base_url=f"http://127.0.0.1:{local_server.server_port}/v1",
        )
        fake_pool_config = {
            "providers": {
                "fake-cloud": {
                    "base_url": f"http://127.0.0.1:{cloud_server.server_port}/v1",
                    "rpm": None,
                    "timeout": 10,
                    "code_ok": True,
                    "keys": ["fake-key"],
                },
            },
            "tasks": {"fast": [{"provider": "fake-cloud", "model": "tool-model"}]},
        }
        clock = [1000.0]
        pool_state = root / "fake-pool-state.json"
        real_pool = pool.Pool

        def cloud_pool_factory(*args, **kwargs):
            if not args and not kwargs:
                return real_pool(fake_pool_config, pool_state, clock=lambda: clock[0])
            return real_pool(*args, **kwargs)

        def make_cloud_model():
            with mock.patch("sim.agent.modelio.pool.Pool", side_effect=cloud_pool_factory):
                model = ModelIO("pool", allow_cloud=True, repo_root=root)
            model.request_guard = CloudBudget(root, session.session_id, settings["budgets"])
            return model

        cloud_model = make_cloud_model()
        routed = RoutedModel(
            local_model,
            cloud_model,
            "hybrid",
            load_routing_config(root),
            session=session,
            tools=tools,
        )
        first = AgentLoop(
            routed,
            tools,
            Permissions(yes=True),
            session=session,
            max_steps=5,
        ).run("Create created.txt, then finish the task.")
        assert first["stop_reason"] == "model_error"
        assert first["model_error_cause"] == "cloud_provider_error"
        assert routed.active_route == "cloud"
        assert LocalHandler.calls == 2 and CloudHandler.calls == 1
        assert (root / "created.txt").read_text(encoding="utf-8") == "created once\n"
        saved_state = session.load_route_state()
        assert saved_state["active_route"] == "cloud"

        clock[0] += 31
        resumed_model = RoutedModel(
            local_model,
            make_cloud_model(),
            "hybrid",
            load_routing_config(root),
            session=session,
            saved_state=saved_state,
            tools=AgentTools(root),
        )
        resumed = AgentLoop(
            resumed_model,
            AgentTools(root),
            Permissions(yes=True),
            session=session,
            history=session.load(),
            max_steps=5,
        ).run()
        assert resumed["stop_reason"] == "final"
        assert resumed["answer"] == "Finished after resume."
        assert resumed_model.active_route == "cloud"
        assert resumed["local_tokens"] == 0
        assert resumed["cloud_tokens"] == 47
        assert LocalHandler.calls == 2 and CloudHandler.calls == 2
        assert (root / "created.txt").read_text(encoding="utf-8") == "created once\n"
        prior_writes = [
            call for request in CloudHandler.requests[1:]
            for message in request["messages"]
            if message.get("role") == "assistant"
            for call in message.get("tool_calls", [])
            if call.get("function", {}).get("name") == "write_file"
        ]
        assert len(prior_writes) == 1
        state = json.loads((root / "state" / "agent-cloud-budget.json").read_text(encoding="utf-8"))
        assert state["tasks"][session.session_id]["requests"] == 2
        assert state["daily"]["requests"] == 2

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        (root / ".sim").mkdir()
        (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
        session = SessionStore(root)
        local_model = ModelIO(
            "qwen3:8b",
            base_url=f"http://127.0.0.1:{local_server.server_port}/v1",
        )
        dry_pool_state = root / "dry-pool-state.json"

        def dry_pool_factory(*args, **kwargs):
            if not args and not kwargs:
                return real_pool(fake_pool_config, dry_pool_state, clock=lambda: clock[0])
            return real_pool(*args, **kwargs)

        with mock.patch("sim.agent.modelio.pool.Pool", side_effect=dry_pool_factory):
            cloud_model = ModelIO("pool", allow_cloud=True, repo_root=root)
        cloud_model.request_guard = CloudBudget(root, session.session_id, settings["budgets"])
        before_cloud_calls = CloudHandler.calls
        routed = RoutedModel(
            local_model,
            cloud_model,
            "hybrid",
            load_routing_config(root),
            session=session,
            dry_run_cloud=True,
        )
        dry_result = AgentLoop(
            routed,
            AgentTools(root),
            Permissions(yes=True),
            session=session,
            max_steps=2,
        ).run("Trigger a context-limit escalation")
        assert dry_result["stop_reason"] == "model_error"
        assert routed.active_route == "local"
        assert CloudHandler.calls == before_cloud_calls
        assert any(event["reason"] == "cloud_dry_run" for event in routed.events)
        assert not (root / "state" / "agent-cloud-budget.json").exists()
finally:
    local_server.shutdown()
    cloud_server.shutdown()
    local_server.server_close()
    cloud_server.server_close()

print("agent fake-server routing and resume: OK")
