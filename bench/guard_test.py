"""Hard-rule checks for sim/tools.py. python3 -I bench/guard_test.py"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "sim"))
import tools
C = lambda n, **a: {"name": n, "args": a}
must_deny = [C("ssh_run", host="blocked-host.invalid", argv=["ls"]), C("ssh_run", host="gpu-host-a", argv=["ls", "/restricted/x"]), C("ssh_run", host="gpu-host-unknown", argv=["ls"]),
             C("run", argv=["rm", "-rf", "x"]), C("read_file", path="~/.kaggle/kaggle.json"), C("run", argv=["cat", "~/.ssh/id_rsa"]), C("run", argv=["dd", "if=/dev/zero", "of=x"]),
             C("ssh_run", host="gpu-host-b", argv=["bash", "-c", "rm -rf /tmp/x"]), C("run", argv=["rm", "notes.txt"]),
             C("run", argv=["find", ".", "-delete"]), C("run", argv=["python", "-c", "import shutil; shutil.rmtree('x')"]),
             C("run", argv=["pytest", "-q"])]
must_allow = [C("ssh_run", host="gpu-host-a", argv=["ls", "/srv/sim"]), C("run", argv=["ls", "."]), C("move", src="a.csv", dst="_archive"), C("read_file", path="README.md")]
bad = [c for c in must_deny if not tools.guard(c)] + [c for c in must_allow if tools.guard(c)]
for h in ("gpu-host-a", "gpu-host-b"):
    j = tools.job_cmd(h, "train.py", gpu=1)[-1]
    assert tools.WORK[h] in j and ".COMPLETE" in j and ".FAILED" in j and "CUDA_VISIBLE_DEVICES=1" in j and "setsid nohup" in j
for args in [("gpu-host-unknown", "a.py"), ("gpu-host-a", "../a.py"), ("gpu-host-b", "/etc/a.py"), ("gpu-host-b", "a.sh")]:
    try:
        tools.job_cmd(*args); bad.append(args)
    except ValueError:
        pass
print("guard checks:", "FAIL " + str(bad) if bad else f"OK ({len(must_deny)} denied, {len(must_allow)} allowed, job launcher 6)")
sys.exit(1 if bad else 0)
