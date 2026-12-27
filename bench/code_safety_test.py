import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench"))

from code import run


assert run("def add(a, b): return a + b", "add", [[1, 2], [-1, 1]]) == [
    ["ok", 3],
    ["ok", 0],
]

with tempfile.TemporaryDirectory() as temp:
    marker = pathlib.Path(temp) / "host-marker"
    code = (
        "def write(path):\n"
        "    try:\n"
        "        open(path, 'w').write('escaped')\n"
        "    except OSError:\n"
        "        return 'blocked'\n"
        "    return 'wrote'\n"
    )
    assert run(code, "write", [[str(marker)]]) == [["ok", "blocked"]]
    assert not marker.exists()

network_code = (
    "def connect():\n"
    "    import socket\n"
    "    try:\n"
    "        socket.create_connection(('1.1.1.1', 80), timeout=1)\n"
    "    except OSError:\n"
    "        return 'blocked'\n"
    "    return 'connected'\n"
)
assert run(network_code, "connect", [[]]) == [["ok", "blocked"]]
print("benchmark code execution is sandboxed: OK")
