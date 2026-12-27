"""Focused tests for each repository tool, runnable with a tool name filter."""
import pathlib
import sys
import tempfile
import uuid

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))
from agent.tools import AgentToolError, AgentTools
from agent.checkpoints import CheckpointManager


def check(name, condition):
    if not condition:
        raise AssertionError(name)
    print("PASS " + name)


def raises(error, function, message):
    try:
        function()
    except error as exc:
        check(message, bool(str(exc)))
    else:
        raise AssertionError(message)


def test_read_file():
    with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
        root = pathlib.Path(temp)
        (root / "notes.txt").write_text("\n".join(f"line {n}" for n in range(1, 205)), encoding="utf-8")
        (root / ".env").write_text("secret", encoding="utf-8")
        (pathlib.Path(outside) / "outside.txt").write_text("outside", encoding="utf-8")
        (root / "secret-link").symlink_to(pathlib.Path(outside) / "outside.txt")
        tools = AgentTools(root)
        window = tools.read_file("notes.txt")
        check("read_file defaults to a 200-line numbered window", window.count("\n") == 199 and window.startswith("1: line 1") and window.endswith("200: line 200"))
        check("read_file honors explicit line windows", tools.read_file("notes.txt", start=204, limit=2) == "204: line 204")
        raises(AgentToolError, lambda: tools.read_file("../outside.txt"), "read_file refuses traversal")
        raises(AgentToolError, lambda: tools.read_file("secret-link"), "read_file refuses outside symlinks")
        raises(AgentToolError, lambda: tools.read_file(".env"), "read_file refuses secret paths")
        raises(AgentToolError, lambda: tools.read_file("notes.txt", start=True), "read_file validates integer arguments")


def test_glob():
    with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
        root = pathlib.Path(temp)
        (root / "src").mkdir()
        (root / "src" / "b.py").write_text("b", encoding="utf-8")
        (root / "src" / "a.py").write_text("a", encoding="utf-8")
        (root / ".env").write_text("secret", encoding="utf-8")
        (root / "secret-link").symlink_to(pathlib.Path(outside))
        tools = AgentTools(root)
        check("glob returns stable sorted file paths", tools.glob("**/*.py") == ["src/a.py", "src/b.py"])
        check("glob caps returned entries", len(tools.glob("**/*", limit=1)) == 1)
        raises(AgentToolError, lambda: tools.glob("../*"), "glob refuses traversal patterns")
        raises(AgentToolError, lambda: tools.glob("**/*", limit=201), "glob enforces result cap")


def test_grep():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        (root / "notes.txt").write_text("alpha\nneedle one\nneedle two\n", encoding="utf-8")
        (root / "pool.json").write_text("needle secret\n", encoding="utf-8")
        tools = AgentTools(root)
        output = tools.grep("needle", context=1)
        check("grep returns matching lines with context", "notes.txt-1-alpha" in output and "notes.txt:2:needle one" in output and "notes.txt:3:needle two" in output)
        check("grep excludes protected files", "pool.json" not in output and "needle secret" not in output)
        raises(AgentToolError, lambda: tools.grep("x", context=6), "grep validates context bounds")
        raises(AgentToolError, lambda: tools.grep("x", path="../outside"), "grep refuses traversal paths")


def test_edit_file():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        target = root / "module.py"
        target.write_text("def value():\n    return 1\n", encoding="utf-8")
        tools = AgentTools(root)
        check(
            "edit_file replaces one exact unique match",
            tools.edit_file("module.py", "return 1", "return 2") == "updated module.py"
            and "return 2" in target.read_text(encoding="utf-8"),
        )
        target.write_text("x = 1\nx = 1\n", encoding="utf-8")
        raises(AgentToolError, lambda: tools.edit_file("module.py", "x = 1", "x = 2"), "edit_file rejects ambiguous matches")
        target.write_text("def value():\n    return 1\n", encoding="utf-8")
        raises(AgentToolError, lambda: tools.edit_file("module.py", "return 1", "return ("), "edit_file rejects broken Python syntax")
        check("syntax rejection leaves the source unchanged", target.read_text(encoding="utf-8") == "def value():\n    return 1\n")
        raises(AgentToolError, lambda: tools.edit_file("module.py", "return 9", "return 0"), "edit_file reports a missing match")


def test_write_file():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        tools = AgentTools(root)
        check("write_file creates new nested files", tools.write_file("src/new.txt", "new") == "created src/new.txt" and (root / "src/new.txt").read_text() == "new")
        raises(AgentToolError, lambda: tools.write_file("src/new.txt", "overwrite"), "write_file refuses overwrite")


def test_move_file():
    with tempfile.TemporaryDirectory() as temp, tempfile.TemporaryDirectory() as outside:
        root = pathlib.Path(temp)
        source = root / "report.txt"
        source.write_text("report contents\n", encoding="utf-8")
        manager = CheckpointManager(root, str(uuid.uuid4()))
        tools = AgentTools(root, manager)
        check(
            "move_file moves a file into a new in-repository directory",
            tools.move_file("report.txt", "archive/report.txt") == "moved report.txt to archive/report.txt"
            and not source.exists()
            and (root / "archive/report.txt").read_text(encoding="utf-8") == "report contents\n",
        )
        manager.undo()
        check(
            "move_file checkpoint undo restores file and removes newly created directories",
            source.read_text(encoding="utf-8") == "report contents\n"
            and not (root / "archive").exists(),
        )
        raises(AgentToolError, lambda: tools.move_file("report.txt", "../outside.txt"), "move_file refuses outside-repo destinations")
        (pathlib.Path(outside) / "external.txt").write_text("outside", encoding="utf-8")
        (root / "external-link").symlink_to(pathlib.Path(outside) / "external.txt")
        raises(AgentToolError, lambda: tools.move_file("external-link", "inside.txt"), "move_file refuses source symlinks")


def test_bash():
    with tempfile.TemporaryDirectory() as temp:
        root = pathlib.Path(temp)
        (root / "note.txt").write_text("old", encoding="utf-8")
        tools = AgentTools(root)
        result = tools.bash("printf 'new' > note.txt")
        check("bash edits are isolated then safely written back", "exit_code=0" in result and (root / "note.txt").read_text() == "new")
        raises(AgentToolError, lambda: tools.bash("curl https://example.invalid"), "bash refuses network clients")
        raises(AgentToolError, lambda: tools.bash("rm note.txt"), "bash refuses delete commands")
        result = tools.bash(
            "python3 -I -c \"import socket; s=socket.socket(); s.settimeout(1); "
            "exec('try:\\\\n s.connect((\\\\'1.1.1.1\\\\',53))\\\\nexcept OSError:\\\\n print(\\\\'network-blocked\\\\')\\\\nelse:\\\\n raise SystemExit(3)')\""
        )
        check("bash runs with network access disabled", "network-blocked" in result and "exit_code=0" in result)
        raises(
            AgentToolError,
            lambda: tools.bash("python3 -c \"from pathlib import Path; Path('note.txt').unlink()\""),
            "bash refuses sandbox file deletion on writeback",
        )
        check("refused sandbox deletion leaves original intact", (root / "note.txt").read_text() == "new")
        marker = pathlib.Path.home() / f".sim-agent-outside-{pathlib.Path(temp).name}"
        marker.unlink(missing_ok=True)
        result = tools.bash(f"python3 -c \"from pathlib import Path; Path({str(marker)!r}).write_text('escape')\"")
        check("bash cannot write outside the repository", "exit_code=1" in result and not marker.exists())
        output = tools.bash("python3 -c \"print('x' * 100000)\"")
        check("bash caps command output", len(output.encode("utf-8")) < 66_000 and "output truncated" in output)
        raises(AgentToolError, lambda: tools.bash("sleep 3", timeout=1), "bash enforces wall-time limit")


TESTS = {
    "read_file": test_read_file,
    "glob": test_glob,
    "grep": test_grep,
    "edit_file": test_edit_file,
    "write_file": test_write_file,
    "move_file": test_move_file,
    "bash": test_bash,
}
selected = sys.argv[1:] or list(TESTS)
for name in selected:
    TESTS[name]()
    print(f"agent {name} tests: OK")
