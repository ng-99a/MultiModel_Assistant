"""Isolated local candidates and confirmed application tests."""
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent import best_of_n


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def make_repo(root):
    root.mkdir()
    git(root, "init", "-q")
    git(root, "config", "user.email", "agent-test@example.invalid")
    git(root, "config", "user.name", "Agent Test")
    (root / "README.md").write_text("base\n", encoding="utf-8")
    git(root, "add", "README.md")
    git(root, "commit", "-qm", "baseline")
    (root / "README.md").write_text("user edit\n", encoding="utf-8")
    (root / "scratch.txt").write_text("untracked\n", encoding="utf-8")
    (root / ".env").write_text("password=do-not-copy\n", encoding="utf-8")
    (root / ".sim").mkdir()
    (root / ".sim" / "permissions.json").write_text(
        '{"version":1,"deny_tools":[],"protected_paths":["private/**"],"read_only_paths":[]}\n',
        encoding="utf-8",
    )
    (root / "private").mkdir()
    (root / "private" / "secret.txt").write_text("private data\n", encoding="utf-8")


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp) / "repo"
    make_repo(root)
    observed = []

    def candidate_runner(worktree, task_file, index):
        observed.append(
            (
                (worktree / "README.md").read_text(encoding="utf-8"),
                (worktree / "scratch.txt").read_text(encoding="utf-8"),
                (worktree / ".env").exists(),
                (worktree / ".sim" / "permissions.json").exists(),
                (worktree / "private" / "secret.txt").exists(),
            )
        )
        (worktree / "result.txt").write_text(f"candidate {index}\n", encoding="utf-8")
        return {
            "status": "completed",
            "answer": f"candidate {index}",
            "files_changed": ["result.txt"],
        }

    replies = iter(["2", "yes"])
    result = best_of_n.run_best_of_n(
        root,
        "make a result",
        2,
        "qwen3:8b",
        candidate_runner=candidate_runner,
        interactive=True,
        input_fn=lambda _: next(replies),
        output_fn=lambda _: None,
    )
    assert result["status"] == "candidate_applied"
    assert (root / "result.txt").read_text(encoding="utf-8") == "candidate 2\n"
    assert observed == [("user edit\n", "untracked\n", False, True, False)] * 2
    assert (root / "README.md").read_text(encoding="utf-8") == "user edit\n"
    assert (root / ".env").read_text(encoding="utf-8") == "password=do-not-copy\n"
    worktrees = subprocess.run(
        ["git", "-C", str(root), "worktree", "list", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split("worktree ")
    assert len(worktrees) == 2

    def discard_runner(worktree, task_file, index):
        (worktree / "discard.txt").write_text("candidate\n", encoding="utf-8")
        return {"status": "completed", "files_changed": ["discard.txt"]}

    untouched = best_of_n.run_best_of_n(
        root,
        "make a result",
        2,
        "qwen3:8b",
        candidate_runner=discard_runner,
        interactive=False,
        output_fn=lambda _: None,
    )
    assert untouched["status"] == "candidates_ready"
    assert not (root / "discard.txt").exists()

    refused = best_of_n.run_best_of_n(
        root,
        "make a result",
        2,
        "qwen3:8b",
        candidate_runner=discard_runner,
        interactive=True,
        input_fn=lambda _prompt, replies=iter(["2", "no"]): next(replies),
        output_fn=lambda _: None,
    )
    assert refused["status"] == "apply_refused"
    assert not (root / "discard.txt").exists()

if len(sys.argv) > 1 and sys.argv[1] == "--mutate-include-protected":
    original = best_of_n._safe_path
    best_of_n._safe_path = lambda tools, relative: True
    try:
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp) / "repo"
            make_repo(root)

            def detect_leak(worktree, task_file, index):
                assert not (worktree / ".env").exists()
                return {"status": "completed", "files_changed": []}

            best_of_n.run_best_of_n(
                root,
                "task",
                2,
                "qwen3:8b",
                candidate_runner=detect_leak,
                interactive=False,
                output_fn=lambda _: None,
            )
    finally:
        best_of_n._safe_path = original
    raise AssertionError("mutation did not leak a protected file")

print("agent best-of worktree isolation and approved apply: OK")
