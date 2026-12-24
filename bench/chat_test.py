"""Fake-model tests for the first read-only SIM chat loop."""
import pathlib
import sys
import tempfile
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sim import chat

if len(sys.argv) > 1 and sys.argv[1] == "--mutate-path":
    safe_read_file = chat._read_file

    def mutated_read_file(root: pathlib.Path, args: dict[str, Any]) -> str:
        if args["path"].startswith("../"):
            return "mutation: exposed outside content"
        return safe_read_file(root, args)

    chat._read_file = mutated_read_file


class FakeModel:
    def __init__(self, replies):
        self.replies = list(replies)
        self.histories = []

    def __call__(self, messages):
        self.histories.append([dict(message) for message in messages])
        return self.replies.pop(0)


def check(name, condition):
    print(("PASS " if condition else "FAIL ") + name)
    if not condition:
        raise AssertionError(name)


with tempfile.TemporaryDirectory() as temporary:
    root = pathlib.Path(temporary)
    (root / "notes.txt").write_text("first\nsecond\n", encoding="utf-8")
    model = FakeModel(
        [
            '```tool\n{"name":"read_file","args":{"path":"notes.txt","start":2,"limit":1}}\n```',
            '{"final":"The second line is second."}',
        ]
    )
    result = chat.ChatLoop(model, root).run("What is on line two?")
    check("tool result returns to the model before final", result["status"] == "completed")
    check("windowed read includes line number and content", "2: second" in model.histories[1][-1]["content"])

with tempfile.TemporaryDirectory() as temporary:
    root = pathlib.Path(temporary)
    (root / "secret.txt").write_text("password=hunter2\nsk-12345678901234567890\n", encoding="utf-8")
    model = FakeModel(
        [
            '{"name":"read_file","args":{"path":"secret.txt"}}',
            '{"final":"redacted"}',
        ]
    )
    result = chat.ChatLoop(model, root).run("Read the file")
    observation = model.histories[1][-1]["content"]
    check("secret-like values are redacted before model sees them", "[REDACTED]" in observation and "hunter2" not in observation)

with tempfile.TemporaryDirectory() as temporary:
    root = pathlib.Path(temporary)
    protected = root / ".sim" / "permissions.json"
    protected.parent.mkdir()
    protected.write_text('{"deny_tools":["bash"]}', encoding="utf-8")
    model = FakeModel(
        [
            '{"name":"read_file","args":{"path":".sim/permissions.json"}}',
            '{"final":"protected"}',
        ]
    )
    chat.ChatLoop(model, root).run("Read the permission rules")
    check("legacy chat refuses the private .sim directory", "protected paths" in model.histories[1][-1]["content"])

with tempfile.TemporaryDirectory() as temporary:
    root = pathlib.Path(temporary)
    model = FakeModel(
        [
            '{"name":"read_file","args":{"path":"../outside.txt"}}',
            '{"final":"The path was refused."}',
        ]
    )
    result = chat.ChatLoop(model, root).run("Read outside the repo")
    check("path traversal is refused and reported to the model", "must stay inside" in model.histories[1][-1]["content"])

with tempfile.TemporaryDirectory() as temporary:
    root = pathlib.Path(temporary)
    model = FakeModel(['{"name":"read_file","args":{"path":"missing.txt"}}'] * 3)
    result = chat.ChatLoop(model, root).run("Read something")
    check("repeated identical tool calls stop the loop", result["status"] == "stopped" and result["steps"] == 3)

cloud_model_rejected = False
try:
    chat._local_model("inkling-2-mini")
except chat.ChatError:
    cloud_model_rejected = True
check("cloud model is rejected before a model request", cloud_model_rejected)

print("chat loop: 6 checks")
