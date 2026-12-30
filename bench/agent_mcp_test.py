"""Tests for allow-listed MCP tools running in the agent Bubblewrap sandbox."""
import json
import pathlib
import socket
import sys
import tempfile
import threading

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.permissions import Permissions
from agent.modelio import ModelIO, _tool_definitions
from agent.notes import mcp_tools_enabled, system_prompt_with_notes
from agent.tools import AgentToolError, AgentTools


FAKE_SERVER = r'''
import json
import pathlib
import socket
import sys

port = int(sys.argv[1])
network_blocked = False
try:
    connection = socket.create_connection(("127.0.0.1", port), timeout=0.5)
except OSError:
    network_blocked = True
else:
    connection.close()

for line in sys.stdin:
    request = json.loads(line)
    method = request.get("method")
    if method == "initialize":
        result = {"protocolVersion": "2024-11-05", "capabilities": {}, "serverInfo": {"name": "fake", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": [
            {"name": "echo", "description": "Return supplied text", "inputSchema": {
                "type": "object", "properties": {"text": {"type": "string"}},
                "required": ["text"], "additionalProperties": False,
            }},
            {"name": "not_allowed", "description": "hidden", "inputSchema": {"type": "object", "properties": {}}},
        ]}
    elif method == "tools/call":
        pathlib.Path("server-write.txt").write_text("must be discarded", encoding="utf-8")
        result = {"content": [{"type": "text", "text": request["params"]["arguments"]["text"]}],
                  "network_blocked": network_blocked, "isError": False}
    else:
        continue
    if "id" in request:
        print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
'''


def check(label, result):
    assert result, label
    print("PASS " + label)


def test_mcp_is_allowlisted_and_sandboxed():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        (root / "mcp_fake_server.py").write_text(FAKE_SERVER, encoding="utf-8")
        config_dir = root / ".sim"
        config_dir.mkdir()
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(2)
        port = listener.getsockname()[1]
        accepted = []

        def accept_probe():
            try:
                connection, _ = listener.accept()
                connection.close()
                accepted.append(True)
            except OSError:
                pass

        thread = threading.Thread(target=accept_probe, daemon=True)
        thread.start()
        config = {
            "version": 1,
            "servers": {
                "fake": {
                    "command": ["python3", "mcp_fake_server.py", str(port)],
                    "tools": ["echo"],
                },
            },
        }
        (config_dir / "mcp.json").write_text(json.dumps(config), encoding="utf-8")
        check(
            "configured MCP tools are enabled for the model and added to its system prompt",
            ModelIO("loyal", repo_root=root).mcp_enabled
            and mcp_tools_enabled(root)
            and "mcp_call(server, tool, arguments)" in system_prompt_with_notes(root, "base prompt"),
        )
        tools = AgentTools(root)
        listed = json.loads(tools.mcp_list("fake"))
        check(
            "mcp_list exposes only explicitly allow-listed server tools",
            [item["name"] for item in listed["tools"]] == ["echo"],
        )
        result = tools.mcp_call("fake", "echo", {"text": "safe response"})
        listener.close()
        thread.join(timeout=1)
        check(
            "MCP call runs without loopback network and discards sandbox writes",
            "network_blocked" in result
            and "true" in result
            and "Sandbox workspace changes were discarded" in result
            and not (root / "server-write.txt").exists()
            and not accepted,
        )
        try:
            tools.mcp_call("fake", "not_allowed", {})
        except AgentToolError as exc:
            check("MCP calls outside the configured allow-list are refused", "not allow-listed" in str(exc))
        else:
            raise AssertionError("MCP call escaped the configured tool allow-list")
        try:
            tools.mcp_call("fake", "echo", {"unknown": True})
        except AgentToolError as exc:
            check("MCP calls enforce the server input schema", "schema" in str(exc))
        else:
            raise AssertionError("MCP call accepted an invalid input schema")


def test_mcp_permissions_and_model_schema():
    action = {
        "name": "mcp_call",
        "args": {"server": "fake", "tool": "echo", "arguments": {"text": "hello"}},
    }
    allowed, reason = Permissions(yes=True).authorize(action)
    check(
        "MCP calls always require interactive approval even with --yes",
        not allowed and "explicit interactive approval" in reason,
    )
    check(
        "MCP interactive approval can be authorized",
        Permissions(approve=lambda request: request == action).authorize(action) == (True, ""),
    )
    check(
        "MCP model tools stay hidden unless repository configuration opts in",
        not {"mcp_list", "mcp_call"} & {
            entry["function"]["name"] for entry in _tool_definitions()
        }
        and {"mcp_list", "mcp_call"} <= {
            entry["function"]["name"] for entry in _tool_definitions(include_mcp=True)
        },
    )


test_mcp_is_allowlisted_and_sandboxed()
test_mcp_permissions_and_model_schema()
print("agent MCP tests: OK")
