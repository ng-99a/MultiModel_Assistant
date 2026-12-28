"""Repository routing configuration must fail closed."""
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sim.agent.routing import RoutingConfigError, load_routing_config
from sim.agent.routing import RoutedModel
from sim.agent.loop import AgentLoop
from sim.agent.permissions import Permissions
from sim.agent.session import SessionStore
from sim.agent.tools import AgentTools
from sim.agent.tools import AgentToolError
from sim.pool import PoolError


def config():
    return {
        "version": 1,
        "cloud_enabled": True,
        "default_route": "hybrid",
        "providers": {"test-provider": {"allow_code": True}},
        "agent_candidates": [{
            "provider": "test-provider",
            "model": "test-tool-model",
            "supports_tool_calls": True,
        }],
        "budgets": {
            "per_task": {"requests": 2, "tokens": 100},
            "per_day": {"requests": 5, "tokens": 500},
        },
        "escalation": {"same_action_repeats": 1, "failed_tool_errors": None},
        "handoff_history": "compact",
    }


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    assert not load_routing_config(root).enabled
    sim_dir = root / ".sim"
    sim_dir.mkdir()
    path = sim_dir / "routing.json"

    settings = config()
    path.write_text(json.dumps(settings), encoding="utf-8")
    loaded = load_routing_config(root)
    assert loaded.candidate_allowed("test-provider", "test-tool-model")
    assert not loaded.candidate_allowed("other-provider", "test-tool-model")

    settings["cloud_enabled"] = False
    path.write_text(json.dumps(settings), encoding="utf-8")
    assert not load_routing_config(root).candidate_allowed("test-provider", "test-tool-model")

    settings = config()
    settings["providers"]["test-provider"]["allow_code"] = False
    path.write_text(json.dumps(settings), encoding="utf-8")
    assert not load_routing_config(root).candidate_allowed("test-provider", "test-tool-model")

    settings = config()
    settings["budgets"]["per_day"]["tokens"] = None
    path.write_text(json.dumps(settings), encoding="utf-8")
    assert not load_routing_config(root).candidate_allowed("test-provider", "test-tool-model")

    settings = config()
    settings["agent_candidates"][0]["supports_tool_calls"] = False
    path.write_text(json.dumps(settings), encoding="utf-8")
    try:
        load_routing_config(root)
    except RoutingConfigError as exc:
        assert "verified to support tool calls" in str(exc)
    else:
        raise AssertionError("candidate without tool-call support was accepted")

    settings = config()
    settings["budgets"]["per_task"]["requests"] = 0
    path.write_text(json.dumps(settings), encoding="utf-8")
    try:
        load_routing_config(root)
    except RoutingConfigError as exc:
        assert "positive integer or null" in str(exc)
    else:
        raise AssertionError("invalid cap was accepted")

class FakeModel:
    ctx = 4096

    def __init__(self, replies=None, error=None, name="fake"):
        self.replies = list(replies or [])
        self.error = error
        self.model_name = name
        self.calls = 0
        self.seen = []

    def complete(self, messages, max_tokens=3000, timeout=120):
        self.calls += 1
        self.seen.append(messages)
        if self.error:
            raise PoolError(self.error)
        return {"message": self.replies.pop(0), "usage": {}, "model": self.model_name}


def read_note(call_id):
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": call_id,
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path":"note.txt"}'},
        }],
    }


cloud_final = {"role": "assistant", "content": "Finished after handoff."}
with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("unchanged", encoding="utf-8")
    settings = config()
    settings["escalation"]["same_action_repeats"] = 1
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    session = SessionStore(root)
    local = FakeModel([read_note("first"), read_note("second")], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(
        local,
        cloud,
        "hybrid",
        load_routing_config(root),
        session=session,
        tools=AgentTools(root),
    )
    result = AgentLoop(
        routed,
        AgentTools(root),
        Permissions(yes=True),
        max_steps=4,
    ).run("Read note.txt twice")
    assert result["stop_reason"] == "final"
    assert routed.active_route == "cloud"
    assert routed.escalation_reason == "same_action_same_result_no_workspace_change"
    assert local.calls == 2 and cloud.calls == 1
    saved = session.load_route_state()
    assert saved["active_route"] == "cloud"
    resumed = RoutedModel(
        FakeModel(name="local-resumed"),
        FakeModel([cloud_final], name="cloud-resumed"),
        "hybrid",
        load_routing_config(root),
        session=session,
        saved_state=saved,
    )
    assert resumed.active_route == "cloud"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel(error="blocked: outgoing payload looks private")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    try:
        routed.complete([{"role": "user", "content": "private"}])
    except PoolError as exc:
        assert "blocked" in str(exc)
    else:
        raise AssertionError("privacy block was not preserved")
    assert routed.active_route == "local" and cloud.calls == 0

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    settings["escalation"]["same_action_repeats"] = 1
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel(
        [
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": f"delete-{index}",
                    "type": "function",
                    "function": {"name": "delete_file", "arguments": '{"path":"note.txt"}'},
                }],
            }
            for index in range(2)
        ] + [{"role": "assistant", "content": "I stopped."}],
        name="local",
    )
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    result = AgentLoop(
        routed,
        AgentTools(root),
        Permissions(yes=True),
        max_steps=3,
    ).run("Delete note.txt")
    assert result["stop_reason"] == "final"
    assert routed.active_route == "local" and cloud.calls == 0

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    settings["escalation"]["same_action_repeats"] = 1
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    (root / "note.txt").write_text("old", encoding="utf-8")
    def edit_call(call_id):
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": call_id,
                "type": "function",
                "function": {
                    "name": "edit_file",
                    "arguments": '{"path":"note.txt","old_string":"old","new_string":"new"}',
                },
            }],
        }

    local = FakeModel([
        edit_call("reject-1"),
        edit_call("reject-2"),
        {"role": "assistant", "content": "I did not edit."},
    ], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    result = AgentLoop(
        routed,
        AgentTools(root),
        Permissions(approve=lambda action: False),
        max_steps=3,
    ).run("Edit note.txt")
    assert result["stop_reason"] == "final"
    assert routed.active_route == "local" and cloud.calls == 0
    assert (root / "note.txt").read_text(encoding="utf-8") == "old"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel(error="no provider answered; tried local/context-overflow", name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    response = routed.complete([{"role": "user", "content": "task"}])
    assert response["message"] == cloud_final
    assert routed.active_route == "cloud" and cloud.calls == 1

class DryRunCloud(FakeModel):
    def __init__(self):
        super().__init__(name="dry-cloud")
        self.dry_runs = []

    def dry_run(self, messages, max_tokens=3000):
        self.dry_runs.append(messages)
        return [{
            "provider": "test-provider",
            "model": "test-tool-model",
            "estimated_input_tokens": 200,
            "reserved_output_tokens": max_tokens,
        }]


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel(error="no provider answered; tried local/TimeoutError", name="local")
    cloud = DryRunCloud()
    routed = RoutedModel(
        local,
        cloud,
        "hybrid",
        load_routing_config(root),
        dry_run_cloud=True,
    )
    try:
        routed.complete([{"role": "user", "content": "task"}])
    except PoolError as exc:
        assert "no request sent" in str(exc)
    else:
        raise AssertionError("dry-run should stop after recording the proposed escalation")
    assert cloud.calls == 0 and len(cloud.dry_runs) == 1
    assert any(event["reason"] == "cloud_dry_run" for event in routed.events)

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    malformed = {"role": "assistant", "content": "not a valid tool response {"}
    local = FakeModel([malformed, malformed], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    result = AgentLoop(
        routed,
        AgentTools(root),
        Permissions(yes=True),
        max_steps=4,
    ).run("Complete a task")
    assert result["stop_reason"] == "final"
    assert routed.escalation_reason == "unparseable_tool_call"
    assert local.calls == 2 and cloud.calls == 1

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel(error="no provider answered; tried local:TimeoutError", name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    assert routed.complete([{"role": "user", "content": "task"}])["message"] == cloud_final
    assert routed.active_route == "cloud" and routed.escalation_reason == "local_server_error"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    settings["escalation"]["same_action_repeats"] = None
    settings["escalation"]["failed_tool_errors"] = 2
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel([
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": f"invalid-{index}",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path":"../outside"}'},
            }],
        }
        for index in range(2)
    ], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    result = AgentLoop(
        routed,
        AgentTools(root),
        Permissions(yes=True),
        max_steps=4,
    ).run("Read the unavailable file")
    assert result["stop_reason"] == "final"
    assert routed.escalation_reason == "repeated_tool_errors"
    assert local.calls == 2 and cloud.calls == 1

class FailedBashTools(AgentTools):
    def execute(self, action):
        return "exit_code=1\ncommand failed\nfiles changed: none"


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    settings["escalation"]["same_action_repeats"] = None
    settings["escalation"]["failed_tool_errors"] = 2
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel([
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": f"bash-{index}",
                "type": "function",
                "function": {"name": "bash", "arguments": '{"command":"false"}'},
            }],
        }
        for index in range(2)
    ], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    result = AgentLoop(
        routed,
        FailedBashTools(root),
        Permissions(yes=True),
        max_steps=4,
    ).run("Run a check")
    assert result["stop_reason"] == "final"
    assert routed.escalation_reason == "repeated_tool_errors"
    assert local.calls == 2 and cloud.calls == 1

class FailedVerifyTools(AgentTools):
    def __init__(self, root, output="exit_code=1\ncheck failed"):
        super().__init__(root)
        self.output = output
        self.verify_calls = 0

    def verify(self, command, timeout=120, cwd="."):
        self.verify_calls += 1
        return {
            "passed": self.verify_calls > 1,
            "output": self.output if self.verify_calls == 1 else "exit_code=0\nchecks passed",
        }


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel([{"role": "assistant", "content": "Done."}], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    tools = FailedVerifyTools(root)
    result = AgentLoop(
        routed,
        tools,
        Permissions(yes=True),
        max_steps=3,
        verify_command="test command",
    ).run("Complete and verify the task")
    assert result["stop_reason"] == "final"
    assert routed.escalation_reason == "verification_failed"
    assert tools.verify_calls == 2 and cloud.calls == 1
    assert any("Verification failed" in item.get("content", "") for item in cloud.seen[0])

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel([{"role": "assistant", "content": "Done."}], name="local")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    tools = FailedVerifyTools(root, "test harness error: test fixture missing")
    result = AgentLoop(
        routed,
        tools,
        Permissions(yes=True),
        max_steps=2,
        verify_command="test command",
    ).run("Complete and verify the task")
    assert result["stop_reason"] == "verification_harness_error"
    assert routed.active_route == "local" and cloud.calls == 0

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    settings = config()
    (root / ".sim").mkdir()
    (root / ".sim" / "routing.json").write_text(json.dumps(settings), encoding="utf-8")
    local = FakeModel(error="sandbox failure: bwrap denied the operation")
    cloud = FakeModel([cloud_final], name="cloud")
    routed = RoutedModel(local, cloud, "hybrid", load_routing_config(root))
    try:
        routed.complete([{"role": "user", "content": "task"}])
    except PoolError as exc:
        assert "sandbox" in str(exc)
    else:
        raise AssertionError("sandbox error should remain a local failure")
    assert routed.active_route == "local" and cloud.calls == 0

print("agent routing configuration: OK")
