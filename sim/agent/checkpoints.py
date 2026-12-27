"""Durable per-operation snapshots and undo for agent file changes."""
import json
import errno
import fcntl
import os
import pathlib
import re
import stat
import uuid
from typing import Any


_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")


def _trim_incomplete_tail(fd: int) -> None:
    size = os.lseek(fd, 0, os.SEEK_END)
    if not size:
        return
    os.lseek(fd, size - 1, os.SEEK_SET)
    if os.read(fd, 1) == b"\n":
        return
    position = size
    while position:
        start = max(0, position - 8192)
        os.lseek(fd, start, os.SEEK_SET)
        chunk = os.read(fd, position - start)
        newline = chunk.rfind(b"\n")
        if newline >= 0:
            os.ftruncate(fd, start + newline + 1)
            os.lseek(fd, 0, os.SEEK_END)
            return
        position = start
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_END)


class CheckpointError(ValueError):
    pass


class CheckpointManager:
    def __init__(self, root: str | pathlib.Path, session_id: str) -> None:
        self.root = pathlib.Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise CheckpointError("checkpoint root must be a directory")
        if not _SESSION_ID.fullmatch(session_id):
            raise CheckpointError("checkpoint session ID must be a UUID")
        self.directory = self.root / ".sim" / "checkpoints" / session_id
        self.snapshots = self.directory / "snapshots"
        self.journal = self.directory / "journal.jsonl"

    def checkpoint(self, paths: list[str], created_dirs: list[str] | None = None) -> str:
        unique = sorted(set(paths))
        if not unique:
            raise CheckpointError("cannot checkpoint an empty change set")
        directories = sorted(set(created_dirs or []), key=lambda path: (path.count("/"), path))
        for relative in directories:
            target = self._target(relative)
            if target.exists() or target.is_symlink():
                raise CheckpointError(f"directory already exists: {relative}")
        operation_id = str(uuid.uuid4())
        operation_dir = self.snapshots / operation_id
        entries = []
        total_size = 0
        self._ensure_directory(operation_dir)
        for value in unique:
            target = self._target(value)
            exists = target.exists()
            if target.is_symlink() or exists and not target.is_file():
                raise CheckpointError(f"cannot checkpoint a non-regular file: {value}")
            entry: dict[str, Any] = {"path": value, "existed": exists}
            if exists:
                data = target.read_bytes()
                total_size += len(data)
                if total_size > 20_000_000:
                    raise CheckpointError("checkpoint snapshots exceed the 20 MB limit")
                backup = operation_dir / pathlib.Path(value)
                self._ensure_directory(backup.parent)
                self._write_file(backup, data, target.stat().st_mode & 0o777)
                entry.update(
                    backup=backup.relative_to(self.root).as_posix(),
                    mode=target.stat().st_mode & 0o777,
                )
            entries.append(entry)
        event = {"operation": operation_id, "state": "prepared", "entries": entries}
        if directories:
            event["created_dirs"] = directories
        self._append_event(event)
        return operation_id

    def commit(self, operation_id: str) -> None:
        if not _SESSION_ID.fullmatch(operation_id):
            raise CheckpointError("checkpoint operation ID must be a UUID")
        self._append_event({"operation": operation_id, "state": "committed"})

    def undo(self) -> str | None:
        events = self._read_events()
        operations: dict[str, dict[str, Any]] = {}
        for event in events:
            if event.get("state") == "prepared":
                operations[event["operation"]] = event
            elif event.get("operation") in operations:
                operations[event["operation"]]["state"] = event.get("state")
        pending = [
            (operation_id, operation)
            for operation_id, operation in operations.items()
            if operation.get("state") != "undone"
        ]
        if not pending:
            return None
        operation_id, operation = pending[-1]
        self._append_event({"operation": operation_id, "state": "undoing"})
        for entry in reversed(operation["entries"]):
            target = self._target(entry["path"])
            if entry["existed"]:
                backup = self._target(entry["backup"])
                if not backup.is_file() or backup.is_symlink():
                    raise CheckpointError(f"checkpoint backup is missing: {entry['path']}")
                self._ensure_directory(target.parent)
                self._replace_file(target, backup.read_bytes(), entry["mode"])
            elif target.exists() or target.is_symlink():
                if target.is_symlink() or not target.is_file():
                    raise CheckpointError(f"cannot undo non-regular file: {entry['path']}")
                target.unlink()
                self._sync_directory(target.parent)
        for relative in reversed(operation.get("created_dirs", [])):
            directory = self._target(relative)
            if directory.is_symlink():
                raise CheckpointError(f"cannot remove created checkpoint directory through symlink: {relative}")
            if directory.is_dir():
                try:
                    directory.rmdir()
                except OSError as exc:
                    if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                        raise CheckpointError(f"could not remove created directory {relative}: {exc}") from exc
        self._append_event({"operation": operation_id, "state": "undone"})
        return operation_id

    def _target(self, relative: str) -> pathlib.Path:
        if not isinstance(relative, str) or not relative:
            raise CheckpointError("checkpoint paths must be non-empty strings")
        value = pathlib.PurePosixPath(relative)
        if value.is_absolute() or ".." in value.parts:
            raise CheckpointError(f"unsafe checkpoint path: {relative}")
        target = self.root.joinpath(*value.parts)
        current = target
        while current != self.root:
            if current.is_symlink():
                raise CheckpointError(f"checkpoint paths cannot traverse symlinks: {relative}")
            current = current.parent
        if not target.resolve(strict=False).is_relative_to(self.root):
            raise CheckpointError(f"checkpoint path escapes repository: {relative}")
        return target

    def _ensure_directory(self, directory: pathlib.Path) -> None:
        relative = directory.relative_to(self.root)
        current = self.root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise CheckpointError(f"checkpoint directory is a symlink: {current}")
            current.mkdir(mode=0o700, exist_ok=True)
            if not current.resolve().is_relative_to(self.root):
                raise CheckpointError("checkpoint directory escapes repository")
            if current != self.root / ".sim":
                os.chmod(current, 0o700)

    def _append_event(self, event: dict[str, Any]) -> None:
        self._ensure_directory(self.directory)
        if self.journal.exists():
            info = self.journal.stat(follow_symlinks=False)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise CheckpointError("checkpoint journal must be a single-link regular file")
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        encoded = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        try:
            fd = os.open(self.journal, flags, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                os.close(fd)
                raise CheckpointError("checkpoint journal must be a single-link regular file")
            os.fchmod(fd, 0o600)
            _trim_incomplete_tail(fd)
            with os.fdopen(fd, "ab") as output:
                output.write(encoded)
                output.flush()
                os.fsync(output.fileno())
            self._sync_directory(self.directory)
        except OSError as exc:
            raise CheckpointError(f"could not persist checkpoint journal: {exc}") from exc

    def _read_events(self) -> list[dict[str, Any]]:
        self._validate_storage()
        if not self.journal.exists():
            return []
        info = self.journal.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise CheckpointError("checkpoint journal must be a single-link regular file")
        try:
            with self.journal.open(encoding="utf-8") as source:
                lines = source.readlines()
        except OSError as exc:
            raise CheckpointError(f"checkpoint journal is invalid: {exc}") from exc
        events = []
        for line_number, line in enumerate(lines, 1):
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError as exc:
                if line_number == len(lines) and not line.endswith("\n"):
                    break
                raise CheckpointError(f"checkpoint journal is invalid at line {line_number}") from exc
        known: dict[str, str] = {}
        for event in events:
            if not isinstance(event, dict):
                raise CheckpointError("checkpoint journal contains an invalid event")
            operation_id, state = event.get("operation"), event.get("state")
            if not isinstance(operation_id, str) or not _SESSION_ID.fullmatch(operation_id):
                raise CheckpointError("checkpoint journal contains an invalid operation ID")
            if state == "prepared":
                entries = event.get("entries")
                created_dirs = event.get("created_dirs", [])
                if (
                    operation_id in known
                    or not isinstance(entries, list)
                    or not entries
                    or not isinstance(created_dirs, list)
                    or not all(isinstance(path, str) and path for path in created_dirs)
                ):
                    raise CheckpointError("checkpoint journal contains an invalid prepared operation")
                for path in created_dirs:
                    self._target(path)
                for entry in entries:
                    if not isinstance(entry, dict) or set(entry) not in (
                        {"path", "existed"},
                        {"path", "existed", "backup", "mode"},
                    ):
                        raise CheckpointError("checkpoint journal contains an invalid snapshot entry")
                    if not isinstance(entry.get("path"), str) or not entry["path"]:
                        raise CheckpointError("checkpoint journal contains an invalid snapshot path")
                    if not isinstance(entry.get("existed"), bool):
                        raise CheckpointError("checkpoint journal contains an invalid snapshot state")
                    if entry["existed"] and (
                        not isinstance(entry.get("backup"), str)
                        or not isinstance(entry.get("mode"), int)
                        or isinstance(entry.get("mode"), bool)
                        or not 0 <= entry["mode"] <= 0o777
                    ):
                        raise CheckpointError("checkpoint journal contains invalid backup metadata")
                known[operation_id] = state
            elif state in {"committed", "undoing", "undone"} and operation_id in known:
                known[operation_id] = state
            else:
                raise CheckpointError("checkpoint journal contains an invalid state transition")
        return events

    def _validate_storage(self) -> None:
        for directory in (
            self.root / ".sim",
            self.root / ".sim" / "checkpoints",
            self.directory,
        ):
            if directory.is_symlink():
                raise CheckpointError(f"checkpoint storage must not be a symlink: {directory}")
            if directory.exists() and (
                not directory.is_dir() or not directory.resolve().is_relative_to(self.root)
            ):
                raise CheckpointError(f"checkpoint storage is invalid: {directory}")

    @classmethod
    def _write_file(cls, target: pathlib.Path, data: bytes, mode: int) -> None:
        cls._ensure_parent(target)
        temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            fd = os.open(temporary, flags, mode)
            with os.fdopen(fd, "wb") as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary, mode)
            os.replace(temporary, target)
            cls._sync_directory(target.parent)
        finally:
            temporary.unlink(missing_ok=True)

    @classmethod
    def _replace_file(cls, target: pathlib.Path, data: bytes, mode: int) -> None:
        if target.is_symlink():
            raise CheckpointError(f"cannot restore through symlink: {target}")
        cls._write_file(target, data, mode)

    @staticmethod
    def _ensure_parent(target: pathlib.Path) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _sync_directory(directory: pathlib.Path) -> None:
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
