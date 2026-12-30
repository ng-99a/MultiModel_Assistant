"""Permission modes and restrictive, repository-local permission rules."""
import json
import pathlib
import shutil
import socket
import subprocess
import tempfile
import threading
from collections.abc import Callable
from fnmatch import fnmatchcase
from typing import Any


READ_TOOLS = {"read_file", "glob", "grep", "git_diff", "mcp_list", "use_skill", "review_diff"}
WRITE_TOOLS = {"edit_file", "write_file", "move_file", "bash"}
EXPLICIT_APPROVAL_TOOLS = {"git_commit", "mcp_call"}
DENIED_TOOLS = {"delete_file"}
MODES = {"plan", "default", "accept-edits", "sandbox-auto"}
DEFAULT_PROTECTED_PATHS = (".git", ".env", ".env.*", "state", ".sim", "sim/pool.json")


class PermissionsError(ValueError):
    pass


def load_rules(root: str | pathlib.Path) -> dict[str, list[str]]:
    repository = pathlib.Path(root).resolve(strict=True)
    if (repository / ".sim").is_symlink():
        raise PermissionsError(".sim permissions directory must not be a symlink")
    path = repository / ".sim" / "permissions.json"
    if path.is_symlink():
        raise PermissionsError("permissions file must not be a symlink")
    if not path.exists():
        return {"deny_tools": [], "protected_paths": [], "read_only_paths": []}
    if not path.is_file() or path.stat().st_size > 64_000:
        raise PermissionsError("permissions file must be a regular file under 64 KB")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise PermissionsError(f"could not read permissions file: {exc}") from exc
    expected = {"version", "deny_tools", "protected_paths", "read_only_paths"}
    if (
        not isinstance(value, dict)
        or set(value) != expected
        or type(value.get("version")) is not int
        or value["version"] != 1
    ):
        raise PermissionsError("permissions file must have version 1 and the supported keys")
    result: dict[str, list[str]] = {}
    for key in ("deny_tools", "protected_paths", "read_only_paths"):
        entries = value[key]
        if not isinstance(entries, list) or not all(isinstance(item, str) and item for item in entries):
            raise PermissionsError(f"{key} must be a list of non-empty strings")
        if key != "deny_tools":
            for entry in entries:
                relative = pathlib.PurePosixPath(entry)
                if relative.is_absolute() or ".." in relative.parts:
                    raise PermissionsError(f"{key} entries must be repository-relative: {entry}")
        result[key] = entries
    return result


def matches_path(path: str, patterns: tuple[str, ...] | list[str]) -> bool:
    parts = pathlib.PurePosixPath(path).parts
    candidates = ["/".join(parts[:index]) for index in range(1, len(parts) + 1)]
    return any(
        fnmatchcase(candidate, pattern)
        or pattern.endswith("/**") and candidate == pattern[:-3].rstrip("/")
        for candidate in candidates
        for pattern in patterns
    )


def sandbox_self_test(bwrap_path: str | None = None) -> tuple[bool, str]:
    bwrap = bwrap_path or shutil.which("bwrap", path="/usr/bin:/bin")
    if not bwrap or not pathlib.Path(bwrap).is_file():
        return False, "bubblewrap is unavailable"
    python = shutil.which("python3", path="/usr/bin:/bin")
    if not python:
        return False, "system Python is unavailable for the sandbox self-test"

    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(4)
        port = listener.getsockname()[1]
    except OSError as exc:
        listener.close()
        return False, f"could not create the sandbox network probe: {exc}"

    accepted: list[bool] = []

    def accept_probe() -> None:
        try:
            connection, _ = listener.accept()
            connection.close()
            accepted.append(True)
        except OSError:
            pass

    thread = threading.Thread(target=accept_probe, daemon=True)
    thread.start()
    with tempfile.TemporaryDirectory(prefix="sim-bwrap-selftest-") as temp:
        root = pathlib.Path(temp)
        workspace, tmpdir = root / "workspace", root / "tmp"
        workspace.mkdir()
        tmpdir.mkdir()
        host_probe = root / "outside-write"
        script = (
            "import pathlib,socket,sys\n"
            "network='blocked'\n"
            "try:\n"
            " s=socket.create_connection(('127.0.0.1',int(sys.argv[1])),timeout=1); "
            "s.close(); network='available'\n"
            "except OSError: pass\n"
            "outside='blocked'\n"
            "try:\n"
            " p=pathlib.Path(sys.argv[2]); p.parent.mkdir(parents=True,exist_ok=True); "
            "p.write_text('escape'); outside='writable'\n"
            "except OSError: pass\n"
            "print(network, outside)\n"
        )
        outside_probe = pathlib.Path("/outside-probe") / host_probe.name
        command = [
            bwrap, "--unshare-all", "--unshare-net", "--die-with-parent", "--new-session", "--clearenv",
        ]
        mounts = [
            pathlib.Path(path)
            for path in ("/usr", "/bin", "/lib", "/lib64", "/etc")
            if pathlib.Path(path).exists()
        ]
        for mount in mounts:
            command.extend(["--ro-bind", str(mount), str(mount)])
        command.extend([
            "--proc", "/proc", "--dev", "/dev", "--dir", "/workspace",
            "--bind", str(workspace), "/workspace", "--dir", "/tmp",
            "--bind", str(tmpdir), "/tmp", "--ro-bind", str(root), "/outside-probe",
            "--chdir", "/workspace", python, "-I", "-c", script, str(port), str(outside_probe),
        ])
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=10, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            listener.close()
            return False, f"bubblewrap self-test failed to run: {exc}"
        finally:
            listener.close()
        thread.join(timeout=1)
        observed = result.stdout.strip()
        if result.returncode != 0:
            return False, f"bubblewrap self-test exited with {result.returncode}: {result.stderr[-300:]}"
        if observed != "blocked blocked" or accepted or host_probe.exists():
            return False, "bubblewrap self-test did not block both network and outside writes"
    return True, "network and outside writes blocked"


class Permissions:
    def __init__(
        self,
        yes: bool = False,
        approve: Callable[[dict[str, Any]], bool] | None = None,
        mode: str = "default",
        rules: dict[str, list[str]] | None = None,
        sandbox_verified: bool = False,
    ) -> None:
        if mode not in MODES:
            raise PermissionsError(f"unknown permission mode: {mode}")
        if mode == "sandbox-auto" and not sandbox_verified:
            raise PermissionsError("sandbox-auto requires a successful sandbox self-test")
        self.yes = yes
        self.approve = approve
        self.mode = mode
        self.rules = rules or {"deny_tools": [], "protected_paths": [], "read_only_paths": []}
        self.protected_paths = [*DEFAULT_PROTECTED_PATHS, *self.rules["protected_paths"]]
        self.read_only_paths = self.rules["read_only_paths"]
        self.denied_tools = set(self.rules["deny_tools"])
        self.sandbox_verified = sandbox_verified

    def path_is_protected(self, path: str) -> bool:
        return matches_path(path, self.protected_paths)

    def path_is_read_only(self, path: str) -> bool:
        return matches_path(path, self.read_only_paths)

    def authorize(self, action: dict[str, Any]) -> tuple[bool, str]:
        name = action.get("name") if isinstance(action, dict) else None
        args = action.get("args", {}) if isinstance(action, dict) else {}
        if name in DENIED_TOOLS:
            return False, f"{name} is always denied"
        if name in self.denied_tools:
            return False, f"{name} is denied by .sim/permissions.json"
        if name in EXPLICIT_APPROVAL_TOOLS:
            if self.mode == "plan":
                return False, "plan mode is read-only"
            if self.approve and self.approve(action):
                return True, ""
            return False, f"explicit interactive approval required for {name}; no action was taken"
        if name not in READ_TOOLS | WRITE_TOOLS:
            return False, f"tool is not allowed: {name}"
        paths = []
        if isinstance(args, dict):
            if name == "move_file":
                paths = [args.get("src"), args.get("dst")]
            else:
                paths = [args.get("path")]
        if name == "grep":
            paths = [args.get("path", ".")] if isinstance(args, dict) else ["."]
        for path in paths:
            if isinstance(path, str) and self.path_is_protected(path):
                return False, f"path is protected by agent safety rules: {path}"
        if name in READ_TOOLS:
            return True, ""
        for path in paths:
            if isinstance(path, str) and self.path_is_read_only(path):
                return False, f"path is read-only by .sim/permissions.json: {path}"
        if self.mode == "plan":
            return False, "plan mode is read-only"
        if self.mode == "sandbox-auto":
            return True, ""
        if self.mode == "accept-edits" and name in {"edit_file", "write_file", "move_file"}:
            return True, ""
        if self.yes:
            return True, ""
        if self.approve and self.approve(action):
            return True, ""
        return False, f"approval required for {name}; no action was taken"
