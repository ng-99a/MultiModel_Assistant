"""Repository tools for the local SIM agent."""
import ast
import hashlib
import difflib
import errno
import os
import pathlib
import re
import resource
import selectors
import signal
import shutil
import tempfile
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

from .checkpoints import CheckpointManager
from .permissions import matches_path


class AgentToolError(ValueError):
    pass


_SECRET_PATH = re.compile(
    r"(^|/)(\.env(?:\..*)?|pool\.json|credentials?(?:\.[^/]*)?|secrets?(?:\.[^/]*)?|"
    r"id_rsa|id_ed25519|[^/]*\.(?:pem|key))$",
    re.I,
)
_SECRET_VALUE = re.compile(
    r"(sk-[A-Za-z0-9_-]{16,}|gsk_[A-Za-z0-9]{16,}|AIza[0-9A-Za-z_-]{20,}|"
    r"hf_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY|"
    r"(?i:password)\s*[:=]\s*\S+)",
    re.I,
)
_SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "state", ".sim", ".sim-agent-tmp"}
_MAX_OUTPUT = 64_000
_MAX_CHANGE_BYTES = 10_000_000


def _set_command_limits(cpu_seconds: int) -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_AS, (2_000_000_000, 2_000_000_000))
    resource.setrlimit(resource.RLIMIT_FSIZE, (20_000_000, 20_000_000))
    resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256))


class AgentTools:
    def __init__(
        self,
        root: str | pathlib.Path,
        checkpoints: CheckpointManager | None = None,
        protected_paths: list[str] | None = None,
        read_only_paths: list[str] | None = None,
        on_change: Callable[[str, bytes | None, bytes], bool | None] | None = None,
    ) -> None:
        self.root = pathlib.Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise AgentToolError("repository root must be a directory")
        self.files_changed: set[str] = set()
        self.checkpoints = checkpoints
        self.protected_paths = protected_paths or []
        self.read_only_paths = read_only_paths or []
        self.on_change = on_change

    def _path(self, value: Any, for_write: bool = False) -> pathlib.Path:
        if not isinstance(value, str) or not value:
            raise AgentToolError("path must be a non-empty string")
        relative = pathlib.Path(value)
        if relative.is_absolute() or ".." in relative.parts:
            raise AgentToolError("path must stay inside the repository")
        normalized = relative.as_posix()
        if (
            ".git" in relative.parts
            or "state" in relative.parts
            or ".sim" in relative.parts
            or _SECRET_PATH.search(normalized)
            or matches_path(normalized, self.protected_paths)
        ):
            raise AgentToolError("access to protected paths is denied")
        if for_write and matches_path(normalized, self.read_only_paths):
            raise AgentToolError("path is read-only by .sim/permissions.json")
        candidate = self.root / relative
        if for_write:
            current = candidate
            while current != self.root:
                if current.is_symlink():
                    raise AgentToolError("writing through symlinks is denied")
                current = current.parent
        target = candidate.resolve(strict=False)
        if not target.is_relative_to(self.root):
            raise AgentToolError("path must stay inside the repository")
        return target

    def read_file(self, path: str, start: int = 1, limit: int = 200) -> str:
        target = self._path(path)
        if not target.is_file():
            raise AgentToolError(f"not a regular file: {path}")
        if (
            isinstance(start, bool)
            or not isinstance(start, int)
            or isinstance(limit, bool)
            or not isinstance(limit, int)
            or start < 1
            or not 1 <= limit <= 1000
        ):
            raise AgentToolError("start must be positive and limit must be between 1 and 1000")
        if target.stat().st_size > 1_000_000:
            raise AgentToolError("file exceeds the 1 MB read limit")
        try:
            lines = target.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise AgentToolError("binary or non-UTF-8 files cannot be read") from exc
        return "\n".join(
            f"{line_number}: {line}"
            for line_number, line in enumerate(lines[start - 1 : start - 1 + limit], start)
        )

    def glob(self, pattern: str, limit: int = 200) -> list[str]:
        if not isinstance(pattern, str) or not pattern:
            raise AgentToolError("pattern must be a non-empty string")
        relative = pathlib.PurePosixPath(pattern)
        if relative.is_absolute() or ".." in relative.parts:
            raise AgentToolError("glob pattern must stay inside the repository")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise AgentToolError("glob limit must be between 1 and 200")
        matches = []
        for candidate in self.root.glob(pattern):
            try:
                resolved = candidate.resolve(strict=False)
                rel = candidate.relative_to(self.root)
            except (OSError, ValueError):
                continue
            if not resolved.is_relative_to(self.root):
                continue
            if (
                any(part in {".git", "state", ".sim"} for part in rel.parts)
                or _SECRET_PATH.search(rel.as_posix())
                or matches_path(rel.as_posix(), self.protected_paths)
            ):
                continue
            if candidate.is_file():
                matches.append(rel.as_posix())
        return sorted(matches)[:limit]

    def grep(self, pattern: str, path: str = ".", context: int = 0) -> str:
        if not isinstance(pattern, str) or not pattern:
            raise AgentToolError("pattern must be a non-empty string")
        if isinstance(context, bool) or not isinstance(context, int) or not 0 <= context <= 5:
            raise AgentToolError("context must be between 0 and 5")
        target = self.root if path == "." else self._path(path)
        if not target.exists():
            raise AgentToolError(f"path does not exist: {path}")
        rg = shutil.which("rg")
        if rg is None:
            raise AgentToolError("ripgrep is unavailable; refusing an unbounded fallback search")
        command = [
            rg, "--line-number", "--no-heading", "--color=never",
            "--max-columns=1000", "--max-columns-preview", "--max-count=5", "--max-filesize=1M",
            "--glob=!**/.git/**", "--glob=!**/state/**", "--glob=!**/pool.json",
            "--glob=!**/*.pem", "--glob=!**/*.key",
        ]
        if context:
            command.extend(["--context", str(context)])
        for protected in self.protected_paths:
            command.extend(["--glob", f"!{protected}"])
        command.extend(["--", pattern, path])
        try:
            result = subprocess.run(
                command,
                cwd=self.root,
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise AgentToolError("grep timed out after 10 seconds") from exc
        if result.returncode not in (0, 1):
            raise AgentToolError(f"grep failed: {result.stderr.strip()[:300]}")
        lines = result.stdout.splitlines()
        capped = lines[:100]
        safe = [_SECRET_VALUE.sub("[REDACTED]", line) for line in capped]
        output = "\n".join(safe)
        if len(lines) > len(capped) or len(output.encode("utf-8")) > 32_000:
            output = output.encode("utf-8")[:32_000].decode("utf-8", "ignore")
            output += "\n[grep output truncated]"
        return output or "no matches"

    def edit_file(self, path: str, old_string: str, new_string: str) -> str:
        target = self._path(path, for_write=True)
        if not target.is_file():
            raise AgentToolError(f"not an existing regular file: {path}")
        if not isinstance(old_string, str) or not old_string:
            raise AgentToolError("old_string must be non-empty text")
        if not isinstance(new_string, str):
            raise AgentToolError("new_string must be text")
        if target.stat().st_size > 1_000_000:
            raise AgentToolError("file exceeds the 1 MB edit limit")
        try:
            original = target.read_text(encoding="utf-8")
        except UnicodeDecodeError as exc:
            raise AgentToolError("binary or non-UTF-8 files cannot be edited") from exc
        count = original.count(old_string)
        if count != 1:
            excerpt = self._nearest_lines(original, old_string)
            detail = f"old_string must match exactly once; found {count}"
            if excerpt:
                detail += f"; nearest lines: {excerpt}"
            raise AgentToolError(detail)
        updated = original.replace(old_string, new_string, 1)
        if target.suffix == ".py":
            try:
                ast.parse(updated, filename=path)
            except SyntaxError as exc:
                raise AgentToolError(f"edit rejected; Python syntax error at line {exc.lineno}: {exc.msg}") from exc
        updated_bytes = updated.encode("utf-8")
        if self.on_change and self.on_change(path, original.encode("utf-8"), updated_bytes) is False:
            raise AgentToolError("change was not approved")
        operation = self.checkpoints.checkpoint([path]) if self.checkpoints else None
        self._atomic_replace(target, updated, target.stat().st_mode)
        if operation:
            self.checkpoints.commit(operation)
        self.files_changed.add(path)
        return f"updated {path}"

    @staticmethod
    def _nearest_lines(content: str, old_string: str) -> str:
        needles = [line.strip() for line in old_string.splitlines() if line.strip()]
        if not needles:
            return ""
        source = content.splitlines()
        scored = []
        for index, line in enumerate(source, 1):
            ratio = max(difflib.SequenceMatcher(None, line.strip(), needle).ratio() for needle in needles)
            if ratio >= 0.35:
                scored.append((ratio, index, line.strip()))
        best = sorted(scored, key=lambda row: (-row[0], row[1]))[:3]
        return " | ".join(f"{number}: {line[:120]}" for _, number, line in best)

    def write_file(self, path: str, content: str) -> str:
        target = self._path(path, for_write=True)
        if not isinstance(content, str):
            raise AgentToolError("content must be text")
        content_bytes = content.encode("utf-8")
        if len(content_bytes) > 1_000_000:
            raise AgentToolError("content exceeds the 1 MB write limit")
        if self.on_change and self.on_change(path, None, content_bytes) is False:
            raise AgentToolError("change was not approved")
        operation = self.checkpoints.checkpoint([path]) if self.checkpoints else None
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False
            ) as output:
                temporary = pathlib.Path(output.name)
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, 0o644)
            os.link(temporary, target)
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except FileExistsError as exc:
            raise AgentToolError(f"write_file only creates new files; already exists: {path}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        if operation:
            self.checkpoints.commit(operation)
        self.files_changed.add(path)
        return f"created {path}"

    def move_file(self, src: str, dst: str) -> str:
        source = self._path(src, for_write=True)
        destination = self._path(dst, for_write=True)
        if source == destination:
            raise AgentToolError("source and destination must be different paths")
        if not source.is_file():
            raise AgentToolError(f"not an existing regular file: {src}")
        if source.stat().st_size > _MAX_CHANGE_BYTES:
            raise AgentToolError("file exceeds the 10 MB move limit")
        if destination.exists() or destination.is_symlink():
            raise AgentToolError(f"move_file refuses to overwrite an existing path: {dst}")
        if not source.parent.is_dir():
            raise AgentToolError(f"source parent is not a directory: {src}")
        content = source.read_bytes()
        created_dirs = []
        parent = destination.parent
        while parent != self.root and not parent.exists():
            created_dirs.append(parent.relative_to(self.root).as_posix())
            parent = parent.parent
        if not parent.is_dir():
            raise AgentToolError(f"destination parent is not a directory: {dst}")
        created_dirs.reverse()
        if self.on_change:
            if self.on_change(src, content, b"") is False:
                raise AgentToolError(f"change was not approved: {src}")
            if self.on_change(dst, None, content) is False:
                raise AgentToolError(f"change was not approved: {dst}")
        operation = self.checkpoints.checkpoint([src, dst], created_dirs) if self.checkpoints else None
        try:
            for relative in created_dirs:
                (self.root / relative).mkdir()
            os.link(source, destination, follow_symlinks=False)
            source.unlink()
            for directory in {source.parent, destination.parent}:
                descriptor = os.open(directory, os.O_RDONLY)
                try:
                    os.fsync(descriptor)
                finally:
                    os.close(descriptor)
        except OSError as exc:
            if operation:
                self.checkpoints.undo()
            else:
                for relative in reversed(created_dirs):
                    directory = self.root / relative
                    if directory.is_dir() and not directory.is_symlink():
                        try:
                            directory.rmdir()
                        except OSError as cleanup_error:
                            if cleanup_error.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                                raise AgentToolError(
                                    f"move failed and could not clean up {relative}: {cleanup_error}"
                                ) from cleanup_error
            raise AgentToolError(f"could not move {src} to {dst}: {exc}") from exc
        if operation:
            self.checkpoints.commit(operation)
        self.files_changed.update((src, dst))
        return f"moved {src} to {dst}"

    def _skip_path(self, relative: pathlib.PurePath) -> bool:
        normalized = relative.as_posix()
        return (
            any(part in _SKIP_DIRS for part in relative.parts)
            or bool(_SECRET_PATH.search(normalized))
            or matches_path(normalized, self.protected_paths)
        )

    def _copy_ignore(self, directory: str, names: list[str]) -> set[str]:
        parent = pathlib.Path(directory)
        excluded = set()
        for name in names:
            relative = (parent / name).relative_to(self.root)
            if self._skip_path(relative):
                excluded.add(name)
        return excluded

    def _manifest(self, root: pathlib.Path) -> dict[str, tuple[int, str]]:
        found = {}
        for directory, dirs, files in os.walk(root, followlinks=False):
            base = pathlib.Path(directory)
            dirs[:] = [
                name for name in dirs
                if not self._skip_path((base / name).relative_to(root))
                and not (base / name).is_symlink()
            ]
            for name in files:
                path = base / name
                relative = path.relative_to(root)
                if self._skip_path(relative) or path.is_symlink() or not path.is_file():
                    continue
                digest = hashlib.sha256()
                with path.open("rb") as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b""):
                        digest.update(block)
                found[relative.as_posix()] = (path.stat().st_size, digest.hexdigest())
        return found

    def bash(self, command: str, timeout: int = 120, cwd: str = ".", _apply_changes: bool = True) -> str:
        if not isinstance(command, str) or not command.strip():
            raise AgentToolError("command must be non-empty text")
        if isinstance(timeout, bool) or not isinstance(timeout, int) or not 1 <= timeout <= 300:
            raise AgentToolError("timeout must be between 1 and 300 seconds")
        workdir = self._path(cwd)
        if not workdir.is_dir():
            raise AgentToolError("cwd must be a repository directory")
        if __package__ == "sim.agent":
            from .. import tools as sim_tools
        else:
            import tools as sim_tools

        refusal = sim_tools.guard({"name": "agent_bash", "args": {"command": command}})
        if refusal:
            raise AgentToolError(refusal)
        bwrap = shutil.which("bwrap", path="/usr/bin:/bin")
        if not bwrap:
            raise AgentToolError("bubblewrap is unavailable; refusing unsandboxed command execution")

        before = self._manifest(self.root)
        with tempfile.TemporaryDirectory(prefix="sim-agent-") as temp_dir:
            temporary = pathlib.Path(temp_dir)
            workspace = temporary / "workspace"
            try:
                shutil.copytree(self.root, workspace, symlinks=True, ignore=self._copy_ignore)
            except OSError as exc:
                raise AgentToolError(f"could not stage repository for sandbox: {exc}") from exc
            tmpdir = workspace / ".sim-agent-tmp"
            tmpdir.mkdir()
            relative_cwd = workdir.relative_to(self.root)
            sandbox_cwd = pathlib.PurePosixPath("/workspace", relative_cwd.as_posix())
            command_line = [
                bwrap, "--unshare-all", "--unshare-net", "--die-with-parent", "--new-session", "--clearenv",
            ]
            system_mounts = [
                pathlib.Path(base)
                for base in ("/usr", "/bin", "/lib", "/lib64", "/etc", "/opt")
                if pathlib.Path(base).exists()
            ]
            runtime_paths = []
            base_prefix = pathlib.Path(sys.base_prefix).resolve()
            if base_prefix.is_dir():
                runtime_paths.append(base_prefix)
            node_binary = shutil.which("node")
            if node_binary:
                runtime_paths.append(pathlib.Path(node_binary).resolve().parent.parent)
            mount_paths = [
                path for path in dict.fromkeys(runtime_paths)
                if not any(path.is_relative_to(system) for system in system_mounts)
            ]
            parents = {
                parent
                for path in mount_paths
                for parent in path.parents
                if parent != pathlib.Path("/")
                and not any(parent.is_relative_to(system) for system in system_mounts)
            }
            protected_mount_parents = sorted(
                {parent.parts[1] for parent in parents if len(parent.parts) > 1}
            )
            for parent_name in protected_mount_parents:
                command_line.extend(["--tmpfs", str(pathlib.Path("/", parent_name))])
            for parent in sorted(parents, key=lambda path: (len(path.parts), str(path))):
                if len(parent.parts) > 2:
                    command_line.extend(["--dir", str(parent)])
            for system in system_mounts:
                command_line.extend(["--ro-bind", str(system), str(system)])
            for path in mount_paths:
                command_line.extend(["--ro-bind", str(path), str(path)])
            command_line.extend(["--proc", "/proc", "--dev", "/dev"])
            for parent_name in protected_mount_parents:
                parent = pathlib.Path("/", parent_name)
                if parent.exists() and parent not in system_mounts:
                    command_line.extend(["--remount-ro", str(parent)])
            command_line.extend([
                "--dir", "/workspace",
                "--bind", str(workspace), "/workspace",
                "--dir", "/tmp",
                "--bind", str(tmpdir), "/tmp",
                "--chdir", str(sandbox_cwd),
                "--setenv", "HOME", "/tmp",
                "--setenv", "TMPDIR", "/tmp",
                "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
                "--setenv", "PATH",
                os.pathsep.join([*(str(path / "bin") for path in runtime_paths), "/usr/local/bin", "/usr/bin", "/bin"]),
                "/bin/bash", "--noprofile", "--norc", "-c", command,
            ])
            process = None
            captured = bytearray()
            output_truncated = False
            selector = selectors.DefaultSelector()
            try:
                process = subprocess.Popen(
                    command_line,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                    preexec_fn=lambda: _set_command_limits(timeout),
                )
                if process.stdout is not None:
                    selector.register(process.stdout, selectors.EVENT_READ)
                deadline = time.monotonic() + timeout
                while selector.get_map() or process.poll() is None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command_line, timeout)
                    for key, _ in selector.select(min(remaining, 0.2)):
                        chunk = os.read(key.fd, 8192)
                        if not chunk:
                            selector.unregister(key.fileobj)
                            continue
                        room = _MAX_OUTPUT - len(captured)
                        if room > 0:
                            captured.extend(chunk[:room])
                        if len(chunk) > room:
                            output_truncated = True
                exit_code = process.wait()
            except subprocess.TimeoutExpired as exc:
                if process is not None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                raise AgentToolError(f"command timed out after {timeout} seconds") from exc
            except OSError as exc:
                raise AgentToolError(f"could not start Bubblewrap command: {exc}") from exc
            finally:
                selector.close()
                if process is not None and process.stdout is not None:
                    process.stdout.close()

            after = self._manifest(workspace)
            deleted = sorted(set(before) - set(after))
            changed = sorted(path for path, metadata in after.items() if before.get(path) != metadata)
            if deleted:
                raise AgentToolError(
                    "sandbox command deleted repository files; no changes were applied: "
                    + ", ".join(deleted[:5])
                )
            if not _apply_changes:
                text = _SECRET_VALUE.sub("[REDACTED]", captured.decode("utf-8", "replace"))
                suffix = "\n[output truncated]" if output_truncated else ""
                updates = (
                    "\nverification changes discarded: " + ", ".join(changed)
                    if changed
                    else "\nverification made no file changes"
                )
                return f"exit_code={exit_code}\n{text}{suffix}{updates}"
            total = sum((workspace / path).stat().st_size for path in changed)
            if total > _MAX_CHANGE_BYTES:
                raise AgentToolError("sandbox changes exceed the 10 MB writeback limit; no changes were applied")
            for relative in changed:
                target = self._path(relative, for_write=True)
                source = workspace / relative
                if source.is_symlink() or not source.is_file():
                    raise AgentToolError(f"sandbox created a non-regular file; no changes applied: {relative}")
                if target.exists():
                    current = self._manifest(self.root).get(relative)
                    if current != before.get(relative):
                        raise AgentToolError(f"repository file changed concurrently; no changes applied: {relative}")
            self._apply_sandbox_changes(workspace, changed)
            text = _SECRET_VALUE.sub("[REDACTED]", captured.decode("utf-8", "replace"))
            suffix = "\n[output truncated]" if output_truncated else ""
            updates = f"\nfiles changed: {', '.join(changed)}" if changed else "\nfiles changed: none"
            return f"exit_code={exit_code}\n{text}{suffix}{updates}"

    def verify(self, command: str, timeout: int = 120, cwd: str = ".") -> dict[str, Any]:
        output = self.bash(command, timeout, cwd, _apply_changes=False)
        first_line, _, remainder = output.partition("\n")
        match = re.fullmatch(r"exit_code=(\d+)", first_line)
        if not match:
            raise AgentToolError("verification command returned an invalid sandbox result")
        passed = int(match.group(1)) == 0 and "verification changes discarded:" not in remainder
        return {"passed": passed, "output": output}

    def _apply_sandbox_changes(self, workspace: pathlib.Path, changed: list[str]) -> None:
        for relative in changed:
            target = self._path(relative, for_write=True)
            source = workspace / relative
            new_content = source.read_bytes()
            old_content = target.read_bytes() if target.is_file() else None
            if self.on_change and self.on_change(relative, old_content, new_content) is False:
                raise AgentToolError(f"change was not approved: {relative}")
        operation = self.checkpoints.checkpoint(changed) if changed and self.checkpoints else None
        for relative in changed:
            target = self._path(relative, for_write=True)
            source = workspace / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            self._atomic_replace_bytes(target, source.read_bytes(), source.stat().st_mode & 0o777)
            self.files_changed.add(relative)
        if operation:
            self.checkpoints.commit(operation)

    def execute(self, action: dict[str, Any]) -> str:
        from .parse import _validate_action

        if not isinstance(action, dict) or set(action) - {"name", "args", "id"}:
            raise AgentToolError("invalid tool action")
        validated = _validate_action(action)
        name, args = validated["name"], validated["args"]
        if name == "read_file":
            return self.read_file(**args)
        if name == "glob":
            return "\n".join(self.glob(**args)) or "no files"
        if name == "grep":
            return self.grep(**args)
        if name == "edit_file":
            return self.edit_file(**args)
        if name == "write_file":
            return self.write_file(**args)
        if name == "move_file":
            return self.move_file(**args)
        if name == "bash":
            return self.bash(**args)
        raise AgentToolError(f"tool is not executable: {name}")

    @staticmethod
    def _atomic_replace(target: pathlib.Path, content: str, mode: int) -> None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(
                "w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False
            ) as output:
                temporary = pathlib.Path(output.name)
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, mode)
            os.replace(temporary, target)
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _atomic_replace_bytes(target: pathlib.Path, content: bytes, mode: int) -> None:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile("wb", dir=target.parent, prefix=f".{target.name}.", delete=False) as output:
                temporary = pathlib.Path(output.name)
                output.write(content)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, mode)
            os.replace(temporary, target)
            directory = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)