"""Run local agent candidates in temporary Git worktrees."""
import difflib
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from typing import Any

from .checkpoints import CheckpointManager
from .permissions import load_rules
from .session import SessionStore
from .skills import list_skills
from .tools import AgentToolError, AgentTools


class BestOfNError(ValueError):
    pass


_SIM_ENTRY = pathlib.Path(__file__).resolve().parents[2] / "sim"


def _git(root: pathlib.Path, *args: str, input_data: bytes | None = None) -> bytes:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            input=input_data,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise BestOfNError(f"could not run git: {exc}") from exc
    if result.returncode:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise BestOfNError(f"git {' '.join(args[:2])} failed: {detail[:500]}")
    return result.stdout


def _safe_path(tools: AgentTools, relative: str) -> bool:
    try:
        target = tools._path(relative, for_write=True)
    except AgentToolError:
        return False
    current = target
    while current != tools.root:
        if current.is_symlink():
            return False
        current = current.parent
    return True


def _overlay_workspace(root: pathlib.Path, worktree: pathlib.Path, tools: AgentTools) -> None:
    changed = _git(root, "diff", "--name-only", "-z", "HEAD").decode("utf-8", "surrogateescape")
    tracked_paths = [path for path in changed.split("\0") if path and _safe_path(tools, path)]
    if tracked_paths:
        patch = _git(
            root,
            "diff",
            "--binary",
            "HEAD",
            "--",
            *[f":(literal){path}" for path in tracked_paths],
        )
        if patch:
            _git(worktree, "apply", "--binary", "-", input_data=patch)

    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z").decode(
        "utf-8", "surrogateescape"
    )
    for relative in untracked.split("\0"):
        if not relative or not _safe_path(tools, relative):
            continue
        source = root / relative
        if source.is_symlink() or not source.is_file():
            continue
        destination = worktree / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    sim_directory = root / ".sim"
    if sim_directory.is_symlink():
        raise BestOfNError(".sim must not be a symlink for best-of runs")
    if sim_directory.exists() and not sim_directory.is_dir():
        raise BestOfNError(".sim must be a directory for best-of runs")
    for name in ("permissions.json", "hooks.json", "mcp.json"):
        source = sim_directory / name
        if source.is_symlink():
            raise BestOfNError(f".sim/{name} must not be a symlink for best-of runs")
        if source.is_file():
            destination = worktree / ".sim" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    for name in list_skills(root):
        relative = pathlib.Path(".sim") / "skills" / name / "SKILL.md"
        source = root / relative
        destination = worktree / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def _diff(path: str, old: bytes | None, new: bytes) -> str:
    old_text = old.decode("utf-8", "replace") if old is not None else ""
    new_text = new.decode("utf-8", "replace")
    return "".join(
        difflib.unified_diff(
            old_text.splitlines(keepends=True),
            new_text.splitlines(keepends=True),
            fromfile=f"a/{path}" if old is not None else "/dev/null",
            tofile=f"b/{path}",
        )
    )


def _run_candidate(
    worktree: pathlib.Path,
    task_path: pathlib.Path,
    model: str,
    base_url: str | None,
    max_steps: int,
    max_wall_time: int,
    max_tokens: int,
    verify: str | None,
    mode: str,
    no_bash: bool,
) -> dict[str, Any]:
    command = [
        sys.executable,
        "-I",
        str(_SIM_ENTRY),
        "agent",
        "--headless",
        "--task",
        str(task_path),
        "--repo",
        str(worktree),
        "--model",
        model,
        "--route",
        "local",
        "--mode",
        mode,
        "--yes",
        "--max-steps",
        str(max_steps),
        "--max-wall-time",
        str(max_wall_time),
        "--max-tokens",
        str(max_tokens),
    ]
    if base_url:
        command.extend(["--model-base-url", base_url])
    if no_bash:
        command.append("--no-bash")
    if verify:
        command.extend(["--verify", verify])
    try:
        completed = subprocess.run(
            command,
            cwd=worktree,
            capture_output=True,
            text=True,
            timeout=max_wall_time + 60,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "candidate exceeded the configured wall-time limit"}
    output = completed.stdout.strip()
    try:
        result = json.loads(output)
    except json.JSONDecodeError:
        detail = completed.stderr.strip()[-1000:]
        return {
            "status": "error",
            "error": f"candidate returned invalid JSON (exit {completed.returncode}): {detail}",
        }
    if not isinstance(result, dict):
        return {"status": "error", "error": "candidate returned a non-object result"}
    return result


def run_best_of_n(
    root: pathlib.Path,
    task: str,
    count: int,
    model: str,
    base_url: str | None = None,
    max_steps: int = 30,
    max_wall_time: int = 900,
    max_tokens: int = 12_000,
    verify: str | None = None,
    mode: str = "default",
    no_bash: bool = False,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    candidate_runner: Callable[[pathlib.Path, pathlib.Path, int], dict[str, Any]] | None = None,
    interactive: bool | None = None,
) -> dict[str, Any]:
    if type(count) is not int or count < 2:
        raise BestOfNError("--best-of must be an integer of at least 2")
    repository = root.resolve(strict=True)
    task_file: pathlib.Path
    candidates: list[dict[str, Any]] = []
    worktrees: list[pathlib.Path] = []
    with tempfile.TemporaryDirectory(prefix="sim-best-of-") as temporary:
        temporary_root = pathlib.Path(temporary)
        task_file = temporary_root / "task.txt"
        task_file.write_text(task, encoding="utf-8")
        rules = load_rules(repository)
        parent_tools = AgentTools(
            repository,
            protected_paths=rules["protected_paths"],
            read_only_paths=rules["read_only_paths"],
        )
        try:
            _git(repository, "rev-parse", "--show-toplevel")
            for index in range(1, count + 1):
                worktree = temporary_root / f"candidate-{index}"
                _git(repository, "worktree", "add", "--detach", str(worktree), "HEAD")
                worktrees.append(worktree)
                _overlay_workspace(repository, worktree, parent_tools)
                if candidate_runner is None:
                    result = _run_candidate(
                        worktree,
                        task_file,
                        model,
                        base_url,
                        max_steps,
                        max_wall_time,
                        max_tokens,
                        verify,
                        mode,
                        no_bash,
                    )
                else:
                    result = candidate_runner(worktree, task_file, index)
                changed = result.get("files_changed", [])
                if not isinstance(changed, list) or not all(isinstance(path, str) for path in changed):
                    changed = []
                diffs = []
                for relative in sorted(set(changed)):
                    if not _safe_path(parent_tools, relative):
                        continue
                    candidate_path = worktree / relative
                    if candidate_path.is_symlink() or not candidate_path.is_file():
                        continue
                    original = repository / relative
                    old = original.read_bytes() if original.is_file() and not original.is_symlink() else None
                    diffs.append({"path": relative, "diff": _diff(relative, old, candidate_path.read_bytes())})
                candidates.append(
                    {
                        "index": index,
                        "status": result.get("status", "error"),
                        "answer": result.get("answer", ""),
                        "stop_reason": result.get("stop_reason"),
                        "files_changed": sorted(set(changed)),
                        "diffs": diffs,
                        "result": result,
                    }
                )

            if interactive is None:
                interactive = sys.stdin.isatty()
            if not interactive:
                return {"status": "candidates_ready", "candidates": candidates, "applied": False}
            if mode == "plan":
                return {"status": "plan_only", "candidates": candidates, "applied": False}
            for candidate in candidates:
                output_fn(
                    f"Candidate {candidate['index']}: {candidate['status']} "
                    f"({len(candidate['diffs'])} changed files)"
                )
                for item in candidate["diffs"]:
                    output_fn(item["diff"] or f"No textual diff for {item['path']}")
            choice = input_fn("Choose candidate number to apply, or press Enter to leave unchanged: ").strip()
            if not choice:
                return {"status": "candidates_ready", "candidates": candidates, "applied": False}
            try:
                selected_index = int(choice)
            except ValueError:
                return {"status": "selection_refused", "candidates": candidates, "applied": False}
            selected = next((item for item in candidates if item["index"] == selected_index), None)
            if selected is None:
                return {"status": "selection_refused", "candidates": candidates, "applied": False}
            changed = selected["files_changed"]
            if not changed:
                return {"status": "selected_no_changes", "candidates": candidates, "applied": False}

            session = SessionStore(repository)

            def approve(path: str, old: bytes | None, new: bytes) -> bool:
                preview = _diff(path, old, new)
                output_fn(preview or f"No textual diff for {path}")
                return input_fn(f"Apply candidate {selected_index} change to {path}? [y/N] ").strip().casefold() in {
                    "y",
                    "yes",
                }

            apply_tools = AgentTools(
                repository,
                CheckpointManager(repository, session.session_id),
                protected_paths=rules["protected_paths"],
                read_only_paths=rules["read_only_paths"],
                on_change=approve,
            )
            try:
                apply_tools._apply_sandbox_changes(worktrees[selected_index - 1], changed)
            except (AgentToolError, OSError) as exc:
                return {
                    "status": "apply_refused",
                    "reason": str(exc),
                    "candidates": candidates,
                    "applied": False,
                    "session_id": session.session_id,
                }
            return {
                "status": "candidate_applied",
                "candidates": candidates,
                "applied": True,
                "session_id": session.session_id,
                "files_changed": sorted(apply_tools.files_changed),
            }
        finally:
            for worktree in reversed(worktrees):
                _git(repository, "worktree", "remove", "--force", str(worktree))
