"""SIM agent adapter for the task benchmark."""
import argparse
import errno
import json
import os
import pathlib
import subprocess
import sys
import uuid


REPO = pathlib.Path(__file__).resolve().parents[3]


def _safe_parent(path: pathlib.Path, root: pathlib.Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    current = path.parent
    while current != root:
        if current.is_symlink():
            return False
        current = current.parent
    return True


def _remove_owned(path: pathlib.Path, root: pathlib.Path) -> None:
    if not _safe_parent(path, root):
        raise RuntimeError(f"refusing cleanup outside the work directory: {path}")
    if path.is_symlink() or path.is_file():
        path.unlink()
        return
    if not path.exists():
        return
    if not path.is_dir():
        raise RuntimeError(f"refusing cleanup of a non-regular path: {path}")
    with os.scandir(path) as entries:
        for entry in entries:
            _remove_owned(path / entry.name, root)
    path.rmdir()


def _cleanup(root: pathlib.Path, session_id: str, preexisting: set[str]) -> None:
    session = root / "state" / "sessions" / f"{session_id}.jsonl"
    route_state = root / "state" / "sessions" / f"{session_id}.routing.json"
    checkpoint = root / ".sim" / "checkpoints" / session_id
    _remove_owned(session, root)
    _remove_owned(route_state, root)
    _remove_owned(checkpoint, root)
    for relative in (
        "state/sessions",
        "state",
        ".sim/checkpoints",
        ".sim",
    ):
        if relative in preexisting:
            continue
        directory = root / relative
        if not _safe_parent(directory, root) or directory.is_symlink():
            raise RuntimeError(f"refusing cleanup of unsafe benchmark metadata directory: {directory}")
        if directory.is_dir():
            try:
                directory.rmdir()
            except OSError as exc:
                if exc.errno not in {errno.ENOTEMPTY, errno.EEXIST}:
                    raise RuntimeError(f"could not remove benchmark metadata directory {directory}: {exc}") from exc


def run(prompt_file: pathlib.Path, workdir: pathlib.Path) -> int:
    root = workdir.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("workdir must be a directory")
    task = prompt_file.resolve(strict=True)
    session_id = str(uuid.uuid4())
    session_path = root / "state" / "sessions" / f"{session_id}.jsonl"
    checkpoint_path = root / ".sim" / "checkpoints" / session_id
    for path in (session_path, checkpoint_path):
        if not _safe_parent(path, root):
            raise ValueError("agent metadata paths must not traverse symlinks")
        if path.exists() or path.is_symlink():
            raise ValueError("generated agent session ID already exists")
    metadata_dirs = ("state", "state/sessions", ".sim", ".sim/checkpoints")
    preexisting = {
        relative for relative in metadata_dirs
        if (root / relative).exists() or (root / relative).is_symlink()
    }
    max_turns = int(os.environ.get("BENCH_MAX_TURNS", "30"))
    max_tokens = int(os.environ.get("BENCH_MAX_TOKENS", "12000"))
    max_wall_time = int(os.environ.get("BENCH_MAX_WALL_TIME", "900"))
    if not 1 <= max_turns <= 1000 or not 1 <= max_tokens <= 100_000 or not 1 <= max_wall_time <= 86_400:
        raise ValueError("benchmark limits are outside their supported ranges")
    model = os.environ.get("BENCH_MODEL", "loyal")
    command = [
        sys.executable,
        "-I",
        str(REPO / "sim"),
        "agent",
        "--headless",
        "--yes",
        "--task",
        str(task),
        "--repo",
        str(root),
        "--model",
        model,
        "--session-id",
        session_id,
        "--max-steps",
        str(max_turns),
        "--max-wall-time",
        str(max_wall_time),
        "--max-tokens",
        str(max_tokens),
    ]
    base_url = os.environ.get("BENCH_BASE")
    if base_url:
        command.extend(["--model-base-url", base_url])
    route = os.environ.get("BENCH_ROUTE")
    if route:
        command.extend(["--route", route])
    reviewer = os.environ.get("BENCH_REVIEWER")
    if reviewer:
        command.extend(["--reviewer", reviewer])
    if os.environ.get("BENCH_ALLOW_CLOUD") == "1":
        command.append("--allow-cloud")
    if os.environ.get("BENCH_DRY_RUN_CLOUD") == "1":
        command.append("--dry-run-cloud")
    if os.environ.get("BENCH_ALLOW_BASH") != "1":
        command.append("--no-bash")

    try:
        result = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=max_wall_time + 60,
            check=False,
        )
        try:
            summary = json.loads(result.stdout)
        except json.JSONDecodeError as exc:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(f"sim agent did not return a JSON summary: {detail[-500:]}") from exc
    finally:
        _cleanup(root, session_id, preexisting)

    if not isinstance(summary, dict) or summary.get("status") not in {"completed", "stopped"}:
        detail = summary.get("error", summary) if isinstance(summary, dict) else summary
        raise RuntimeError(f"sim agent failed: {detail}")
    answer = summary.get("answer")
    if not isinstance(answer, str):
        raise RuntimeError("sim agent summary has no text answer")
    metrics_path = os.environ.get("BENCH_METRICS")
    if metrics_path:
        metrics = {
            "model": model,
            "status": summary["status"],
            "stop_reason": summary.get("stop_reason"),
            "steps": summary.get("steps", 0),
            "tokens": summary.get("tokens", 0),
            "local_tokens": summary.get("local_tokens", 0),
            "cloud_tokens": summary.get("cloud_tokens", 0),
            "tools_used": summary.get("tools_used", []),
            "errors": summary.get("errors", {}),
            "max_estimated_prompt_tokens": summary.get("max_estimated_prompt_tokens", 0),
            "max_reported_prompt_tokens": summary.get("max_reported_prompt_tokens", 0),
            "context_estimate_exceeded": summary.get("context_estimate_exceeded", False),
            "token_limit_phase": summary.get("token_limit_phase"),
            "repeated_action_same_result": summary.get("repeated_action_same_result", 0),
            "model_error_cause": summary.get("model_error_cause"),
            "routing": summary.get("routing"),
        }
        pathlib.Path(metrics_path).write_text(json.dumps(metrics), encoding="utf-8")
    print(answer)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt-file", required=True)
    parser.add_argument("--workdir", required=True)
    args = parser.parse_args()
    try:
        return run(pathlib.Path(args.prompt_file), pathlib.Path(args.workdir))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"sim agent benchmark adapter: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
