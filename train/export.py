"""Export one explicitly approved, locally verified agent session for training.

python3 -I train/export.py --repo . --session ID --confirm-non-private --verify "pytest -q"
"""
import argparse
import fcntl
import hashlib
import json
import os
import pathlib
import stat
import sys
import time
from collections.abc import Callable
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sim import pool
from sim.agent.session import SessionStore, SessionStoreError
from sim.agent.tools import AgentToolError, AgentTools
from train.data import TrainingDataError, mask_tool_outputs, redact_secrets, validate_public_messages


class ExportError(ValueError):
    pass


def _output_path(root: pathlib.Path, output: str | pathlib.Path | None) -> pathlib.Path:
    state = root / "state"
    training = state / "training"
    for directory in (state, training):
        if directory.is_symlink():
            raise ExportError("training output directories must not be symlinks")
        directory.mkdir(mode=0o700, exist_ok=True)
        if not directory.resolve().is_relative_to(root):
            raise ExportError("training output must stay inside the repository")
    os.chmod(training, 0o700)
    target = pathlib.Path(output) if output is not None else training / "trajectories.jsonl"
    if not target.is_absolute():
        target = root / target
    target = target.absolute()
    parent = target.parent
    current = root
    try:
        relative_parent = parent.relative_to(root)
    except ValueError as exc:
        raise ExportError("training output must stay inside the repository") from exc
    for part in relative_parent.parts:
        current = current / part
        if current.is_symlink():
            raise ExportError("training output path must not use symlinks")
        if not current.exists():
            current.mkdir(mode=0o700)
    if not parent.resolve().is_relative_to(training.resolve()):
        raise ExportError("training output must stay under state/training")
    if target.is_symlink():
        raise ExportError("training output file must not be a symlink")
    return target


def _append_record(path: pathlib.Path, record: dict[str, Any]) -> None:
    flags = os.O_RDWR | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ExportError("training output must be a single-link regular file")
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "r+", encoding="utf-8") as existing:
            fd = -1
            for line_number, line in enumerate(existing, 1):
                try:
                    prior = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ExportError(f"training output has invalid JSON at line {line_number}") from exc
                if isinstance(prior, dict) and prior.get("session_id") == record["session_id"]:
                    raise ExportError("this session has already been exported")
            existing.seek(0, os.SEEK_END)
            existing.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
            existing.flush()
            os.fsync(existing.fileno())
    finally:
        if fd >= 0:
            os.close(fd)


def export_session(
    repo: str | pathlib.Path,
    session_id: str,
    verify_command: str,
    *,
    confirm_non_private: bool = False,
    output: str | pathlib.Path | None = None,
    verifier: Callable[[str], dict[str, Any]] | None = None,
) -> pathlib.Path:
    if not confirm_non_private:
        raise ExportError("explicit --confirm-non-private approval is required")
    if not isinstance(verify_command, str) or not verify_command.strip():
        raise ExportError("a local --verify command is required")
    root = pathlib.Path(repo).resolve(strict=True)
    if not root.is_dir():
        raise ExportError("repository root must be a directory")

    store = SessionStore(root, session_id, create=False)
    source_messages = store.load()
    redacted_messages, redactions = redact_secrets(source_messages)
    messages = validate_public_messages(redacted_messages)
    masked_messages, masked_count = mask_tool_outputs(messages)

    verify = verifier or AgentTools(root).verify
    test_result = verify(verify_command)
    if not isinstance(test_result, dict) or type(test_result.get("passed")) is not bool:
        raise ExportError("verification returned an invalid result")
    if not test_result["passed"]:
        raise ExportError("verification failed; trajectory was not exported")

    record = {
        "schema": 1,
        "session_id": session_id,
        "privacy_review": "user-confirmed-non-private",
        "secret_scan": "passed",
        "secret_redactions": redactions,
        "tool_outputs_masked": masked_count,
        "verification": {
            "passed": True,
            "command_sha256": hashlib.sha256(verify_command.encode("utf-8")).hexdigest(),
            "recorded_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        },
        "messages": masked_messages,
    }
    encoded = json.dumps(record, ensure_ascii=False, sort_keys=True)
    if pool.SECRET.search(encoded) or pool.PRIVATE.search(encoded) or pool.PROTECTED_PATH.search(encoded):
        raise ExportError("export failed its final privacy scan")
    target = _output_path(root, output)
    _append_record(target, record)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export one non-private, locally verified agent session")
    parser.add_argument("--repo", default=".", help="repository containing the session")
    parser.add_argument("--session", required=True, help="session UUID to export")
    parser.add_argument("--confirm-non-private", action="store_true", help="confirm this session contains no private data")
    parser.add_argument("--verify", required=True, help="test command run in the existing no-network sandbox")
    parser.add_argument("--out", help="output JSONL path under repo/state/training")
    args = parser.parse_args(argv)
    try:
        output = export_session(
            args.repo,
            args.session,
            args.verify,
            confirm_non_private=args.confirm_non_private,
            output=args.out,
        )
    except (AgentToolError, ExportError, SessionStoreError, TrainingDataError, OSError) as exc:
        parser.exit(1, f"trajectory export refused: {exc}\n")
    print(f"exported session {args.session} to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
