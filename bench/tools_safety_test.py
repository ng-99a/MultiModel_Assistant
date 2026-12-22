"""Regression checks for command, code-execution, and tidy-journal safety."""
import json, os, pathlib, sys, tempfile
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "sim"))
import tools

C = lambda name, **args: {"name": name, "args": args}

for argv in (
    ["rm", "notes.txt"],
    ["find", ".", "-delete"],
    ["python", "-c", "import shutil; shutil.rmtree('/tmp/data')"],
    ["pytest", "-q"],
):
    assert tools.guard(C("run", argv=argv)), argv
for argv in (["ls", "."], ["grep", "-n", "needle", "notes.txt"]):
    assert tools.guard(C("run", argv=argv)) is None, argv

with tempfile.TemporaryDirectory() as outside:
    target = pathlib.Path(outside, "escaped.txt")
    ok, _ = tools.run_python(f"open({str(target)!r}, 'w').write('escaped')")
    assert not ok and not target.exists()

network_probe = (
    "import socket\n"
    "s = socket.socket()\n"
    "s.settimeout(1)\n"
    "try:\n"
    "    s.connect(('1.1.1.1', 53))\n"
    "except OSError:\n"
    "    pass\n"
    "else:\n"
    "    raise SystemExit(1)\n"
)
ok, err = tools.run_python(network_probe)
assert ok, err

with tempfile.TemporaryDirectory() as directory:
    root = pathlib.Path(directory)
    (root / "a.txt").write_text("a")
    (root / "b.txt").write_text("b")
    journal = root / ".sim_undo.json"
    original_rename = pathlib.Path.rename

    def fail_second_rename(path, target):
        if path == root / "b.txt":
            raise OSError("injected second-move failure")
        return original_rename(path, target)

    try:
        with patch.object(pathlib.Path, "rename", fail_second_rename):
            tools.apply_moves(root, [("a.txt", "archive/a.txt"), ("b.txt", "archive/b.txt")], journal)
    except OSError as exc:
        assert str(exc) == "injected second-move failure"
    else:
        raise AssertionError("expected the injected move failure")
    assert journal.exists()
    tools.undo(root, journal)
    assert (root / "a.txt").read_text() == "a"
    assert (root / "b.txt").read_text() == "b"

with tempfile.TemporaryDirectory() as directory:
    root = pathlib.Path(directory)
    journal = root / ".sim_undo.json"
    for name in ("a.txt", "b.txt"):
        (root / name).write_text(name)
        tools.apply_moves(root, [(name, f"archive/{name}")], journal)
    assert len(json.loads(journal.read_text())) == 2
    tools.undo(root, journal)
    assert all((root / name).read_text() == name for name in ("a.txt", "b.txt"))

with tempfile.TemporaryDirectory() as directory:
    root = pathlib.Path(directory)
    (root / "note.txt").write_text("note")
    relative_root = pathlib.Path(os.path.relpath(root, pathlib.Path.cwd()))
    journal = relative_root / ".sim_undo.json"
    tools.apply_moves(relative_root, [("note.txt", "archive/note.txt")], journal)
    tools.undo(relative_root, journal)
    assert (root / "note.txt").read_text() == "note"

print("tools safety: OK")
