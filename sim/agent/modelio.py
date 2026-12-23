"""Non-streaming local model adapter backed by SIM's provider pool."""
import pathlib
import tempfile
import weakref
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

if __package__ == "sim.agent":
    from .. import models, pool
else:
    import models
    import pool

from .parse import TOOL_SCHEMAS

TOOL_DESCRIPTIONS = {
    "read_file": "Read a numbered line window from a UTF-8 file inside the repository.",
    "glob": "List sorted repository file paths matching a relative glob.",
    "grep": "Search repository text with ripgrep; results are capped and secrets are redacted.",
    "edit_file": "Replace an exact unique string in an existing file; Python syntax is checked.",
    "write_file": "Create a new file only; existing files are never overwritten.",
    "bash": "Run a command in a Bubblewrap copy with no network; safe file changes are copied back.",
}


class ModelIOError(ValueError):
    pass


def _tool_definitions() -> list[dict[str, Any]]:
    definitions = []
    for name, (required, optional) in TOOL_SCHEMAS.items():
        if name == "delete_file":
            continue
        properties = {
            key: {"type": "integer" if kind is int else "string"}
            for key, kind in (required | optional).items()
        }
        definitions.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": TOOL_DESCRIPTIONS[name],
                    "parameters": {
                        "type": "object",
                        "properties": properties,
                        "required": list(required),
                        "additionalProperties": False,
                    },
                },
            }
        )
    return definitions


class ModelIO:
    def __init__(self, model_name: str, base_url: str | None = None) -> None:
        entry = models.REG.get(model_name)
        if not entry or entry.get("tier") != "local" or "state" in entry or model_name.startswith("pool"):
            raise ModelIOError("agent sessions require a configured local model")
        configured_base, _ = models.conn(model_name)
        self.base_url = (base_url or configured_base).rstrip("/")
        parsed = urlsplit(self.base_url)
        if parsed.scheme not in {"http", "https"} or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ModelIOError("agent model endpoint must be loopback-only")
        self.model_name = model_name
        self.native_tools = bool(entry.get("native_tools", False))
        self.ctx = int(entry.get("ctx", 8192))
        self.nothink = bool(entry.get("nothink", False))
        if self.ctx < 1:
            raise ModelIOError("model context size must be positive")

        state_dir = tempfile.TemporaryDirectory(prefix="sim-agent-pool-")
        self._state_dir = state_dir
        self._state_cleanup = weakref.finalize(self, state_dir.cleanup)
        config = {
            "providers": {
                "agent-local": {
                    "base_url": self.base_url,
                    "rpm": None,
                    "timeout": 120,
                    "keys": [{"key": "sim-local", "label": model_name}],
                }
            },
            "tasks": {"fast": []},
        }
        self.pool = pool.Pool(config, pathlib.Path(state_dir.name) / "pool-state.json")

    def complete(
        self,
        messages: Sequence[dict[str, Any]],
        max_tokens: int = 3000,
        timeout: int = 120,
    ) -> dict[str, Any]:
        conversation = [dict(message) for message in messages]
        if self.nothink:
            for message in reversed(conversation):
                if message.get("role") == "user" and isinstance(message.get("content"), str):
                    if not message["content"].endswith(" /no_think"):
                        message["content"] += " /no_think"
                    break
        result = self.pool.ask(
            "",
            task="fast",
            max_tokens=min(max_tokens, self.ctx),
            timeout=timeout,
            candidates=[("agent-local", self.model_name)],
            messages=conversation,
            tools=_tool_definitions() if self.native_tools else None,
        )
        message = {"role": "assistant", "content": result["text"] or None}
        if result["tool_calls"]:
            message["tool_calls"] = result["tool_calls"]
        return {"message": message, "usage": result["usage"], "model": result["model"]}