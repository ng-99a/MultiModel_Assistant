"""Tests for sanitized Git inspection and explicitly approved commits."""
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.permissions import Permissions
from agent.modelio import _tool_definitions
from agent.parse import parse_reply
from agent.tools import AgentToolError, AgentTools
from chat import interactive_repl


def check(label, result):
    assert result, label
    print("PASS " + label)


def git(root, *args):
    return subprocess.run(
        ["git", *args],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )


def initialize(root):
    git(root, "init", "-q")
    git(root, "config", "user.name", "SIM test")
    git(root, "config", "user.email", "sim-test@example.invalid")
    (root / "source.txt").write_text("initial\n", encoding="utf-8")
    (root / "extra.txt").write_text("untouched\n", encoding="utf-8")
    git(root, "add", "source.txt", "extra.txt")
    git(root, "commit", "-q", "-m", "initial")


def approve(tools, message):
    _, fingerprint = tools.git_commit_preview()
    tools.approve_git_commit(message, fingerprint)


def test_git_tools():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        initialize(root)
        tools = AgentTools(root)
        (root / "source.txt").write_text("staged change\n", encoding="utf-8")
        (root / "extra.txt").write_text("unstaged change\n", encoding="utf-8")
        git(root, "add", "source.txt")
        output = tools.git_diff()
        check("git_diff labels staged and unstaged deltas", "Staged changes:" in output and "Unstaged changes:" in output)

        hook_marker = root / "hook-ran"
        hook = root / ".git" / "hooks" / "pre-commit"
        hook.write_text(f"#!/bin/sh\ntouch {hook_marker}\n", encoding="utf-8")
        hook.chmod(0o755)
        try:
            tools.git_commit("without approval")
        except AgentToolError as exc:
            check("git_commit refuses calls without explicit approval", "fresh interactive approval" in str(exc))
        else:
            raise AssertionError("git_commit ran without an approval token")
        approve(tools, "approved commit")
        check(
            "git_commit commits staged files only and disables repository hooks",
            tools.git_commit("approved commit") == "committed staged changes"
            and git(root, "show", "HEAD:source.txt").stdout == "staged change\n"
            and (root / "extra.txt").read_text(encoding="utf-8") == "unstaged change\n"
            and not hook_marker.exists(),
        )

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        initialize(root)
        tools = AgentTools(root)
        (root / ".env").write_text("CONFIG=sample\n", encoding="utf-8")
        git(root, "add", ".env")
        diff = tools.git_diff(staged_only=True)
        check("git_diff omits protected staged content", "CONFIG=sample" not in diff and "protected paths omitted" in diff)
        head = git(root, "rev-parse", "HEAD").stdout.strip()
        approve(tools, "must not include a secret")
        try:
            tools.git_commit("must not include a secret")
        except AgentToolError as exc:
            check("git_commit refuses a protected staged path", "protected" in str(exc))
        else:
            raise AssertionError("git_commit included a protected staged path")
        check("protected-path refusal leaves HEAD unchanged", git(root, "rev-parse", "HEAD").stdout.strip() == head)

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        initialize(root)
        tools = AgentTools(root)
        secret = "sk-0123456789abcdef0123456789"
        (root / "source.txt").write_text(f"token={secret}\n", encoding="utf-8")
        git(root, "add", "source.txt")
        check(
            "git_diff redacts secret-like text in ordinary files",
            secret not in tools.git_diff(staged_only=True) and "[REDACTED]" in tools.git_diff(staged_only=True),
        )
        try:
            tools.git_commit_preview()
        except AgentToolError as exc:
            check("git commit approval is refused when staged text resembles a secret", "secret" in str(exc))
        else:
            raise AssertionError("git_commit requested approval for secret-like staged content")

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        initialize(root)
        tools = AgentTools(root)
        (root / "source.txt").unlink()
        git(root, "add", "-u")
        approve(tools, "must not delete")
        try:
            tools.git_commit("must not delete")
        except AgentToolError as exc:
            check("git_commit refuses staged deletions", "deletions" in str(exc))
        else:
            raise AssertionError("git_commit accepted a staged deletion")

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        initialize(root)
        tools = AgentTools(root)
        (root / "source.txt").write_text("first staged content\n", encoding="utf-8")
        git(root, "add", "source.txt")
        message = "changed after approval"
        approve(tools, message)
        (root / "source.txt").write_text("different staged content\n", encoding="utf-8")
        git(root, "add", "source.txt")
        try:
            tools.git_commit(message)
        except AgentToolError as exc:
            check("git_commit refuses index changes after approval", "changed after commit approval" in str(exc))
        else:
            raise AssertionError("git_commit used index contents not shown for approval")


def test_commit_requires_interactive_approval():
    action = {"name": "git_commit", "args": {"message": "commit"}}
    for mode in ("default", "accept-edits", "sandbox-auto"):
        permissions = Permissions(yes=True, mode=mode, sandbox_verified=mode == "sandbox-auto")
        allowed, reason = permissions.authorize(action)
        check(f"--yes never approves git_commit in {mode}", not allowed and "explicit interactive approval" in reason)
    check(
        "interactive approval callback can authorize git_commit",
        Permissions(approve=lambda requested: requested == action).authorize(action) == (True, ""),
    )
    check(
        "plan mode refuses git_commit even with approval callback",
        not Permissions(mode="plan", approve=lambda _: True).authorize(action)[0],
    )
    definitions = {
        entry["function"]["name"]: entry
        for entry in _tool_definitions()
    }
    check("git tools are exposed to tool-capable models", "git_diff" in definitions and "git_commit" in definitions)
    check(
        "git_commit model calls are parsed normally before permission checks",
        parse_reply({
            "tool_calls": [{
                "type": "function",
                "function": {"name": "git_commit", "arguments": {"message": "approved"}},
            }],
        })[0][0]["name"] == "git_commit",
    )


def test_interactive_commit_approval():
    class Model:
        is_cloud = False

        def __init__(self):
            self.calls = 0

        def complete(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return {
                    "message": {
                        "role": "assistant",
                        "tool_calls": [{
                            "id": "commit-1",
                            "type": "function",
                            "function": {
                                "name": "git_commit",
                                "arguments": {"message": "interactive approval"},
                            },
                        }],
                    },
                }
            return {"message": {"role": "assistant", "content": "Committed."}}

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        initialize(root)
        (root / "source.txt").write_text("approved content\n", encoding="utf-8")
        git(root, "add", "source.txt")
        responses = iter(["commit the staged change", "yes", "/exit"])
        prompts = []
        output = []
        result = interactive_repl(
            root,
            input_fn=lambda prompt: (prompts.append(prompt), next(responses))[1],
            output_fn=output.append,
            model_factory=lambda _: Model(),
        )
        check(
            "interactive approval displays staged diff and commits only after yes",
            result == 0
            and any("Approve git_commit" in prompt for prompt in prompts)
            and any("Staged changes proposed for commit:" in text and "approved content" in text for text in output)
            and git(root, "show", "HEAD:source.txt").stdout == "approved content\n",
        )


test_git_tools()
test_commit_requires_interactive_approval()
test_interactive_commit_approval()
print("agent git tools: OK")
