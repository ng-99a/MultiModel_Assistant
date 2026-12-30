"""Strict loader for verification-only tool lifecycle hooks."""
import json
from pathlib import Path
from typing import Any

if __package__ == "sim.agent":
    from .. import pool
else:
    import pool


_MAX_CONFIG = 64_000
HOOK_EVENTS = ("before_tool", "after_tool")


def load_hooks(root: Path) -> dict[str, list[list[str]]]:
    directory = root / ".sim"
    if directory.is_symlink():
        raise ValueError(".sim hooks directory must not be a symlink")
    path = directory / "hooks.json"
    if path.is_symlink():
        raise ValueError("hooks configuration must not be a symlink")
    if not path.exists():
        return {event: [] for event in HOOK_EVENTS}
    if not path.is_file() or path.stat().st_size > _MAX_CONFIG:
        raise ValueError("hooks configuration must be a regular file under 64 KB")
    try:
        config: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read hooks configuration: {type(exc).__name__}") from exc
    if pool.SECRET.search(json.dumps(config, ensure_ascii=False)):
        raise ValueError("hooks configuration resembles a secret and was refused")
    if (
        not isinstance(config, dict)
        or set(config) != {"version", *HOOK_EVENTS}
        or type(config.get("version")) is not int
        or config["version"] != 1
    ):
        raise ValueError("hooks configuration must have version 1 and before_tool/after_tool lists")
    result = {}
    for event in HOOK_EVENTS:
        commands = config[event]
        if (
            not isinstance(commands, list)
            or not all(
                isinstance(command, list)
                and command
                and all(isinstance(part, str) and part and "\0" not in part for part in command)
                for command in commands
            )
        ):
            raise ValueError(f"{event} must be a list of non-empty argv lists")
        result[event] = commands
    return result
