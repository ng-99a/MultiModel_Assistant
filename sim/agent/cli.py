"""Headless SIM agent command."""
import argparse
import json
import pathlib
import sys
from collections.abc import Sequence

from .checkpoints import CheckpointManager
from .loop import AgentLoop, SYSTEM
from .modelio import ModelIO, ModelIOError
from .notes import system_prompt_with_notes
from .permissions import Permissions, PermissionsError, load_rules, sandbox_self_test
from .session import SessionStore, SessionStoreError
from .tools import AgentToolError, AgentTools


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a local coding agent in headless mode")
    parser.add_argument("--headless", action="store_true", help="deny approval-required actions unless --yes is set")
    parser.add_argument("--task", help="UTF-8 file containing the task")
    parser.add_argument("--resume", metavar="ID", help="resume a saved session by ID")
    parser.add_argument("--session-id", help="choose the UUID for a new session")
    parser.add_argument("--repo", default=".", help="repository directory")
    parser.add_argument("--model", default="loyal", help="configured local model")
    parser.add_argument("--model-base-url", help="loopback OpenAI-compatible endpoint override")
    parser.add_argument("--no-bash", action="store_true", help="deny the bash tool")
    parser.add_argument("--yes", action="store_true", help="approve write and command tools")
    parser.add_argument(
        "--mode",
        choices=("plan", "default", "accept-edits", "sandbox-auto"),
        default="default",
        help="permission policy",
    )
    parser.add_argument("--max-steps", type=int, default=30)
    parser.add_argument("--max-wall-time", type=int, default=900)
    parser.add_argument("--max-tokens", type=int, default=12_000)
    args = parser.parse_args(argv)
    if args.resume and (args.task or args.session_id):
        parser.error("--resume cannot be combined with --task or --session-id")
    if not args.resume and not args.task:
        parser.error("a new session requires --task")
    try:
        repo = pathlib.Path(args.repo).resolve(strict=True)
        store = SessionStore(
            repo,
            args.resume or args.session_id,
            create=not bool(args.resume),
        )
        print(f"session_id={store.session_id}", file=sys.stderr)
        rules = load_rules(repo)
        if args.no_bash:
            rules["deny_tools"].append("bash")
        sandbox_verified = False
        if args.mode == "sandbox-auto":
            sandbox_verified, reason = sandbox_self_test()
            if not sandbox_verified:
                raise PermissionsError(f"sandbox-auto refused to start: {reason}")
        permissions = Permissions(
            yes=args.yes,
            mode=args.mode,
            rules=rules,
            sandbox_verified=sandbox_verified,
        )
        tools = AgentTools(
            repo,
            CheckpointManager(repo, store.session_id),
            protected_paths=permissions.protected_paths,
            read_only_paths=permissions.read_only_paths,
        )
        task = None
        history = None
        if args.resume:
            history = store.load()
        else:
            task_path = pathlib.Path(args.task).resolve(strict=True)
            task = task_path.read_text(encoding="utf-8")
        model = ModelIO(args.model, base_url=args.model_base_url)
        result = AgentLoop(
            model,
            tools,
            permissions,
            max_steps=args.max_steps,
            max_wall_time=args.max_wall_time,
            max_tokens=args.max_tokens,
            session=store,
            history=history,
            system_prompt=system_prompt_with_notes(repo, SYSTEM),
        ).run(task)
    except (
        OSError,
        UnicodeError,
        AgentToolError,
        ModelIOError,
        PermissionsError,
        SessionStoreError,
        ValueError,
    ) as exc:
        print(json.dumps({"status": "error", "stop_reason": "setup_error", "error": str(exc)}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "completed" else 1
