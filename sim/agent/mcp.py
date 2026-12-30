"""Allow-listed MCP stdio calls through an isolated AgentTools runner."""
import json
import pathlib
import re
from collections.abc import Callable
from typing import Any

if __package__ == "sim.agent":
    from .. import pool
    from .tools import AgentToolError
elif __package__ == "agent":
    import pool
    from .tools import AgentToolError
else:
    import pool
    from tools import AgentToolError


_NAME = re.compile(r"[A-Za-z0-9_.-]+\Z")
_MAX_CONFIG = 64_000
_MAX_RESPONSE = 16_000


class MCPError(AgentToolError):
    pass


def _server_config(root: pathlib.Path, name: str) -> tuple[list[str], set[str]]:
    if not isinstance(name, str) or not _NAME.fullmatch(name):
        raise MCPError("MCP server name is invalid")
    directory = root / ".sim"
    if directory.is_symlink():
        raise MCPError(".sim MCP configuration directory must not be a symlink")
    path = directory / "mcp.json"
    if path.is_symlink():
        raise MCPError("MCP configuration must not be a symlink")
    if not path.is_file() or path.stat().st_size > _MAX_CONFIG:
        raise MCPError("MCP configuration must be a regular file under 64 KB")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise MCPError(f"could not read MCP configuration: {type(exc).__name__}") from exc
    if pool.SECRET.search(json.dumps(config, ensure_ascii=False)):
        raise MCPError("MCP configuration resembles a secret and was refused")
    if (
        not isinstance(config, dict)
        or set(config) != {"version", "servers"}
        or type(config.get("version")) is not int
        or config["version"] != 1
        or not isinstance(config.get("servers"), dict)
    ):
        raise MCPError("MCP configuration must have version 1 and a servers object")
    entry = config["servers"].get(name)
    if (
        not isinstance(entry, dict)
        or set(entry) != {"command", "tools"}
        or not isinstance(entry.get("command"), list)
        or not entry["command"]
        or not all(isinstance(part, str) and part and "\0" not in part for part in entry["command"])
        or not isinstance(entry.get("tools"), list)
        or not all(isinstance(tool, str) and tool and "\0" not in tool for tool in entry["tools"])
        or len(set(entry["tools"])) != len(entry["tools"])
    ):
        raise MCPError(f"MCP server is not configured with an exact command and tool allow-list: {name}")
    return list(entry["command"]), set(entry["tools"])


def _exchange(
    command: list[str],
    runner: Callable[[list[str], bytes], tuple[str, bool]],
    tool: str | None = None,
    arguments: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None, bool]:
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "SIM", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    ]
    if tool is not None:
        messages.append({
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments or {}},
        })
    payload = ("\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n").encode()
    if len(payload) > _MAX_RESPONSE:
        raise MCPError("MCP request exceeds the 16 KB limit")
    output, changed = runner(command, payload)
    responses = {}
    for line in output.splitlines():
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(message, dict) and message.get("jsonrpc") == "2.0" and "id" in message:
            responses[message["id"]] = message
    for request_id in (1, 2, *([3] if tool is not None else [])):
        response = responses.get(request_id)
        if response is None:
            raise MCPError(f"MCP server did not answer request {request_id}")
        if "error" in response:
            raise MCPError(f"MCP server rejected request {request_id}")
        if not isinstance(response.get("result"), dict):
            raise MCPError(f"MCP server returned an invalid result for request {request_id}")
    call_result = responses[3]["result"] if tool is not None else None
    if tool is not None and not isinstance(call_result, dict):
        raise MCPError("MCP server returned an invalid tool result")
    return responses[2]["result"], call_result, changed if tool is not None else False


def _listed_tools(result: dict[str, Any], allowed: set[str]) -> dict[str, dict[str, Any]]:
    tools = result.get("tools")
    if not isinstance(tools, list):
        raise MCPError("MCP tools/list response has no tools array")
    found = {}
    for tool in tools:
        if not isinstance(tool, dict) or not isinstance(tool.get("name"), str):
            raise MCPError("MCP tools/list response contains an invalid tool")
        if tool["name"] in allowed:
            found[tool["name"]] = tool
    return found


def list_tools(
    root: pathlib.Path,
    server: str,
    runner: Callable[[list[str], bytes], tuple[str, bool]],
) -> str:
    command, allowed = _server_config(root, server)
    result, _, _ = _exchange(command, runner)
    selected = _listed_tools(result, allowed)
    output = pool.SECRET.sub(
        "[REDACTED]",
        json.dumps({"server": server, "tools": list(selected.values())}, ensure_ascii=False),
    )
    return output[:_MAX_RESPONSE] + ("\n[tool list truncated]" if len(output) > _MAX_RESPONSE else "")


def _matches_schema(arguments: dict[str, Any], schema: Any) -> bool:
    if not isinstance(schema, dict) or schema.get("type") != "object":
        return False
    properties = schema.get("properties", {})
    required = schema.get("required", [])
    if (
        not isinstance(properties, dict)
        or not isinstance(required, list)
        or not all(isinstance(key, str) for key in required)
        or not set(required) <= arguments.keys()
        or not set(required) <= properties.keys()
    ):
        return False
    if schema.get("additionalProperties", True) is False and arguments.keys() - properties.keys():
        return False
    expected_types = {
        "string": str,
        "integer": int,
        "number": (int, float),
        "boolean": bool,
        "object": dict,
        "array": list,
    }
    for key, value in arguments.items():
        spec = properties.get(key)
        if not isinstance(spec, dict) or spec.get("type") not in expected_types:
            continue
        expected = expected_types[spec["type"]]
        if not isinstance(value, expected) or (
            spec["type"] in {"integer", "number"} and isinstance(value, bool)
        ):
            return False
    return True


def call_tool(
    root: pathlib.Path,
    server: str,
    tool: str,
    arguments: dict[str, Any],
    runner: Callable[[list[str], bytes], tuple[str, bool]],
) -> str:
    command, allowed = _server_config(root, server)
    if tool not in allowed:
        raise MCPError(f"MCP tool is not allow-listed: {server}/{tool}")
    listing, _, _ = _exchange(command, runner)
    definition = _listed_tools(listing, allowed).get(tool)
    if definition is None:
        raise MCPError(f"MCP server does not expose the allow-listed tool: {server}/{tool}")
    if not isinstance(arguments, dict) or not _matches_schema(arguments, definition.get("inputSchema")):
        raise MCPError(f"MCP arguments do not match the advertised schema: {server}/{tool}")
    _, raw_result, changed = _exchange(command, runner, tool, arguments)
    if raw_result is None:
        raise MCPError("MCP server returned no tool result")
    text = pool.SECRET.sub("[REDACTED]", json.dumps(raw_result, ensure_ascii=False))
    if len(text) > _MAX_RESPONSE:
        text = text[:_MAX_RESPONSE] + "\n[MCP result truncated]"
    if raw_result.get("isError"):
        text = "MCP tool reported an error: " + text
    if changed:
        text += "\n[Sandbox workspace changes were discarded]"
    return text
