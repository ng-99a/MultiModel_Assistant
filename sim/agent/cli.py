"""Headless SIM agent command."""
import argparse
import json
import pathlib
from collections.abc import Sequence

from .loop import AgentLoop
from .modelio import ModelIO, ModelIOError
from .permissions import Permissions
from .tools import AgentToolError, AgentTools


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a local coding agent in headless mode")
    parser.add_argument("--headless", action="store_true", help="deny approval-required actions unless --yes is set")
    parser.add_argument("--task", required=True, help="UTF-8 file containing the task")
    parser.add_argument("--repo", default=".", help="repository directory")
    parser.add_argument("--model", default="qwen3:8b", help="configured local model")
    parser.add_argument("--yes", action="store_true", help="approve write and command tools")
    parser.add_argument("--max-steps", type=int, default=30)
    parser.add_argument("--max-wall-time", type=int, default=900)
    parser.add_argument("--max-tokens", type=int, default=12_000)
    args = parser.parse_args(argv)
    try:
        task_path = pathlib.Path(args.task).resolve(strict=True)
        task = task_path.read_text(encoding="utf-8")
        tools = AgentTools(args.repo)
        model = ModelIO(args.model)
        result = AgentLoop(
            model,
            tools,
            Permissions(yes=args.yes),
            max_steps=args.max_steps,
            max_wall_time=args.max_wall_time,
            max_tokens=args.max_tokens,
        ).run(task)
    except (OSError, UnicodeError, AgentToolError, ModelIOError, ValueError) as exc:
        print(json.dumps({"status": "error", "stop_reason": "setup_error", "error": str(exc)}))
        return 1
    result["answer"] = result["answer"][:2000]
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["status"] == "completed" else 1
