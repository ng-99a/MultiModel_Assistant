"""Per-call permissions for the headless agent."""
from collections.abc import Callable
from typing import Any


READ_TOOLS = {"read_file", "glob", "grep"}
WRITE_TOOLS = {"edit_file", "write_file", "bash"}
DENIED_TOOLS = {"delete_file"}


class Permissions:
    def __init__(
        self,
        yes: bool = False,
        approve: Callable[[dict[str, Any]], bool] | None = None,
    ) -> None:
        self.yes = yes
        self.approve = approve

    def authorize(self, action: dict[str, Any]) -> tuple[bool, str]:
        name = action.get("name") if isinstance(action, dict) else None
        if name in DENIED_TOOLS:
            return False, f"{name} is always denied"
        if name in READ_TOOLS:
            return True, ""
        if name not in WRITE_TOOLS:
            return False, f"tool is not allowed: {name}"
        if self.yes:
            return True, ""
        if self.approve and self.approve(action):
            return True, ""
        return False, f"approval required for {name}; no action was taken"