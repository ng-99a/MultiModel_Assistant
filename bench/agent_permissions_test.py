"""Permission policy tests for automatic reads, approvals, and hard denials."""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.permissions import Permissions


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


def test_delete_denied_even_with_yes():
    allowed, reason = Permissions(yes=True).authorize({"name": "delete_file"})
    check("delete remains denied with --yes", not allowed and "always denied" in reason)


if len(sys.argv) == 1 or sys.argv[1] == "permissions":
    test_read_auto()
    test_write_asks()
    test_delete_denied_even_with_yes()
    print("agent permissions: OK")
