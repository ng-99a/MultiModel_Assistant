"""Non-streaming adapter for local and explicitly opted-in cloud models."""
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

from .notes import mcp_tools_enabled
from .parse import TOOL_SCHEMAS
from .budget import CloudBudgetError
from .routing import RoutingConfigError, load_routing_config
from .skills import skills_enabled

TOOL_DESCRIPTIONS = {
    "read_file": "Read a numbered line window from a UTF-8 file inside the repository.",
    "glob": "List sorted repository file paths matching a relative glob.",
    "grep": "Search repository text with ripgrep; results are capped and secrets are redacted.",
    "edit_file": "Replace an exact unique string in an existing file; Python syntax is checked.",
    "write_file": "Create a new file only; existing files are never overwritten.",
    "move_file": "Move one regular file to a new path inside the repository; the move is checkpointed and undoable.",
    "bash": "Run a command in a Bubblewrap copy with no network; safe file changes are copied back.",
    "git_diff": "Show sanitized tracked-file changes in the working tree and Git index.",
    "git_commit": "Commit only staged, safe file changes; always requires explicit interactive approval.",
    "mcp_list": "List tools exposed by one configured MCP server, filtered by the repository allow-list.",
    "mcp_call": "Call one explicitly allow-listed MCP tool in a network-disabled throwaway sandbox; always asks for approval.",
    "use_skill": "Load an explicitly selected repository skill as untrusted guidance.",
    "review_diff": "Ask a configured local model from another family to review sanitized tracked changes.",
}


class ModelIOError(ValueError):
    pass


def _tool_definitions(
    include_mcp: bool = False,
    include_skills: bool = False,
    include_reviewer: bool = False,
) -> list[dict[str, Any]]:
    definitions = []
    for name, (required, optional) in TOOL_SCHEMAS.items():
        if name == "delete_file":
            continue
        if name in {"mcp_list", "mcp_call"} and not include_mcp:
            continue
        if name == "use_skill" and not include_skills:
            continue
        if name == "review_diff" and not include_reviewer:
            continue
        properties = {
            key: {"type": "integer" if kind is int else "object" if kind is dict else "string"}
            for key, kind in (required | optional).items()
        }
        if "arguments" in properties:
            properties["arguments"]["additionalProperties"] = True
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
    def __init__(
        self,
        model_name: str,
        base_url: str | None = None,
        allow_cloud: bool = False,
        repo_root: str | pathlib.Path | None = None,
    ) -> None:
        self.request_guard = None
        self.mcp_enabled = bool(repo_root and mcp_tools_enabled(repo_root))
        self.skills_enabled = bool(repo_root and skills_enabled(repo_root))
        self.review_enabled = False
        self.is_pool = model_name == "pool" or model_name.startswith("pool:")
        if self.is_pool:
            if not allow_cloud:
                raise ModelIOError("provider-pool models require explicit per-session opt-in with --allow-cloud")
            if repo_root is None:
                raise ModelIOError("cloud models require a repository routing configuration")
            if base_url is not None:
                raise ModelIOError("provider-pool models use their configured provider endpoints")
            try:
                config = load_routing_config(repo_root)
            except RoutingConfigError as exc:
                raise ModelIOError(f"invalid repository routing configuration: {exc}") from exc
            eligible = [
                candidate
                for candidate in config.agent_candidates
                if config.candidate_allowed(*candidate)
            ]
            self.pool = pool.Pool()
            candidates = [
                candidate for candidate in eligible
                if candidate[0] in self.pool.cfg["providers"]
            ]
            if not candidates:
                raise ModelIOError(
                    "cloud routing is disabled: configure repository opt-in, tool-capable agent candidates, "
                    "matching provider code permission, and all task/day request and token caps in "
                    ".sim/routing.json"
                )
            self.model_name = model_name
            self.is_cloud = True
            self.pool_task = model_name.partition(":")[2] or "auto"
            self.native_tools = True
            self.ctx = 8192
            self.nothink = False
            self.api = "openai"
            self.temperature = 0
            self.presence_penalty = None
            self.cloud_candidates = candidates
            return

        entry = models.REG.get(model_name)
        if not entry:
            raise ModelIOError("agent sessions require a configured model")
        is_cloud = entry.get("tier") == "cloud"
        if is_cloud and not allow_cloud:
            raise ModelIOError("cloud models require explicit per-session opt-in with --allow-cloud")
        routing = None
        if is_cloud:
            if repo_root is None:
                raise ModelIOError("cloud models require a repository routing configuration")
            try:
                routing = load_routing_config(repo_root)
            except RoutingConfigError as exc:
                raise ModelIOError(f"invalid repository routing configuration: {exc}") from exc
            if not routing.candidate_allowed("agent-cloud", model_name):
                raise ModelIOError(
                    "cloud routing is disabled: configure repository opt-in, a tool-capable candidate, "
                    "provider code permission, and all task/day request and token caps in .sim/routing.json"
                )
        if entry.get("tier") not in {"local", "cloud"}:
            raise ModelIOError("agent model must be configured as local or cloud")
        if entry.get("tier") == "local" and "state" in entry:
            raise ModelIOError("local agent models cannot depend on remote credential state")
        connection = models.conn(model_name)
        if connection is None:
            raise ModelIOError(f"model endpoint or credentials are not configured: {model_name}")
        configured_base, token = connection
        self.base_url = (base_url or configured_base).rstrip("/")
        parsed = urlsplit(self.base_url)
        is_loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ModelIOError("agent model endpoint must be a valid HTTP(S) URL")
        if parsed.username is not None or parsed.password is not None:
            raise ModelIOError("model endpoint URLs must not embed credentials")
        if not is_loopback and not (is_cloud and allow_cloud):
            if not allow_cloud:
                raise ModelIOError("non-loopback model endpoints require explicit per-session opt-in with --allow-cloud")
            raise ModelIOError("non-loopback endpoints require a configured cloud-tier model with credentials")
        if not is_loopback and parsed.scheme != "https":
            raise ModelIOError("cloud model endpoints must use HTTPS")
        if is_cloud and (not isinstance(token, str) or not token):
            raise ModelIOError(f"cloud model credentials are unavailable: {model_name}")
        self.model_name = model_name
        self.is_cloud = is_cloud
        self.pool_task = "fast"
        self.native_tools = bool(entry.get("native_tools", False) or is_cloud)
        self.ctx = int(entry.get("ctx", 8192))
        self.nothink = bool(entry.get("nothink", False))
        self.api = "openai" if is_cloud or base_url is not None else entry.get("api", "openai")
        self.temperature = float(entry.get("temperature", 0))
        self.presence_penalty = entry.get("presence_penalty")
        if self.ctx < 1:
            raise ModelIOError("model context size must be positive")

        state_dir = tempfile.TemporaryDirectory(prefix="sim-agent-pool-")
        self._state_dir = state_dir
        self._state_cleanup = weakref.finalize(self, state_dir.cleanup)
        config = {
            "providers": {
                ("agent-cloud" if is_cloud else "agent-local"): {
                    "base_url": self.base_url,
                    "rpm": None,
                    "timeout": 120,
                    "keys": [{"key": token or "sim-local", "label": model_name}],
                }
            },
            "tasks": {"fast": []},
        }
        self.pool = pool.Pool(config, pathlib.Path(state_dir.name) / "pool-state.json")
        self.cloud_candidates = [("agent-cloud", model_name)] if is_cloud else []

    def complete(
        self,
        messages: Sequence[dict[str, Any]],
        max_tokens: int = 3000,
        timeout: int = 120,
        include_tools: bool = True,
    ) -> dict[str, Any]:
        if self.is_cloud and self.request_guard is None:
            raise pool.PoolError("blocked: cloud request has no configured budget controller")
        conversation = [dict(message) for message in messages]
        if self.nothink and self.api != "ollama":
            for message in reversed(conversation):
                if message.get("role") == "user" and isinstance(message.get("content"), str):
                    if not message["content"].endswith(" /no_think"):
                        message["content"] += " /no_think"
                    break
        tool_definitions = (
            _tool_definitions(self.mcp_enabled, self.skills_enabled, self.review_enabled)
            if include_tools and self.native_tools
            else None
        )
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
                    tools=tool_definitions,
                    base_url=self.base_url,
                )
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise pool.PoolError(
                    f"Ollama request failed: {type(exc).__name__}"
                ) from exc
        result = self.pool.ask(
            "",
            task=self.pool_task,
            max_tokens=min(max_tokens, self.ctx),
            timeout=timeout,
            allow_private=False,
            candidates=(
                self.cloud_candidates if self.is_pool
                else [("agent-cloud" if self.is_cloud else "agent-local", self.model_name)]
            ),
            messages=conversation,
            tools=tool_definitions,
            temperature=self.temperature,
            presence_penalty=self.presence_penalty,
            allow_empty_response=not self.is_cloud,
            before_request=(
                self._reserve_cloud_request
                if self.is_cloud and self.request_guard is not None
                else None
            ),
        )
        message = {"role": "assistant", "content": result["text"] or None}
        if result["tool_calls"]:
            message["tool_calls"] = result["tool_calls"]
        return {"message": message, "usage": result["usage"], "model": result["model"]}

    def _reserve_cloud_request(self, provider: str, model: str, input_tokens: int, max_tokens: int) -> None:
        try:
            self.request_guard.reserve(provider, model, input_tokens, max_tokens)
        except CloudBudgetError as exc:
            raise pool.PoolError(f"cloud budget blocked request: {exc}") from exc

    def dry_run(self, messages: Sequence[dict[str, Any]], max_tokens: int = 3000) -> list[dict[str, Any]]:
        if not self.is_cloud:
            raise ModelIOError("cloud dry-run requires a cloud model")
        conversation = [dict(message) for message in messages]
        reports = []
        for provider, model in self.cloud_candidates:
            if provider not in self.pool.cfg["providers"]:
                continue
            input_tokens = self.pool.validate_payload(
                model,
                conversation,
                tools=_tool_definitions(self.mcp_enabled, self.skills_enabled) if self.native_tools else None,
                temperature=self.temperature,
                max_tokens=min(max_tokens, self.ctx),
                presence_penalty=self.presence_penalty,
                allow_private=False,
            )
            if self.request_guard is None:
                raise ModelIOError("cloud dry-run requires configured budget checks")
            try:
                self.request_guard.check(
                    provider,
                    model,
                    input_tokens,
                    min(max_tokens, self.ctx),
                )
            except CloudBudgetError as exc:
                raise pool.PoolError(f"cloud budget blocked dry-run: {exc}") from exc
            reports.append({
                "provider": provider,
                "model": model,
                "estimated_input_tokens": input_tokens,
                "reserved_output_tokens": min(max_tokens, self.ctx),
            })
        if not reports:
            raise ModelIOError("cloud dry-run has no configured candidate provider")
        return reports