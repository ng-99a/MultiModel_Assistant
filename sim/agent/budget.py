"""Persistent, fail-closed cloud request budgets for an agent repository."""
import datetime
import fcntl
import json
import os
import pathlib
import re
import stat
import tempfile
from collections.abc import Callable
from typing import Any


_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


class CloudBudgetError(ValueError):
    pass


class CloudBudget:
    def __init__(
        self,
        root: str | pathlib.Path,
        session_id: str,
        limits: dict[str, dict[str, int | None]],
        clock: Callable[[], str] | None = None,
    ) -> None:
        self.root = pathlib.Path(root).resolve(strict=True)
        if not _SESSION_ID.fullmatch(session_id):
            raise CloudBudgetError("cloud budget session ID must be a UUID")
        self.session_id = session_id
        self.limits = limits
        self.clock = clock or (lambda: datetime.datetime.now(datetime.timezone.utc).date().isoformat())
        self.directory = self.root / "state"
        if self.directory.is_symlink():
            raise CloudBudgetError("cloud budget state directory must not be a symlink")
        self.directory.mkdir(mode=0o700, exist_ok=True)
        os.chmod(self.directory, 0o700)
        self.path = self.directory / "agent-cloud-budget.json"
        self.lock_path = self.directory / "agent-cloud-budget.lock"

    def _caps(self) -> tuple[int, int, int, int]:
        try:
            task = self.limits["per_task"]
            day = self.limits["per_day"]
            values = (task["requests"], task["tokens"], day["requests"], day["tokens"])
        except (KeyError, TypeError) as exc:
            raise CloudBudgetError("cloud budgets are missing") from exc
        if any(type(value) is not int or value < 1 for value in values):
            raise CloudBudgetError("all per-task and per-day cloud caps must be positive integers")
        return values

    def check(self, provider: str, model: str, input_tokens: int, max_tokens: int) -> None:
        self._update(provider, model, input_tokens, max_tokens, reserve=False)

    def reserve(self, provider: str, model: str, input_tokens: int, max_tokens: int) -> None:
        self._update(provider, model, input_tokens, max_tokens, reserve=True)

    def _update(
        self,
        provider: str,
        model: str,
        input_tokens: int,
        max_tokens: int,
        reserve: bool,
    ) -> None:
        if (
            not isinstance(provider, str)
            or not provider
            or not isinstance(model, str)
            or not model
            or type(input_tokens) is not int
            or input_tokens < 0
            or type(max_tokens) is not int
            or max_tokens < 0
        ):
            raise CloudBudgetError("cloud budget request metadata is invalid")
        task_request_cap, task_token_cap, day_request_cap, day_token_cap = self._caps()
        today = self.clock()
        if not isinstance(today, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", today):
            raise CloudBudgetError("cloud budget clock must return a UTC date")
        reserved_tokens = input_tokens + max_tokens
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            lock_fd = os.open(self.lock_path, flags, 0o600)
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            lock_info = os.fstat(lock_fd)
            if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_nlink != 1:
                raise CloudBudgetError("cloud budget lock must be a single-link regular file")
            os.fchmod(lock_fd, 0o600)
            state = self._read_state(today)
            daily = state["daily"]
            task = state["tasks"].setdefault(self.session_id, {"requests": 0, "tokens": 0})
            if state["day"] > today:
                raise CloudBudgetError("cloud budget date moved backwards; refusing requests")
            if state["day"] != today:
                daily = {"requests": 0, "tokens": 0}
                state["daily"] = daily
                state["day"] = today
            if task["requests"] + 1 > task_request_cap:
                raise CloudBudgetError("cloud per-task request cap reached")
            if task["tokens"] + reserved_tokens > task_token_cap:
                raise CloudBudgetError("cloud per-task token cap reached")
            if daily["requests"] + 1 > day_request_cap:
                raise CloudBudgetError("cloud per-day request cap reached")
            if daily["tokens"] + reserved_tokens > day_token_cap:
                raise CloudBudgetError("cloud per-day token cap reached")
            if reserve:
                for counter, amount in (("requests", 1), ("tokens", reserved_tokens)):
                    task[counter] += amount
                    daily[counter] += amount
                self._write_state(state)
        except OSError as exc:
            raise CloudBudgetError(f"could not access cloud budget state: {exc}") from exc
        finally:
            if "lock_fd" in locals():
                os.close(lock_fd)

    def _read_state(self, today: str) -> dict[str, Any]:
        if self.path.is_symlink():
            raise CloudBudgetError("cloud budget state must not be a symlink")
        if not self.path.exists():
            return {"version": 1, "day": today, "daily": {"requests": 0, "tokens": 0}, "tasks": {}}
        try:
            flags = os.O_RDONLY
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(self.path, flags)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 10_000_000:
                os.close(fd)
                raise CloudBudgetError("cloud budget state must be a regular file under 10 MB")
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "r", encoding="utf-8") as source:
                state = json.load(source)
        except CloudBudgetError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CloudBudgetError(f"cloud budget state is invalid: {exc}") from exc
        if (
            not isinstance(state, dict)
            or set(state) != {"version", "day", "daily", "tasks"}
            or type(state["version"]) is not int
            or state["version"] != 1
            or not isinstance(state["day"], str)
            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", state["day"])
            or not self._valid_counters(state["daily"])
            or not isinstance(state["tasks"], dict)
            or any(not _SESSION_ID.fullmatch(key) or not self._valid_counters(value)
                   for key, value in state["tasks"].items())
        ):
            raise CloudBudgetError("cloud budget state has an invalid structure")
        return state

    @staticmethod
    def _valid_counters(value: Any) -> bool:
        return (
            isinstance(value, dict)
            and set(value) == {"requests", "tokens"}
            and all(type(value[key]) is int and value[key] >= 0 for key in ("requests", "tokens"))
        )

    def _write_state(self, state: dict[str, Any]) -> None:
        encoded = json.dumps(state, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 10_000_000:
            raise CloudBudgetError("cloud budget state would exceed 10 MB")
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                "wb",
                dir=self.directory,
                prefix=".agent-cloud-budget-",
                delete=False,
            ) as output:
                temporary = pathlib.Path(output.name)
                os.chmod(temporary, 0o600)
                output.write(encoded)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, self.path)
            directory_fd = os.open(self.directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
