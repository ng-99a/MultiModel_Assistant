"""Build separate, deterministic multi-file training tasks and verify every gold trace locally.

python3 -I train/gen_repo.py --repo . --out state/training/repo_tasks.jsonl
"""
import argparse
import json
import os
import pathlib
import sys
import tempfile
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sim.agent.loop import SYSTEM
from sim.agent.tools import AgentToolError, AgentTools
from train.data import TrainingDataError, mask_tool_outputs, validate_public_messages
from train.export import ExportError, _output_path


TASKS: tuple[dict[str, Any], ...] = (
    {
        "id": "training-repo-slug-normalization",
        "path": "src/text.py",
        "source": (
            "import re\n\n"
            "def slugify(value):\n"
            "    return re.sub(r\"\\s+\", \"-\", value.strip().lower())\n"
        ),
        "old": '    return re.sub(r"\\s+", "-", value.strip().lower())',
        "new": (
            '    normalized = re.sub(r"[^a-z0-9]+", "-", value.strip().lower())\n'
            '    return normalized.strip("-")'
        ),
        "test_path": "tests/test_text.py",
        "test": (
            "import unittest\n"
            "from src.text import slugify\n\n"
            "class SlugTests(unittest.TestCase):\n"
            "    def test_collapses_separators(self):\n"
            '        self.assertEqual(slugify("  Green   tea  "), "green-tea")\n'
            '        self.assertEqual(slugify("A---B"), "a-b")\n'
            '        self.assertEqual(slugify("  "), "")\n\n'
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        ),
        "request": "Fix slugify so it lowercases text, collapses non-alphanumeric separators to one hyphen, and trims edge hyphens. Run the tests.",
    },
    {
        "id": "training-repo-adjacent-slots",
        "path": "planner/slots.py",
        "source": (
            "def merge_slots(slots):\n"
            "    merged = []\n"
            "    for start, end in sorted(slots):\n"
            "        if merged and start < merged[-1][1]:\n"
            "            merged[-1][1] = max(merged[-1][1], end)\n"
            "        else:\n"
            "            merged.append([start, end])\n"
            "    return merged\n"
        ),
        "old": "if merged and start < merged[-1][1]:",
        "new": "if merged and start <= merged[-1][1]:",
        "test_path": "tests/test_slots.py",
        "test": (
            "import unittest\n"
            "from planner.slots import merge_slots\n\n"
            "class SlotTests(unittest.TestCase):\n"
            "    def test_merges_overlapping_and_adjacent_slots(self):\n"
            "        self.assertEqual(merge_slots([[8, 10], [10, 12], [15, 16]]), [[8, 12], [15, 16]])\n"
            "        self.assertEqual(merge_slots([[5, 9], [1, 5]]), [[1, 9]])\n"
            "        self.assertEqual(merge_slots([]), [])\n\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        ),
        "request": "Fix merge_slots so overlapping and adjacent intervals are coalesced, while disjoint intervals remain separate. Run the tests.",
    },
)


def _write_task(root: pathlib.Path, task: dict[str, Any]) -> None:
    for relative, content in (
        (task["path"], task["source"]),
        (task["test_path"], task["test"]),
    ):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")


def _training_record(task: dict[str, Any]) -> dict[str, Any]:
    request_parts = [task["request"], "", "Repository files:"]
    request_parts.extend(
        [
            f"\n--- {task['path']} ---\n{task['source']}",
            f"\n--- {task['test_path']} ---\n{task['test']}",
        ]
    )
    arguments = json.dumps(
        {"path": task["path"], "old_string": task["old"], "new_string": task["new"]},
        ensure_ascii=False,
    )
    messages = [
        {"role": "system", "content": SYSTEM},
        {"role": "user", "content": "\n".join(request_parts)},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"call-{task['id']}",
                    "type": "function",
                    "function": {"name": "edit_file", "arguments": arguments},
                }
            ],
        },
        {"role": "tool", "tool_call_id": f"call-{task['id']}", "content": "edit applied"},
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": f"test-{task['id']}",
                    "type": "function",
                    "function": {
                        "name": "bash",
                        "arguments": json.dumps({"command": "python -m unittest discover -s tests -q"}),
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": f"test-{task['id']}", "content": "tests passed"},
        {"role": "assistant", "content": f"Fixed the issue and the tests pass for {task['id']}."},
    ]
    safe_messages = validate_public_messages(messages)
    safe_messages, masked = mask_tool_outputs(safe_messages)
    return {
        "schema": 1,
        "task_id": task["id"],
        "source": "synthetic-training-task",
        "verification": {"passed": True, "command": "python -m unittest discover -s tests -q"},
        "tool_outputs_masked": masked,
        "messages": safe_messages,
    }


def generate(output: str | pathlib.Path, repo: str | pathlib.Path = ROOT) -> pathlib.Path:
    repo_root = pathlib.Path(repo).resolve(strict=True)
    records = []
    for task in TASKS:
        with tempfile.TemporaryDirectory(prefix="sim-train-repo-") as directory:
            fixture = pathlib.Path(directory)
            _write_task(fixture, task)
            tool = AgentTools(fixture)
            edited = tool.edit_file(task["path"], task["old"], task["new"])
            if edited != f"updated {task['path']}":
                raise ExportError(f"gold edit failed for {task['id']}")
            result = tool.verify("python -m unittest discover -s tests -q")
            if not result["passed"]:
                raise ExportError(f"gold solution failed tests for {task['id']}")
        records.append(_training_record(task))

    encoded = "".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records)
    target = _output_path(repo_root, output)
    if target.exists():
        raise ExportError("training output already exists; choose a new path")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            "w",
            encoding="utf-8",
            dir=target.parent,
            prefix=".repo-training-",
            delete=False,
        ) as file:
            temporary = pathlib.Path(file.name)
            os.chmod(temporary, 0o600)
            file.write(encoded)
            file.flush()
            os.fsync(file.fileno())
        os.link(temporary, target, follow_symlinks=False)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate separate, verified repository training tasks")
    parser.add_argument("--repo", default=str(ROOT), help="repository used for the output directory")
    parser.add_argument("--out", default="state/training/repo_tasks.jsonl", help="output path under repo/state/training")
    args = parser.parse_args(argv)
    try:
        output = generate(args.out, args.repo)
    except (AgentToolError, ExportError, OSError, TrainingDataError) as exc:
        parser.exit(1, f"repository task generation failed: {exc}\n")
    print(f"generated {len(TASKS)} verified tasks at {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
