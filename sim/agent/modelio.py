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
    "move_file": "Move one regular file to a new path inside the repository; the move is checkpointed and undoable.",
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
        self.api = entry.get("api", "openai") if base_url is None else "openai"
        self.temperature = float(entry.get("temperature", 0))
        self.presence_penalty = entry.get("presence_penalty")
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
        if self.nothink and self.api != "ollama":
            for message in reversed(conversation):
                if message.get("role") == "user" and isinstance(message.get("content"), str):
                    if not message["content"].endswith(" /no_think"):
                        message["content"] += " /no_think"
                    break
        if self.api == "ollama":
            full_prompt = "\n".join(str(message.get("content") or "") for message in conversation)
            if pool.SECRET.search(full_prompt) or pool.PRIVATE.search(full_prompt):
                raise pool.PoolError(
                    "blocked: prompt looks private (secret, password, audio or speaker data); not sent to any cloud API"
                )
            try:
                return models.ollama_chat(
                    self.model_name,
                    conversation,
                    max_tokens=min(max_tokens, self.ctx),
                    timeout=timeout,
                    tools=_tool_definitions() if self.native_tools else None,
                    base_url=self.base_url,
                )
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise pool.PoolError(
                    f"Ollama request failed: {type(exc).__name__}"
                ) from exc
        result = self.pool.ask(
            "",
            task="fast",
            max_tokens=min(max_tokens, self.ctx),
            timeout=timeout,
            candidates=[("agent-local", self.model_name)],
            messages=conversation,
            tools=_tool_definitions() if self.native_tools else None,
            temperature=self.temperature,
            presence_penalty=self.presence_penalty,
        )
        message = {"role": "assistant", "content": result["text"] or None}
        if result["tool_calls"]:
            message["tool_calls"] = result["tool_calls"]
        return {"message": message, "usage": result["usage"], "model": result["model"]}