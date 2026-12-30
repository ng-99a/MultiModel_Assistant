"""Read-only cross-family local reviewer tests."""
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.modelio import _tool_definitions
from agent.reviewer import LocalReviewer, model_family
from agent.tools import AgentToolError, AgentTools


class FakeReviewerModel:
    is_cloud = False
    model_name = "gpt-oss:20b"

    def __init__(self):
        self.messages = None
        self.include_tools = None

    def complete(self, messages, max_tokens=3000, timeout=120, include_tools=True):
        self.messages = messages
        self.include_tools = include_tools
        return {"message": {"role": "assistant", "content": "Finding: add input validation."}}


if len(sys.argv) > 1 and sys.argv[1] == "--mutate-enable-review-tools":
    def tool_enabled_reviewer(self, diff):
        return self.model.complete(
            [{"role": "system", "content": "review"}, {"role": "user", "content": diff}],
            include_tools=True,
        )["message"]["content"]

    LocalReviewer.__call__ = tool_enabled_reviewer


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "review@example.invalid"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.name", "Review Test"], check=True)
    changed = root / "module.py"
    changed.write_text("def value():\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "module.py"], check=True)
    subprocess.run(["git", "-C", str(root), "commit", "-qm", "base"], check=True)
    changed.write_text("def value():\n    return 2\n", encoding="utf-8")

    reviewer_model = FakeReviewerModel()
    tools = AgentTools(root, reviewer=LocalReviewer(reviewer_model))
    output = tools.execute({"name": "review_diff", "args": {}})
    assert "Finding: add input validation." in output
    assert reviewer_model.include_tools is False
    assert "return 2" in reviewer_model.messages[1]["content"]
    assert changed.read_text(encoding="utf-8").endswith("return 2\n")
    assert any(item["function"]["name"] == "review_diff" for item in _tool_definitions(include_reviewer=True))
    assert not any(item["function"]["name"] == "review_diff" for item in _tool_definitions())
    assert model_family("qwen3:8b") != model_family("gpt-oss:20b")

    task = root / "task.md"
    task.write_text("no request should run\n", encoding="utf-8")
    cli = subprocess.run(
        [
            sys.executable,
            "-I",
            str(ROOT / "sim"),
            "agent",
            "--headless",
            "--task",
            str(task),
            "--repo",
            str(root),
            "--model",
            "qwen3:8b",
            "--route",
            "local",
            "--reviewer",
            "qwen3:8b",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli.returncode == 1
    assert "--reviewer must belong to a different configured model family" in cli.stdout

    no_reviewer = AgentTools(root)
    try:
        no_reviewer.review_diff()
    except AgentToolError as exc:
        assert "configured" in str(exc)
    else:
        raise AssertionError("review tool must fail without an explicit reviewer")

print("agent cross-family reviewer stays local, read-only, and tool-free: OK")
