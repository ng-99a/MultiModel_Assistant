"""Strict parsing and argument validation for model-proposed agent actions."""
import json
import re
from typing import Any


class ActionParseError(ValueError):
    pass


TOOL_SCHEMAS: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "read_file": ({"path": str}, {"start": int, "limit": int}),
    "glob": ({"pattern": str}, {"limit": int}),
    "grep": ({"pattern": str}, {"path": str, "context": int}),
    "edit_file": ({"path": str, "old_string": str, "new_string": str}, {}),
    "write_file": ({"path": str, "content": str}, {}),
    "move_file": ({"src": str, "dst": str}, {}),
    "bash": ({"command": str}, {"timeout": int, "cwd": str}),
    "git_diff": ({}, {}),
    "git_commit": ({"message": str}, {}),
    "mcp_list": ({"server": str}, {}),
    "mcp_call": ({"server": str, "tool": str, "arguments": dict}, {}),
    "use_skill": ({"name": str}, {}),
    "review_diff": ({}, {}),
    "delete_file": ({"path": str}, {}),
}

_FENCED = re.compile(r"\A\s*```(?:tool|json)\s*\n?(.*?)\n?```\s*\Z", re.S | re.I)
_JSON_OBJECT = re.compile(r"\{")


def _decode_arguments(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ActionParseError(f"tool arguments are not valid JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise ActionParseError("tool arguments must be a JSON object")
    return value


def _validate_action(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) - {"name", "args", "id"}:
        raise ActionParseError("tool call must contain name and args only")
    name = value.get("name")
    args = _decode_arguments(value.get("args"))
    schema = TOOL_SCHEMAS.get(name) if isinstance(name, str) else None
    if schema is None:
        raise ActionParseError(f"unknown tool: {name}")
    required, optional = schema
    missing = required.keys() - args.keys()
    unexpected = args.keys() - required.keys() - optional.keys()
    if missing:
        raise ActionParseError(f"{name} missing required argument: {sorted(missing)[0]}")
    if unexpected:
        raise ActionParseError(f"{name} got unexpected argument: {sorted(unexpected)[0]}")
    for key, expected in (required | optional).items():
        if key in args and (not isinstance(args[key], expected) or expected is int and isinstance(args[key], bool)):
            raise ActionParseError(f"{name}.{key} must be {expected.__name__}")
    call_id = value.get("id")
    return {"name": name, "args": args, "id": call_id if isinstance(call_id, str) else ""}


def _validate_actions(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict) and set(value) == {"actions"}:
        value = value["actions"]
    if isinstance(value, dict):
        value = [value]
    if not isinstance(value, list) or not value:
        raise ActionParseError("expected one tool call")
    if len(value) != 1:
        raise ActionParseError("exactly one tool call is allowed per reply")
    return [_validate_action(value[0])]


def parse_reply(message: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    if not isinstance(message, dict):
        raise ActionParseError("model reply must be an object")
    calls = message.get("tool_calls")
    if calls is not None:
        if not isinstance(calls, list) or len(calls) != 1:
            raise ActionParseError("exactly one structured tool call is allowed per reply")
        call = calls[0]
        if not isinstance(call, dict) or call.get("type", "function") != "function":
            raise ActionParseError("structured tool call has an invalid shape")
        function = call.get("function")
        if not isinstance(function, dict) or set(function) != {"name", "arguments"}:
            raise ActionParseError("structured tool call needs function name and arguments")
        action = _validate_action(
            {"name": function["name"], "args": function["arguments"], "id": call.get("id", "")}
        )
        return [action], None

    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise ActionParseError("reply has neither a tool call nor content")
    text = content.strip()
    fenced = _FENCED.fullmatch(text)
    encoded = fenced.group(1).strip() if fenced else text
    if fenced or encoded.startswith("{"):
        try:
            value = json.loads(encoded)
        except json.JSONDecodeError as exc:
            raise ActionParseError(f"expected valid JSON action: {exc.msg}") from exc
        if isinstance(value, dict) and set(value) == {"final"} and isinstance(value["final"], str) and value["final"].strip():
            return [], value["final"]
        return _validate_actions(value), None
    if _JSON_OBJECT.search(encoded) or "```" in encoded:
        raise ActionParseError("JSON actions must be the entire reply, not embedded in text")
    return [], text