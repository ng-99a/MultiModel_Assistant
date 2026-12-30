"""Headless SIM agent command."""
import argparse
import json
import pathlib
import sys
from collections.abc import Sequence

from .best_of_n import BestOfNError, run_best_of_n
from .checkpoints import CheckpointManager
from .budget import CloudBudget
from .loop import AgentLoop, SYSTEM
from .modelio import ModelIO, ModelIOError
from .notes import system_prompt_with_notes
from .permissions import Permissions, PermissionsError, load_rules, sandbox_self_test
from .routing import RoutedModel, RoutingConfigError, load_routing_config
from .reviewer import LocalReviewer, model_family
from .session import SessionStore, SessionStoreError
from .tools import AgentToolError, AgentTools


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a local coding agent in headless mode")
    parser.add_argument("--headless", action="store_true", help="deny approval-required actions unless --yes is set")
    parser.add_argument("--task", help="UTF-8 file containing the task")
    parser.add_argument("--resume", metavar="ID", help="resume a saved session by ID")
    parser.add_argument("--session-id", help="choose the UUID for a new session")
    parser.add_argument("--repo", default=".", help="repository directory")
    parser.add_argument("--model", default="loyal", help="local/cloud model or pool[:task]")
    parser.add_argument(
        "--route",
        choices=("local", "hybrid", "cloud"),
        help="local-only, local with observable cloud escalation, or cloud-only",
    )
    parser.add_argument(
        "--model-base-url",
        help="endpoint override; non-loopback HTTPS requires a configured cloud model and --allow-cloud",
    )
    parser.add_argument(
        "--allow-cloud",
        action="store_true",
        help="opt in for this run to sending prompts, tool results, and session history to a cloud model",
    )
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
    parser.add_argument("--verify", help="run this command in the no-network sandbox after a final answer")
    parser.add_argument(
        "--reviewer",
        help="optional local model from a different configured family for read-only diff reviews",
    )
    parser.add_argument(
        "--best-of",
        type=int,
        metavar="N",
        help="run N local candidates in separate Git worktrees, then choose a diff to apply",
    )
    parser.add_argument("--dry-run-cloud", action="store_true", help="log cloud routing decisions without sending")
    args = parser.parse_args(argv)
    if args.resume and (args.task or args.session_id):
        parser.error("--resume cannot be combined with --task or --session-id")
    if not args.resume and not args.task:
        parser.error("a new session requires --task")
    if args.best_of is not None:
        if args.best_of < 2:
            parser.error("--best-of must be at least 2")
        if args.resume or args.session_id:
            parser.error("--best-of cannot be combined with --resume or --session-id")
        if args.route not in {None, "local"} or args.allow_cloud or args.dry_run_cloud:
            parser.error("--best-of is local-only and cannot be combined with cloud routing options")
        if args.reviewer:
            parser.error("--best-of cannot be combined with --reviewer")
    try:
        repo = pathlib.Path(args.repo).resolve(strict=True)
        if args.best_of is not None:
            task_path = pathlib.Path(args.task).resolve(strict=True)
            task = task_path.read_text(encoding="utf-8")
            local_model = ModelIO(args.model, base_url=args.model_base_url, repo_root=repo)
            if local_model.is_cloud:
                raise ModelIOError("--best-of requires a local model")
            result = run_best_of_n(
                repo,
                task,
                args.best_of,
                args.model,
                base_url=args.model_base_url,
                max_steps=args.max_steps,
                max_wall_time=args.max_wall_time,
                max_tokens=args.max_tokens,
                verify=args.verify,
                mode=args.mode,
                no_bash=args.no_bash,
            )
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["status"] in {"candidates_ready", "plan_only", "candidate_applied"} else 1
        routing_config = None if args.route == "local" else load_routing_config(repo)
        route = args.route or (routing_config.default_route if routing_config else "local")
        if args.reviewer and (
            route != "local" or args.allow_cloud or args.dry_run_cloud
        ):
            raise ModelIOError("--reviewer requires a local-only route")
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
        local_model = ModelIO(args.model, base_url=args.model_base_url, repo_root=repo)
        if local_model.is_cloud:
            raise ModelIOError(
                "select a local model with --model; cloud agent candidates are configured in .sim/routing.json"
            )
        if args.reviewer:
            reviewer_model = ModelIO(args.reviewer, repo_root=repo)
            if reviewer_model.is_cloud:
                raise ModelIOError("--reviewer requires a local model")
            if model_family(args.model) == model_family(args.reviewer):
                raise ModelIOError("--reviewer must belong to a different configured model family")
            local_model.review_enabled = True
            tools.reviewer = LocalReviewer(reviewer_model)
        model = local_model
        if route != "local":
            if routing_config is None:
                raise ModelIOError("routing configuration is unavailable")
            cloud_model = None
            unavailable = None
            if not args.allow_cloud and not args.dry_run_cloud:
                unavailable = "this run did not include --allow-cloud"
            else:
                try:
                    cloud_model = ModelIO(
                        "pool",
                        allow_cloud=True,
                        repo_root=repo,
                    )
                    cloud_model.request_guard = CloudBudget(
                        repo,
                        store.session_id,
                        routing_config.budgets,
                    )
                except ModelIOError as exc:
                    unavailable = str(exc)
            if route == "cloud" and cloud_model is None:
                raise ModelIOError(f"cloud-only route is unavailable: {unavailable}")
            model = RoutedModel(
                local_model,
                cloud_model,
                route,
                routing_config,
                session=store,
                saved_state=store.load_route_state() if args.resume else None,
                dry_run_cloud=args.dry_run_cloud,
                tools=tools,
                cloud_unavailable_reason=unavailable,
            )
        elif args.dry_run_cloud:
            raise ModelIOError("--dry-run-cloud requires --route hybrid or --route cloud")
        if getattr(model, "active_route", "local") == "cloud":
            print(
                "Cloud route active: task history and tool results may be sent to eligible providers; "
                "privacy and routing policy checks remain enabled.",
                file=sys.stderr,
            )
        result = AgentLoop(
            model,
            tools,
            permissions,
            max_steps=args.max_steps,
            max_wall_time=args.max_wall_time,
            max_tokens=args.max_tokens,
            session=store,
            history=history,
            system_prompt=system_prompt_with_notes(
                repo,
                SYSTEM,
                reviewer_available=bool(args.reviewer),
            ),
            verify_command=args.verify,
        ).run(task)
        if isinstance(model, RoutedModel):
            result["routing"] = store.load_route_state()
    except (
        OSError,
        UnicodeError,
        AgentToolError,
        ModelIOError,
        BestOfNError,
        PermissionsError,
        RoutingConfigError,
        SessionStoreError,
        ValueError,
    ) as exc:
        print(json.dumps({"status": "error", "stop_reason": "setup_error", "error": str(exc)}))
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "completed" else 1
