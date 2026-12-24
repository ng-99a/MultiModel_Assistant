"""Append-only, secret-redacting persistence for agent conversation messages."""
import json
import fcntl
import os
import pathlib
import re
import stat
import uuid
from typing import Any

if __package__ == "sim.agent":
    from .. import pool
else:
    import pool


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


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return pool.SECRET.sub("[REDACTED]", value)
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, dict):
        return {
            pool.SECRET.sub("[REDACTED]", key) if isinstance(key, str) else key: _redact(item)
            for key, item in value.items()
        }
    return value


class SessionStoreError(ValueError):
    pass


class SessionStore:
    def __init__(
        self,
        root: str | pathlib.Path,
        session_id: str | None = None,
        create: bool = True,
    ) -> None:
        self.root = pathlib.Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise SessionStoreError("session root must be a directory")
        self.session_id = session_id or str(uuid.uuid4())
        if not _SESSION_ID.fullmatch(self.session_id):
            raise SessionStoreError("session ID must be a UUID")
        self.directory = self.root / "state" / "sessions"
        self.path = self.directory / f"{self.session_id}.jsonl"
        self._prepare_directory()
        if self.path.is_symlink():
            raise SessionStoreError("session file must not be a symlink")
        if not self.path.exists():
            if not create:
                raise SessionStoreError(f"session does not exist: {self.session_id}")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            try:
                fd = os.open(self.path, flags, 0o600)
                os.close(fd)
            except FileExistsError:
                pass
        info = self.path.stat(follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise SessionStoreError("session file must be a single-link regular file")
        os.chmod(self.path, 0o600)

    def _prepare_directory(self) -> None:
        state = self.root / "state"
        for directory in (state, self.directory):
            if directory.is_symlink():
                raise SessionStoreError("session directories must not be symlinks")
            directory.mkdir(mode=0o700, exist_ok=True)
            if not directory.resolve().is_relative_to(self.root):
                raise SessionStoreError("session directory must stay inside the repository")
        os.chmod(self.directory, 0o700)

    def append(self, message: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(message, dict):
            raise SessionStoreError("session messages must be objects")
        safe_message = _redact(message)
        encoded = (json.dumps(safe_message, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        flags = os.O_RDWR | os.O_APPEND | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(self.path, flags, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                os.close(fd)
                raise SessionStoreError("session file must be a single-link regular file")
            os.fchmod(fd, 0o600)
            _trim_incomplete_tail(fd)
            with os.fdopen(fd, "ab") as output:
                output.write(encoded)
                output.flush()
                os.fsync(output.fileno())
        except OSError as exc:
            raise SessionStoreError(f"could not append session message: {exc}") from exc
        return safe_message

    def load(self) -> list[dict[str, Any]]:
        messages = []
        flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        try:
            fd = os.open(self.path, flags)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                os.close(fd)
                raise SessionStoreError("session file must be a single-link regular file")
            with os.fdopen(fd, "r", encoding="utf-8") as source:
                lines = source.readlines()
                for line_number, line in enumerate(lines, 1):
                    try:
                        message = json.loads(line)
                    except json.JSONDecodeError as exc:
                        if line_number == len(lines) and not line.endswith("\n"):
                            break
                        raise SessionStoreError(
                            f"invalid session JSON at line {line_number}"
                        ) from exc
                    if not isinstance(message, dict):
                        raise SessionStoreError(f"invalid session message at line {line_number}")
                    messages.append(message)
        except OSError as exc:
            raise SessionStoreError(f"could not load session: {exc}") from exc
        return messages
