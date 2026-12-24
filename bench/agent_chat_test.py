"""Scripted interactive CLI approvals, diffs, undo, and resume."""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
import chat
from agent.loop import SYSTEM
from agent.session import SessionStore


class ScriptedModel:
    def __init__(self, replies, on_complete=None):
        self.replies = list(replies)
        self.on_complete = on_complete

    def complete(self, messages, max_tokens=3000, timeout=120):
        if self.on_complete:
            self.on_complete(messages)
        return {"message": self.replies.pop(0), "usage": {}}


def call(name, arguments, call_id):
    import json

    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": call_id,
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)},
        }],
    }


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    note = root / "note.txt"
    note.write_text("old\n", encoding="utf-8")
    commands = iter(["Fix note.txt.", "/undo", None, "/exit"])
    outputs = []
    first_model = ScriptedModel([
        call("read_file", {"path": "note.txt"}, "read"),
        call("edit_file", {"path": "note.txt", "old_string": "old", "new_string": "new"}, "edit"),
        {"role": "assistant", "content": "Updated note.txt."},
    ])

    checked_resume = [False]

    def verify_undo_was_seen(messages):
        if checked_resume[0]:
            return
        assert note.read_text(encoding="utf-8") == "old\n"
        assert "/undo" in messages[-1]["content"]
        checked_resume[0] = True

    resumed_model = ScriptedModel(
        [
            call("edit_file", {"path": "note.txt", "old_string": "old", "new_string": "new"}, "edit-again"),
            {"role": "assistant", "content": "Restored the requested edit."},
        ],
        on_complete=verify_undo_was_seen,
    )
    models = iter([first_model, resumed_model])

    def scripted_input(prompt):
        if prompt.startswith("sim> "):
            command = next(commands)
            if command is None:
                session_line = next(item for item in outputs if item.startswith("Session: "))
                return "/resume " + session_line.split(":", 1)[1].strip()
            return command
        return "y"

    code = chat.interactive_repl(
        root,
        input_fn=scripted_input,
        output_fn=outputs.append,
        model_factory=lambda _: next(models),
    )
    assert code == 0
    assert note.read_text(encoding="utf-8") == "new\n"
    assert any("-old" in output and "+new" in output for output in outputs)
    assert any("Undid checkpoint" in output for output in outputs)
    assert any("Restored the requested edit." in output for output in outputs)

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("contents\n", encoding="utf-8")
    store = SessionStore(root)
    store.append({"role": "system", "content": SYSTEM})
    store.append({"role": "user", "content": "Read note.txt."})
    store.append(call("read_file", {"path": "note.txt"}, "pending-read"))
    inputs = iter([f"/resume {store.session_id}", "/exit"])
    outputs = []
    model = ScriptedModel([{"role": "assistant", "content": "Read it."}])
    chat.interactive_repl(
        root,
        input_fn=lambda prompt: next(inputs),
        output_fn=outputs.append,
        model_factory=lambda _: model,
    )
    assert any("Read it." in output for output in outputs)

print("agent interactive CLI: OK")
