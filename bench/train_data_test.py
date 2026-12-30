"""Standard-library tests for privacy-gated trajectory export and SFT loss masks."""
import json
import pathlib
import sys
import tempfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sim.agent.session import SessionStore
from train.data import TOOL_OUTPUT_MASK, TrainingDataError, assistant_loss_features
from train.export import ExportError, export_session
from train.gen_repo import TASKS, generate
from train.sft import _prepare_run_dir, _write_marker
from train.eval_student import compare_report, run_evaluation


class FakeTokenizer:
    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        assert tokenize is True and add_generation_prompt is False
        token_ids = []
        for message in messages:
            token_ids.extend([1000 + len(message["role"])])
            token_ids.extend(ord(char) for char in (message.get("content") or ""))
            token_ids.append(2)
        return token_ids


def new_session(root, messages):
    session_id = str(uuid.uuid4())
    store = SessionStore(root, session_id)
    store.path.write_text(
        "".join(json.dumps(message, ensure_ascii=False) + "\n" for message in messages),
        encoding="utf-8",
    )
    return session_id, store.path


with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    session_id, session_path = new_session(
        root,
        [
            {"role": "system", "content": "You are a local agent."},
            {"role": "user", "content": "Fix the parser bug."},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "write_file",
                            "arguments": '{"path":"parser.py","content":"sk-abcdefghijklmnopqrstuvwxyz123456"}',
                        },
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call-1", "content": "wrote parser.py"},
            {"role": "assistant", "content": "Fixed the parser."},
        ],
    )
    output = export_session(
        root,
        session_id,
        "pytest -q",
        confirm_non_private=True,
        verifier=lambda _: {"passed": True, "output": "exit_code=0"},
    )
    record = json.loads(output.read_text(encoding="utf-8").splitlines()[0])
    tool_message = next(message for message in record["messages"] if message["role"] == "tool")
    arguments = record["messages"][2]["tool_calls"][0]["function"]["arguments"]
    assert record["secret_scan"] == "passed" and record["secret_redactions"] == 1
    assert "[REDACTED]" in arguments and "sk-abcdefghijklmnopqrstuvwxyz123456" not in arguments
    assert tool_message["content"] == TOOL_OUTPUT_MASK and record["tool_outputs_masked"] == 1
    assert output.stat().st_mode & 0o777 == 0o600

    failed_id, _ = new_session(
        root,
        [
            {"role": "user", "content": "Fix a parser bug."},
            {"role": "assistant", "content": "Done."},
        ],
    )
    failed_verification_called = []
    try:
        export_session(
            root,
            failed_id,
            "pytest -q",
            confirm_non_private=True,
            verifier=lambda command: failed_verification_called.append(command) or {"passed": False},
        )
        raise AssertionError("failed verification should reject export")
    except ExportError as exc:
        assert "verification failed" in str(exc)
    assert failed_verification_called

    try:
        export_session(
            root,
            failed_id,
            "pytest -q",
            verifier=lambda _: {"passed": True},
        )
        raise AssertionError("explicit privacy confirmation should be required")
    except ExportError as exc:
        assert "confirm-non-private" in str(exc)

    private_id, _ = new_session(
        root,
        [
            {"role": "user", "content": "Summarize this diary entry."},
            {"role": "assistant", "content": "It describes a private day."},
        ],
    )
    try:
        export_session(
            root,
            private_id,
            "pytest -q",
            confirm_non_private=True,
            verifier=lambda _: {"passed": True},
        )
        raise AssertionError("private session should reject export")
    except TrainingDataError:
        pass

    try:
        export_session(
            root,
            session_id,
            "pytest -q",
            confirm_non_private=True,
            verifier=lambda _: {"passed": True},
        )
        raise AssertionError("duplicate export should reject")
    except ExportError as exc:
        assert "already been exported" in str(exc)


messages = [
    {"role": "user", "content": "prompt"},
    {"role": "assistant", "content": "answer"},
    {"role": "tool", "content": TOOL_OUTPUT_MASK},
    {"role": "assistant", "content": "done"},
]
features = assistant_loss_features(messages, FakeTokenizer(), max_length=1000)
assistant_token = ord("a")
assert assistant_token in features["labels"]
assert len(features["labels"]) == len(features["input_ids"])
try:
    assistant_loss_features(messages[:1], FakeTokenizer(), max_length=1000)
    raise AssertionError("conversation without assistant output should reject")
except TrainingDataError:
    pass
try:
    assistant_loss_features(messages, FakeTokenizer(), max_length=5)
    raise AssertionError("overlength conversation should not be silently truncated")
except TrainingDataError as exc:
    assert "max_length" in str(exc)

with tempfile.TemporaryDirectory() as temp:
    output = generate("state/training/repo_tasks.jsonl", temp)
    records = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert len(records) == len(TASKS) == 2
    assert all(record["verification"]["passed"] for record in records)
    assert all(record["source"] == "synthetic-training-task" for record in records)
    assert all(record["tool_outputs_masked"] == 2 for record in records)

with tempfile.TemporaryDirectory() as temp:
    output = pathlib.Path(temp) / "model"
    output.mkdir()
    (output / "COMPLETE").write_text("stale\n", encoding="utf-8")
    (output / "FAILED").write_text("stale\n", encoding="utf-8")
    _prepare_run_dir(output)
    assert not (output / "COMPLETE").exists() and not (output / "FAILED").exists()
    _write_marker(output / "FAILED", json.dumps({"status": "failed", "error_type": "RuntimeError"}))
    assert json.loads((output / "FAILED").read_text(encoding="utf-8"))["status"] == "failed"
    assert (output / "FAILED").stat().st_mode & 0o777 == 0o600

state = {"variant": ""}

class VariantContext:
    def __init__(self, variant):
        self.variant = variant

    def __enter__(self):
        state["variant"] = self.variant

    def __exit__(self, *_):
        return None


items = [
    {"id": "a", "prompt": "a", "check": lambda text: text == "pass"},
    {"id": "b", "prompt": "b", "check": lambda text: text == "pass"},
]
calls = []

def fake_generate(prompts):
    calls.append((state["variant"], list(prompts)))
    return ["pass" if state["variant"] == "tuned" and prompt == "a" else "miss" for prompt in prompts]

report = run_evaluation(
    items,
    fake_generate,
    3,
    lambda: VariantContext("base"),
    lambda: VariantContext("tuned"),
)
assert report["base"]["solved"] == 0 and report["tuned"]["solved"] == 1
assert len(calls) == 6 and all(call[1] == ["a", "b"] for call in calls)
assert compare_report(report, report, "base")["sign_test_p"] == 1.0

print("trajectory privacy, verification, deduplication, and SFT masking: OK")
