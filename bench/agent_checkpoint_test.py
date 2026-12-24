"""Durable checkpoint and partial-write recovery tests."""
import pathlib
import sys
import tempfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.checkpoints import CheckpointManager
from agent.tools import AgentTools


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    first = root / "first.txt"
    second = root / "second.txt"
    first.write_text("first original\n", encoding="utf-8")
    second.write_text("second original\n", encoding="utf-8")
    manager = CheckpointManager(root, str(uuid.uuid4()))
    tools = AgentTools(root, manager)
    workspace = root / "staged"
    workspace.mkdir()
    (workspace / "first.txt").write_text("first changed\n", encoding="utf-8")
    (workspace / "second.txt").write_text("second changed\n", encoding="utf-8")
    original_replace = tools._atomic_replace_bytes
    replace_count = [0]

    def fail_second_replace(target, content, mode):
        replace_count[0] += 1
        if replace_count[0] == 2:
            raise OSError("injected failure on the second file")
        original_replace(target, content, mode)

    tools._atomic_replace_bytes = fail_second_replace
    try:
        tools._apply_sandbox_changes(workspace, ["first.txt", "second.txt"])
    except OSError:
        pass
    else:
        raise AssertionError("the injected second-file failure did not occur")
    events = manager.journal.read_text(encoding="utf-8").splitlines()
    assert '"state":"prepared"' in events[0]
    with manager.journal.open("ab") as journal:
        journal.write(b'{"operation":')
    assert manager.undo() is not None
    assert first.read_text(encoding="utf-8") == "first original\n"
    assert second.read_text(encoding="utf-8") == "second original\n"

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    existing = root / "note.txt"
    existing.write_text("before\n", encoding="utf-8")
    manager = CheckpointManager(root, str(uuid.uuid4()))
    tools = AgentTools(root, manager)
    tools.edit_file("note.txt", "before", "after")
    assert existing.read_text(encoding="utf-8") == "after\n"
    manager.undo()
    assert existing.read_text(encoding="utf-8") == "before\n"

print("agent checkpoints and partial-write undo: OK")
