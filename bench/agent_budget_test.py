"""Cloud budgets are preflighted and persist across object/process restarts."""
import json
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0, str(ROOT))
from sim.agent.budget import CloudBudget, CloudBudgetError

if len(sys.argv) > 1 and sys.argv[1] == "--mutate-no-budget":
    CloudBudget._update = lambda *args, **kwargs: None


session_id = "12345678-1234-1234-1234-123456789abc"
limits = {
    "per_task": {"requests": 2, "tokens": 100},
    "per_day": {"requests": 3, "tokens": 150},
}
today = ["2025-01-01"]
clock = lambda: today[0]

with tempfile.TemporaryDirectory() as temp:
    root = pathlib.Path(temp)
    budget = CloudBudget(root, session_id, limits, clock)
    budget.check("fake", "tool-model", 10, 20)
    assert not (root / "state" / "agent-cloud-budget.json").exists()

    budget.reserve("fake", "tool-model", 10, 20)
    resumed = CloudBudget(root, session_id, limits, clock)
    resumed.reserve("fake", "tool-model", 20, 30)
    try:
        resumed.check("fake", "tool-model", 1, 1)
    except CloudBudgetError as exc:
        assert "per-task request cap" in str(exc)
    else:
        raise AssertionError("per-task request cap was not enforced")

    state = json.loads((root / "state" / "agent-cloud-budget.json").read_text(encoding="utf-8"))
    assert state["daily"] == {"requests": 2, "tokens": 80}
    assert state["tasks"][session_id] == {"requests": 2, "tokens": 80}

    today[0] = "2025-01-02"
    next_task = CloudBudget(
        root,
        "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb",
        limits,
        clock,
    )
    next_task.reserve("fake", "tool-model", 5, 10)
    state = json.loads((root / "state" / "agent-cloud-budget.json").read_text(encoding="utf-8"))
    assert state["daily"] == {"requests": 1, "tokens": 15}
    assert state["tasks"][session_id] == {"requests": 2, "tokens": 80}

    task_token_limits = {
        "per_task": {"requests": 10, "tokens": 40},
        "per_day": {"requests": 10, "tokens": 1000},
    }
    task_token_root = root / "task-token"
    task_token_root.mkdir()
    token_task = CloudBudget(
        task_token_root,
        "cccccccc-cccc-cccc-cccc-cccccccccccc",
        task_token_limits,
        clock,
    )
    token_task.reserve("fake", "tool-model", 10, 20)
    try:
        token_task.check("fake", "tool-model", 11, 0)
    except CloudBudgetError as exc:
        assert "per-task token cap" in str(exc)
    else:
        raise AssertionError("per-task token cap was not enforced")

    day_limits = {
        "per_task": {"requests": 10, "tokens": 1000},
        "per_day": {"requests": 3, "tokens": 150},
    }
    other = CloudBudget(
        root,
        "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa",
        day_limits,
        clock,
    )
    other.reserve("fake", "tool-model", 5, 10)
    other.reserve("fake", "tool-model", 5, 10)
    try:
        other.check("fake", "tool-model", 1, 1)
    except CloudBudgetError as exc:
        assert "per-day request cap" in str(exc)
    else:
        raise AssertionError("per-day request cap was not enforced")

    day_token_limits = {
        "per_task": {"requests": 10, "tokens": 1000},
        "per_day": {"requests": 10, "tokens": 40},
    }
    day_token_root = root / "day-token"
    day_token_root.mkdir()
    token_a = CloudBudget(
        day_token_root,
        "dddddddd-dddd-dddd-dddd-dddddddddddd",
        day_token_limits,
        clock,
    )
    token_a.reserve("fake", "tool-model", 10, 10)
    token_b = CloudBudget(
        day_token_root,
        "eeeeeeee-eeee-eeee-eeee-eeeeeeeeeeee",
        day_token_limits,
        clock,
    )
    try:
        token_b.check("fake", "tool-model", 11, 10)
    except CloudBudgetError as exc:
        assert "per-day token cap" in str(exc)
    else:
        raise AssertionError("per-day token cap was not enforced")

    assert (root / "state" / "agent-cloud-budget.json").stat().st_mode & 0o777 == 0o600

print("agent cloud budget: OK")
