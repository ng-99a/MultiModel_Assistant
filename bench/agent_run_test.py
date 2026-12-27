"""Tests for task benchmark result aggregation."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "agent"))
import run


rows = [
    {
        "id": "code_01",
        "kind": "task",
        "cat": "code",
        "level": 3,
        "correct": True,
        "seconds": 2.0,
        "tokens": 120,
        "steps": 3,
        "tools_used": ["read_file", "edit_file"],
        "trial": 1,
        "error": "",
    }
]
summary = run.summarize(rows, "fake", None, 1, "metrics aggregation test")
assert summary["performance"]["tokens"] == 120
assert summary["performance"]["mean_turns"] == 3
assert summary["performance"]["tool_calls"] == 2
assert summary["results"]["task"]["solved"] == 1

print("agent benchmark aggregation: OK")
