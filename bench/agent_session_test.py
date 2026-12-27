"""Session persistence redaction and round-trip tests."""
import pathlib
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.checkpoints import CheckpointManager
from agent.loop import AgentLoop, SYSTEM
from agent.permissions import Permissions
from agent.session import SessionStore
from agent.tools import AgentTools
import chat


secret = "sk-abcdefghijklmnopqrstuvwxyz123456"
message = {
    "role": "tool",
    "tool_call_id": "call-1",
    "content": f"result includes {secret}",
    "metadata": {"nested": [f"also {secret}"], secret: "key-like secret"},
}
with tempfile.TemporaryDirectory() as temp:
    store = SessionStore(temp)
    persisted = store.append(message)
    assert secret not in store.path.read_text(encoding="utf-8")
    assert persisted["content"] == "result includes [REDACTED]"
    assert "[REDACTED]" in persisted["metadata"]
    assert store.load() == [persisted]
    resumed = SessionStore(temp, store.session_id)
    assert resumed.load() == [persisted]
    assert store.path.stat().st_mode & 0o777 == 0o600
    with store.path.open("ab") as output:
        output.write(b'{"role":"assistant"')
    assert store.load() == [persisted]
    recovered = store.append({"role": "assistant", "content": "after interrupted append"})
    assert store.load() == [persisted, recovered]

class ScriptedModel:
    def __init__(self, replies, on_complete=None):
        self.replies = list(replies)
        self.on_complete = on_complete

    def complete(self, messages, max_tokens=3000, timeout=120):
        if self.on_complete:
            self.on_complete(messages)
        return {"message": self.replies.pop(0), "usage": {"prompt_tokens": 2, "completion_tokens": 1}}


def read_call():
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": "read-1",
            "type": "function",
            "function": {"name": "read_file", "arguments": '{"path":"note.txt"}'},
        }],
    }


def edit_call():
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": "edit-1",
            "type": "function",
            "function": {
                "name": "edit_file",
                "arguments": '{"path":"note.txt","old_string":"old","new_string":"new"}',
            },
        }],
    }


def write_call():
    return {
        "role": "assistant",
        "content": None,
        "tool_calls": [{
            "id": "write-1",
            "type": "function",
            "function": {"name": "write_file", "arguments": '{"path":"created.txt","content":"created\\n"}'},
        }],
    }


if len(sys.argv) > 1 and sys.argv[1] == "--worker":
    worker_root = pathlib.Path(sys.argv[2])
    worker_session = sys.argv[3]
    ready_file = pathlib.Path(sys.argv[4])

    class BlockingModel:
        def __init__(self):
            self.replies = [read_call(), edit_call(), write_call()]

        def complete(self, messages, max_tokens=3000, timeout=120):
            if self.replies:
                return {"message": self.replies.pop(0), "usage": {}}
            ready_file.write_text("third tool result is durable", encoding="utf-8")
            time.sleep(120)
            raise AssertionError("parent should terminate the interrupted worker")

    worker_store = SessionStore(worker_root, worker_session, create=False)
    worker = AgentLoop(
        BlockingModel(),
        AgentTools(worker_root, CheckpointManager(worker_root, worker_session)),
        Permissions(yes=True),
        session=worker_store,
    )
    worker.run("Update note.txt and create created.txt.")
    raise SystemExit(2)


final = {"role": "assistant", "content": "Updated note.txt."}
task = "Change old to new in note.txt."
with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("old\n", encoding="utf-8")
    store = SessionStore(root)
    first = AgentLoop(
        ScriptedModel([read_call(), edit_call(), final]),
        AgentTools(root),
        Permissions(yes=True),
        max_steps=1,
        session=store,
    ).run(task)
    assert first["stop_reason"] == "max_steps"
    resumed_store = SessionStore(root, store.session_id, create=False)
    resumed = AgentLoop(
        ScriptedModel([edit_call(), final]),
        AgentTools(root),
        Permissions(yes=True),
        session=resumed_store,
        history=resumed_store.load(),
    ).run()
    resumed_history = resumed_store.load()
    assert resumed["stop_reason"] == "final"
    assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("old\n", encoding="utf-8")
    uninterrupted_store = SessionStore(root)
    uninterrupted = AgentLoop(
        ScriptedModel([read_call(), edit_call(), final]),
        AgentTools(root),
        Permissions(yes=True),
        session=uninterrupted_store,
    ).run(task)
    assert uninterrupted["stop_reason"] == "final"
    assert resumed_history == uninterrupted_store.load()
    assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
    completed_again = AgentLoop(
        ScriptedModel([]),
        AgentTools(root),
        Permissions(yes=True),
        session=uninterrupted_store,
        history=uninterrupted_store.load(),
    ).run()
    assert completed_again["stop_reason"] == "final" and completed_again["steps"] == 0

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("old\n", encoding="utf-8")
    store = SessionStore(root)
    store.append({"role": "system", "content": SYSTEM})
    store.append({"role": "user", "content": "Change old to new."})
    store.append({
        "role": "assistant",
        "content": '{"name":"edit_file","args":{"path":"note.txt","old_string":"old","new_string":"new"}}',
    })
    resumed = AgentLoop(
        ScriptedModel([final]),
        AgentTools(root),
        Permissions(yes=True),
        session=store,
        history=store.load(),
    ).run()
    assert resumed["stop_reason"] == "final"
    assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("old\n", encoding="utf-8")
    store = SessionStore(root)
    ready = root.parent / f"{root.name}-step3-ready"
    worker = subprocess.Popen(
        [
            sys.executable,
            "-I",
            str(pathlib.Path(__file__).resolve()),
            "--worker",
            str(root),
            store.session_id,
            str(ready),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 30
    while not ready.exists() and worker.poll() is None and time.monotonic() < deadline:
        time.sleep(0.02)
    if not ready.exists():
        worker.kill()
        worker.wait(timeout=5)
        raise AssertionError("worker did not reach the post-step-3 interruption point")
    worker.kill()
    worker.wait(timeout=5)
    assert worker.returncode is not None and worker.returncode < 0
    interrupted_store = SessionStore(root, store.session_id, create=False)
    interrupted_history = interrupted_store.load()
    assert interrupted_history[-1]["role"] == "tool"
    assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
    assert (root / "created.txt").read_text(encoding="utf-8") == "created\n"
    outputs = []

    def verify_undo_was_seen(messages):
        assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
        assert any("/undo" in str(message.get("content")) for message in messages)

    resume_model = ScriptedModel([write_call(), final], on_complete=verify_undo_was_seen)
    commands = iter([f"/undo {store.session_id}", f"/resume {store.session_id}", "/exit"])

    def resume_model_factory(_):
        assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
        assert not (root / "created.txt").exists()
        assert "/undo" in SessionStore(root, store.session_id, create=False).load()[-1]["content"]
        return resume_model

    repl_result = chat.interactive_repl(
        root,
        mode="accept-edits",
        input_fn=lambda prompt: next(commands),
        output_fn=outputs.append,
        model_factory=resume_model_factory,
    )
    assert repl_result == 0
    assert "Undid checkpoint" in "\n".join(outputs)
    assert any("Updated note.txt." in output for output in outputs)
    assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
    assert (root / "created.txt").read_text(encoding="utf-8") == "created\n"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    (root / "note.txt").write_text("old\n", encoding="utf-8")
    store = SessionStore(root)
    uninterrupted = AgentLoop(
        ScriptedModel([read_call(), edit_call(), write_call(), final]),
        AgentTools(root, CheckpointManager(root, store.session_id)),
        Permissions(yes=True),
        session=store,
    ).run("Update note.txt and create created.txt.")
    assert uninterrupted["stop_reason"] == "final"
    assert (root / "note.txt").read_text(encoding="utf-8") == "new\n"
    assert (root / "created.txt").read_text(encoding="utf-8") == "created\n"

print("agent session persistence: OK")
