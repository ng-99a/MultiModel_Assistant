"""Strict, non-secret repository configuration for agent cloud routing."""
import json
import pathlib
import re
from dataclasses import dataclass
from typing import Any


_PROVIDER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z")
_MAX_CONFIG_BYTES = 64_000
if __package__ == "sim.agent":
    from ..pool import PoolError
else:
    from pool import PoolError


class RoutingConfigError(ValueError):
    pass


@dataclass(frozen=True)
class RoutingConfig:
    enabled: bool
    default_route: str
    providers: dict[str, bool]
    agent_candidates: tuple[tuple[str, str], ...]
    budgets: dict[str, dict[str, int | None]]
    escalation: dict[str, int | None]
    handoff_history: str

    def provider_may_receive_code(self, provider: str) -> bool:
        return self.enabled and self.providers.get(provider, False)

    def has_hard_budgets(self) -> bool:
        return all(
            self.budgets.get(period, {}).get(counter) is not None
            for period in ("per_task", "per_day")
            for counter in ("requests", "tokens")
        )

    def candidate_allowed(self, provider: str, model: str) -> bool:
        return (
            self.provider_may_receive_code(provider)
            and self.has_hard_budgets()
            and (provider, model) in self.agent_candidates
        )

    def escalation_limit(self, signal: str) -> int | None:
        return self.escalation.get(signal)


def _positive_limit(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if type(value) is not int or value < 1:
        raise RoutingConfigError(f"{name} must be a positive integer or null")
    return value


def load_routing_config(root: str | pathlib.Path) -> RoutingConfig:
    repository = pathlib.Path(root).resolve(strict=True)
    sim_dir = repository / ".sim"
    if sim_dir.is_symlink():
        raise RoutingConfigError(".sim routing directory must not be a symlink")
    path = sim_dir / "routing.json"
    if path.is_symlink():
        raise RoutingConfigError("routing configuration must not be a symlink")
    if not path.exists():
        return RoutingConfig(False, "local", {}, (), {
            "per_task": {"requests": None, "tokens": None},
            "per_day": {"requests": None, "tokens": None},
        }, {"same_action_repeats": None, "failed_tool_errors": None}, "compact")
    if not path.is_file() or path.stat().st_size > _MAX_CONFIG_BYTES:
        raise RoutingConfigError("routing configuration must be a regular file under 64 KB")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RoutingConfigError(f"could not read routing configuration: {exc}") from exc
    expected = {
        "version",
        "cloud_enabled",
        "default_route",
        "providers",
        "agent_candidates",
        "budgets",
        "escalation",
        "handoff_history",
    }
    if (
        not isinstance(value, dict)
        or set(value) != expected
        or type(value.get("version")) is not int
        or value["version"] != 1
        or type(value.get("cloud_enabled")) is not bool
        or value.get("default_route") not in {"local", "hybrid", "cloud"}
        or value.get("handoff_history") not in {"compact", "full"}
    ):
        raise RoutingConfigError("routing configuration must have version 1 and the supported fields")

    providers = value["providers"]
    if not isinstance(providers, dict):
        raise RoutingConfigError("providers must be an object")
    provider_flags: dict[str, bool] = {}
    for name, settings in providers.items():
        if (
            not isinstance(name, str)
            or not _PROVIDER_NAME.fullmatch(name)
            or not isinstance(settings, dict)
            or set(settings) != {"allow_code"}
            or type(settings["allow_code"]) is not bool
        ):
            raise RoutingConfigError("each provider needs only a boolean allow_code setting")
        provider_flags[name] = settings["allow_code"]

    candidates = value["agent_candidates"]
    if not isinstance(candidates, list):
        raise RoutingConfigError("agent_candidates must be a list")
    parsed_candidates = []
    seen = set()
    for candidate in candidates:
        if (
            not isinstance(candidate, dict)
            or set(candidate) != {"provider", "model", "supports_tool_calls"}
            or not isinstance(candidate["provider"], str)
            or not _PROVIDER_NAME.fullmatch(candidate["provider"])
            or not isinstance(candidate["model"], str)
            or not candidate["model"].strip()
            or type(candidate["supports_tool_calls"]) is not bool
            or not candidate["supports_tool_calls"]
        ):
            raise RoutingConfigError(
                "agent candidates must identify a provider/model verified to support tool calls"
            )
        identity = (candidate["provider"], candidate["model"])
        if identity in seen:
            raise RoutingConfigError("agent_candidates must not contain duplicates")
        seen.add(identity)
        parsed_candidates.append(identity)

    budgets = value["budgets"]
    if not isinstance(budgets, dict) or set(budgets) != {"per_task", "per_day"}:
        raise RoutingConfigError("budgets must define per_task and per_day")
    parsed_budgets = {}
    for period in ("per_task", "per_day"):
        limits = budgets[period]
        if not isinstance(limits, dict) or set(limits) != {"requests", "tokens"}:
            raise RoutingConfigError(f"{period} budgets must define requests and tokens")
        parsed_budgets[period] = {
            counter: _positive_limit(limits[counter], f"{period}.{counter}")
            for counter in ("requests", "tokens")
        }
    escalation = value["escalation"]
    if not isinstance(escalation, dict) or set(escalation) != {
        "same_action_repeats",
        "failed_tool_errors",
    }:
        raise RoutingConfigError("escalation must define same_action_repeats and failed_tool_errors")
    parsed_escalation = {
        signal: _positive_limit(escalation[signal], f"escalation.{signal}")
        for signal in ("same_action_repeats", "failed_tool_errors")
    }

    return RoutingConfig(
        value["cloud_enabled"],
        value["default_route"],
        provider_flags,
        tuple(parsed_candidates),
        parsed_budgets,
        parsed_escalation,
        value["handoff_history"],
    )


class RoutedModel:
    """Keep AgentLoop's ModelIO interface while routing on observed local failures."""

    def __init__(
        self,
        local: Any,
        cloud: Any | None,
        mode: str,
        config: RoutingConfig,
        session: Any | None = None,
        saved_state: dict[str, Any] | None = None,
        dry_run_cloud: bool = False,
        tools: Any | None = None,
        cloud_unavailable_reason: str | None = None,
    ) -> None:
        if mode not in {"local", "hybrid", "cloud"}:
            raise RoutingConfigError(f"unknown route mode: {mode}")
        if mode == "cloud" and cloud is None:
            raise RoutingConfigError("cloud route is unavailable under the repository policy")
        self.local = local
        self.cloud = cloud
        self.mode = mode
        self.config = config
        self.session = session
        self.dry_run_cloud = dry_run_cloud
        self.tools = tools
        self.cloud_unavailable_reason = cloud_unavailable_reason or (
            "cloud model is not available under the repository routing policy"
        )
        state = {} if saved_state is None else saved_state
        if (
            not isinstance(state, dict)
            or not isinstance(state.get("events", []), list)
            or len(state.get("events", [])) > 1000
            or any(not isinstance(event, dict) for event in state.get("events", []))
        ):
            raise RoutingConfigError("saved route state is invalid")
        self.active_route = state.get("active_route", "cloud" if mode == "cloud" else "local")
        if self.active_route not in {"local", "cloud"}:
            raise RoutingConfigError("saved route state is invalid")
        if self.active_route == "cloud" and cloud is None:
            raise RoutingConfigError("saved session is on cloud route but cloud routing is unavailable")
        self.escalation_reason = state.get("escalation_reason")
        self.events = list(state.get("events", []))
        self.step = len(self.events)
        self.dry_run_pending_reason: str | None = None
        self._record_event(
            "route_started",
            model=getattr(self.active_model, "model_name", type(self.active_model).__name__),
        )

    @property
    def ctx(self) -> int:
        return getattr(self.active_model, "ctx", 8192)

    @property
    def active_model(self) -> Any:
        return self.cloud if self.active_route == "cloud" else self.local

    def _record_event(self, reason: str, **details: Any) -> None:
        self.events.append({"step": self.step, "route": self.active_route, "reason": reason, **details})
        if self.session is not None:
            self.session.save_route_state({
                "active_route": self.active_route,
                "escalation_reason": self.escalation_reason,
                "events": self.events,
            })

    def escalate(self, reason: str) -> bool:
        if self.mode != "hybrid" or self.active_route == "cloud":
            return False
        if self.cloud is None:
            self.escalation_reason = reason
            self._record_event(
                "escalation_unavailable",
                escalation_reason=reason,
                unavailable_reason=self.cloud_unavailable_reason,
            )
            return False
        if self.dry_run_cloud:
            self.dry_run_pending_reason = reason
            self._record_event("would_escalate", escalation_reason=reason)
            return False
        self.active_route = "cloud"
        self.escalation_reason = reason
        self._record_event("escalated", escalation_reason=reason)
        return True

    def observe_action(
        self,
        action: dict[str, Any],
        result: str,
        workspace_changed: bool,
        repeated_same_result: int,
        failed_tool_errors: int,
    ) -> None:
        result_text = result.casefold()
        if any(
            marker in result_text
            for marker in (
                "permission denied",
                "command denied",
                "sandbox",
                "bubblewrap",
                "privacy",
                "test harness error",
            )
        ):
            return
        repeat_limit = self.config.escalation_limit("same_action_repeats")
        if (
            repeat_limit is not None
            and repeated_same_result >= repeat_limit
            and not workspace_changed
        ):
            self.escalate("same_action_same_result_no_workspace_change")
        error_limit = self.config.escalation_limit("failed_tool_errors")
        if error_limit is not None and failed_tool_errors >= error_limit:
            self.escalate("repeated_tool_errors")

    def _compact_history(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if self.config.handoff_history == "full" or len(messages) <= 12:
            return messages
        first_system = next((m for m in messages if m.get("role") == "system"), None)
        first_task = next((m for m in messages if m.get("role") == "user"), None)
        start = max(0, len(messages) - 10)
        while start < len(messages) and messages[start].get("role") == "tool":
            start += 1
        tail = messages[start:]
        excluded = messages[1:start]
        summary_lines = ["Earlier local history was compacted; previous tool calls are not to be repeated."]
        if self.escalation_reason:
            summary_lines.append(f"Local escalation reason: {self.escalation_reason}.")
        if self.tools is not None:
            changed = sorted(self.tools.files_changed)
            summary_lines.append(
                "Files changed locally: " + (", ".join(changed) if changed else "none recorded") + "."
            )
        observations = [
            str(message.get("content") or "")
            for message in excluded
            if message.get("role") == "tool"
            or any(word in str(message.get("content") or "").casefold() for word in ("error", "failed", "refused"))
        ]
        if observations:
            summary_lines.append("Last omitted observation: " + observations[-1][:2000])
        summary_lines.append(f"Earlier messages omitted: {len(excluded)}.")
        result = []
        if first_system:
            result.append(first_system)
        if first_task:
            result.append(first_task)
        result.append({"role": "user", "content": "\n".join(summary_lines)})
        result.extend(tail)
        return result

    @staticmethod
    def _escalation_signal(error: PoolError) -> str | None:
        detail = str(error).casefold()
        if "blocked:" in detail or "sandbox" in detail or "permission denied" in detail:
            return None
        if ":context-overflow" in detail or "context_overflow" in detail:
            return "local_context_overflow"
        if "no provider answered" in detail or "request failed" in detail:
            return "local_server_error"
        return None

    def complete(self, messages, max_tokens: int = 3000, timeout: int = 120):
        from .loop import AgentLoop

        self.step += 1
        model = self.active_model
        request_messages = [dict(message) for message in messages]
        escalation_reason = self.escalation_reason if self.active_route == "cloud" else None
        if self.active_route == "cloud":
            if escalation_reason and not any(
                escalation_reason in str(message.get("content") or "")
                for message in request_messages
            ):
                request_messages.append({
                    "role": "user",
                    "content": (
                        f"Local escalation reason: {escalation_reason}. Continue from the saved history; "
                        "do not repeat prior tool calls."
                    ),
                })
            request_messages = self._compact_history(request_messages)
        if self.dry_run_cloud and self.active_route == "cloud":
            reports = self.cloud.dry_run(request_messages, max_tokens=max_tokens)
            self._record_event(
                "cloud_dry_run",
                model=reports[0]["model"],
                escalation_reason=escalation_reason,
                prompt_tokens=reports[0]["estimated_input_tokens"],
                completion_tokens=reports[0]["reserved_output_tokens"],
                token_source="estimated",
                candidates=[{"provider": item["provider"], "model": item["model"]} for item in reports],
            )
            raise PoolError("cloud dry-run completed; no provider request was sent")
        if self.dry_run_cloud and self.dry_run_pending_reason:
            reports = self.cloud.dry_run(request_messages, max_tokens=max_tokens)
            self._record_event(
                "cloud_dry_run",
                model=reports[0]["model"],
                escalation_reason=self.dry_run_pending_reason,
                prompt_tokens=reports[0]["estimated_input_tokens"],
                completion_tokens=reports[0]["reserved_output_tokens"],
                token_source="estimated",
                candidates=[{"provider": item["provider"], "model": item["model"]} for item in reports],
            )
            self.dry_run_pending_reason = None
        try:
            response = model.complete(request_messages, max_tokens=max_tokens, timeout=timeout)
        except PoolError as exc:
            signal = self._escalation_signal(exc) if self.active_route == "local" else None
            detail = str(exc).casefold()
            category = (
                signal
                or ("privacy_or_policy_blocked" if "blocked:" in detail else
                    "cloud_budget_blocked" if "budget" in detail else "provider_error")
            )
            self._record_event(
                "model_error",
                model=getattr(model, "model_name", type(model).__name__),
                error_category=category,
                escalation_reason=escalation_reason or signal,
                prompt_tokens=AgentLoop._estimate_tokens(request_messages),
                completion_tokens=0,
                token_source="estimated",
            )
            if signal and self.dry_run_cloud and self.cloud is not None:
                self._record_event("would_escalate", escalation_reason=signal)
                reports = self.cloud.dry_run(request_messages, max_tokens=max_tokens)
                self._record_event(
                    "cloud_dry_run",
                    model=reports[0]["model"],
                    escalation_reason=signal,
                    prompt_tokens=reports[0]["estimated_input_tokens"],
                    completion_tokens=reports[0]["reserved_output_tokens"],
                    token_source="estimated",
                    candidates=[{"provider": item["provider"], "model": item["model"]} for item in reports],
                )
                raise PoolError(f"cloud dry-run: would escalate for {signal}; no request sent") from exc
            if signal and self.escalate(signal):
                request_messages = [*request_messages, {
                    "role": "user",
                    "content": f"Local model could not complete this step ({signal}). Continue from the existing history; do not repeat prior tool calls.",
                }]
                return self.complete(request_messages, max_tokens=max_tokens, timeout=timeout)
            if signal and self.cloud is None:
                raise PoolError(
                    f"{exc}; cloud escalation unavailable: {self.cloud_unavailable_reason}"
                ) from exc
            raise
        message = response.get("message", {}) if isinstance(response, dict) else {}
        usage = response.get("usage") or {} if isinstance(response, dict) else {}
        prompt_tokens = usage.get("prompt_tokens") if isinstance(usage, dict) else None
        completion_tokens = usage.get("completion_tokens") if isinstance(usage, dict) else None
        reported = isinstance(prompt_tokens, int) and isinstance(completion_tokens, int)
        if not reported:
            prompt_tokens = AgentLoop._estimate_tokens(request_messages)
            completion_tokens = AgentLoop._estimate_tokens([message]) if isinstance(message, dict) else 0
        self._record_event(
            "model_response",
            model=response.get("model", getattr(model, "model_name", type(model).__name__)),
            escalation_reason=escalation_reason,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            token_source="provider" if reported else "estimated",
        )
        return response
