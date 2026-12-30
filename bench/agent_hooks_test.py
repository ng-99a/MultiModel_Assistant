"""Tests for sandboxed before/after tool hooks."""
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.loop import AgentLoop
from agent.permissions import Permissions
from agent.tools import AgentToolError, AgentTools


def check(label, result):
    assert result, label
    print("PASS " + label)


def write_config(root, before, after):
    directory = root / ".sim"
    directory.mkdir(exist_ok=True)
    (directory / "hooks.json").write_text(
        json.dumps({"version": 1, "before_tool": before, "after_tool": after}),
        encoding="utf-8",
    )


def test_hooks_are_sandboxed():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        write_config(
            root,
            [["python3", "-c", "import json, pathlib, sys; d=json.load(sys.stdin); print(d['action']['name']); pathlib.Path('hook-marker').write_text(d['event'])"]],
            [["python3", "-c", "import json, sys; print(json.load(sys.stdin)['result'])"]],
        )
        tools = AgentTools(root)
        action = {"name": "read_file", "args": {"path": "note.txt"}}
        before = tools.run_hooks("before_tool", action)
        after = tools.run_hooks("after_tool", action, "observed result")
        check(
            "hooks receive action/result context and execute in Bubblewrap copies",
            "read_file" in before
            and "sandbox hook changes were discarded" in before
            and "observed result" in after
            and not (root / "hook-marker").exists(),
        )


def test_failed_before_hook_blocks_tool():
    class Model:
        def __init__(self):
            self.calls = 0

        def complete(self, messages, **kwargs):
            self.calls += 1
            if self.calls == 1:
                return {
                    "message": {
                        "role": "assistant",
                        "tool_calls": [{
                            "type": "function",
                            "function": {
                                "name": "write_file",
                                "arguments": {"path": "must-not-exist.txt", "content": "no"},
                            },
                        }],
                    },
                }
            return {"message": {"role": "assistant", "content": "Stopped by the hook."}}

    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        write_config(root, [["python3", "-c", "raise SystemExit(7)"]], [])
        tools = AgentTools(root)
        result = AgentLoop(Model(), tools, Permissions(yes=True)).run("Create a file")
        check(
            "failed before-tool hook prevents the requested file write",
            not (root / "must-not-exist.txt").exists()
            and result["errors"].get("hook") == 1
            and result["stop_reason"] == "final",
        )


def test_invalid_hook_configuration_fails_closed():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        directory = root / ".sim"
        directory.mkdir()
        (directory / "hooks.json").write_text('{"version":1,"before_tool":"pytest","after_tool":[]}', encoding="utf-8")
        try:
            AgentTools(root)
        except AgentToolError as exc:
            check("invalid hook configuration fails during setup", "before_tool" in str(exc))
        else:
            raise AssertionError("invalid hooks configuration was accepted")


test_hooks_are_sandboxed()
test_failed_before_hook_blocks_tool()
test_invalid_hook_configuration_fails_closed()
print("agent hooks: OK")
