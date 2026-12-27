"""Permission policy tests for automatic reads, approvals, and hard denials."""
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.permissions import Permissions, PermissionsError, load_rules, sandbox_self_test
from agent import cli
from agent.tools import AgentToolError, AgentTools


def check(label, result):
    assert result, label
    print("PASS " + label)


def test_read_auto():
    permissions = Permissions()
    check("reads are automatic", permissions.authorize({"name": "read_file"}) == (True, ""))


def test_write_asks():
    permissions = Permissions()
    allowed, reason = permissions.authorize({"name": "edit_file"})
    check("writes are denied without approval", not allowed and "approval required" in reason)
    check("yes authorizes write tools", Permissions(yes=True).authorize({"name": "edit_file"}) == (True, ""))
    check(
        "yes authorizes checkpointed moves",
        Permissions(yes=True).authorize({"name": "move_file", "args": {"src": "a.txt", "dst": "b.txt"}})[0],
    )
    move_permissions = Permissions(yes=True, rules={
        "deny_tools": [],
        "protected_paths": ["private/**"],
        "read_only_paths": [],
    })
    check(
        "move_file refuses protected source and destination paths",
        not move_permissions.authorize({"name": "move_file", "args": {"src": "a.txt", "dst": "private/b.txt"}})[0],
    )


def test_delete_denied_even_with_yes():
    allowed, reason = Permissions(yes=True).authorize({"name": "delete_file"})
    check("delete remains denied with --yes", not allowed and "always denied" in reason)


def test_modes_and_rules():
    edit = {"name": "edit_file", "args": {"path": "note.txt"}}
    bash = {"name": "bash", "args": {"command": "python3 -V"}}
    plan = Permissions(yes=True, mode="plan")
    check("plan mode permits reads only", plan.authorize({"name": "read_file"})[0] and not plan.authorize(edit)[0])

    accept_edits = Permissions(mode="accept-edits")
    check("accept-edits approves file edits but not commands", accept_edits.authorize(edit)[0] and not accept_edits.authorize(bash)[0])

    try:
        Permissions(mode="sandbox-auto")
    except PermissionsError as exc:
        check("sandbox-auto requires a successful self-test", "self-test" in str(exc))
    else:
        raise AssertionError("sandbox-auto started without self-test")
    auto = Permissions(mode="sandbox-auto", sandbox_verified=True)
    check("verified sandbox-auto permits writes", auto.authorize(bash)[0])

    rules = {
        "deny_tools": ["grep"],
        "protected_paths": ["private/**"],
        "read_only_paths": ["config/**"],
    }
    ruled = Permissions(yes=True, rules=rules)
    check("rules can deny a tool", not ruled.authorize({"name": "grep", "args": {}})[0])
    check("rules protect configured paths", not ruled.authorize({"name": "read_file", "args": {"path": "private/key.txt"}})[0])
    check("rules keep configured paths read-only", not ruled.authorize({"name": "edit_file", "args": {"path": "config/app.json"}})[0])
    with tempfile.TemporaryDirectory() as temp:
        repo = pathlib.Path(temp)
        config = repo / ".sim" / "permissions.json"
        config.parent.mkdir()
        config.write_text(
            '{"version":1,"deny_tools":["grep"],"protected_paths":["private/**"],"read_only_paths":["config/**"]}',
            encoding="utf-8",
        )
        check("permissions file loads", load_rules(repo) == rules)
        (repo / "private").mkdir()
        (repo / "private" / "key.txt").write_text("protected", encoding="utf-8")
        tools = AgentTools(repo, protected_paths=ruled.protected_paths)
        try:
            tools.read_file("private/key.txt")
        except AgentToolError as exc:
            check("tools enforce protected paths", "protected" in str(exc))
        else:
            raise AssertionError("protected path was readable")
        read_only_tools = AgentTools(repo, read_only_paths=ruled.read_only_paths)
        try:
            read_only_tools.write_file("config/new.json", "{}")
        except AgentToolError as exc:
            check("tools enforce read-only rules", "read-only" in str(exc))
        else:
            raise AssertionError("read-only path was writable")


def test_sandbox_missing():
    passed, reason = sandbox_self_test("/missing/bubblewrap")
    check("sandbox self-test detects missing bwrap", not passed and "unavailable" in reason)
    original_probe = cli.sandbox_self_test
    original_model = cli.ModelIO
    cli.sandbox_self_test = lambda: sandbox_self_test("/missing/bubblewrap")

    def unexpected_model(_):
        raise AssertionError("model must not start")

    cli.ModelIO = unexpected_model
    try:
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            task = root / "task.md"
            task.write_text("Do not start.", encoding="utf-8")
            status = cli.main(["--mode", "sandbox-auto", "--task", str(task), "--repo", str(root)])
        check("CLI refuses sandbox-auto before starting the model", status == 1)
    finally:
        cli.sandbox_self_test = original_probe
        cli.ModelIO = original_model
    passed, reason = sandbox_self_test()
    check("sandbox self-test verifies network and outside-write isolation", passed and "blocked" in reason)


if len(sys.argv) == 1 or sys.argv[1] == "permissions":
    test_read_auto()
    test_write_asks()
    test_delete_denied_even_with_yes()
    test_modes_and_rules()
    test_sandbox_missing()
    print("agent permissions: OK")
