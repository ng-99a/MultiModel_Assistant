"""Tests for the polyglot and evalplus runners. No model, API key or dataset download needed.
  python3 bench/harness_test.py
Needs evalplus installed (for the import) and bubblewrap (the grading test is skipped without it)."""
import contextlib, importlib.util, io, json, pathlib, shutil, sys, tempfile, unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, HERE / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


poly = load("poly", "polyglot/run.py")
gen = load("gen", "evalplus/gen.py")


class Base(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = pathlib.Path(d.name)


class Resume(Base):
    def test_cut_off_and_empty_rows_run_again(self):
        out = self.tmp / "r.jsonl"
        out.write_text('{"task_id": "a", "solution": "x = 1"}\n{"task_id": "b", "solution": ""}\n'
                       '{"task_id": "c", "solution": "", "blocked": true}\n{"task_id": "d", "solu')
        self.assertEqual([r["task_id"] for r in gen.read_rows(out)], ["a", "c"])
        self.assertEqual(len(out.read_text().splitlines()), 2)

    def test_changed_settings_are_refused(self):
        for mod in (gen, poly):
            out = self.tmp / f"{mod.__name__}.jsonl"
            mod.check_settings(out, {"model": "a"})
            mod.check_settings(out, {"model": "a"})
            with self.assertRaises(SystemExit):
                mod.check_settings(out, {"model": "b"})


class ProviderFailure(Base):
    def run_gen(self, behaviour):
        out = self.tmp / "s.jsonl"

        class FakePool:
            cfg = {}
            def ask(self, *args, **kwargs):
                return behaviour()
            def wait_time(self, provider):
                return None

        argv = ["gen.py", "--mode", "single", "--model", "p/m", "--out", str(out)]
        with mock.patch.object(sys, "argv", argv), mock.patch.object(gen.pool, "Pool", FakePool), \
                mock.patch.object(gen, "get_human_eval_plus", lambda: {"t/0": {"prompt": "def f():"}}), \
                contextlib.redirect_stdout(io.StringIO()):
            gen.main()
        return gen.read_rows(out)

    def test_error_is_retried_even_if_it_mentions_blocked(self):
        def fail():
            raise gen.pool.PoolError("no provider answered; tried p/blocked-model:503")
        self.assertEqual(self.run_gen(fail), [])
        rows = self.run_gen(lambda: {"text": "```python\ndef f():\n    pass\n```", "usage": {}})
        self.assertEqual(len(rows), 1)

    def test_privacy_filter_is_recorded(self):
        def fail():
            raise gen.pool.PoolError("blocked: prompt looks private")
        self.assertTrue(self.run_gen(fail)[0]["blocked"])


class Staging(Base):
    def test_nested_path(self):
        (self.tmp / "src/a/b").mkdir(parents=True)
        (self.tmp / "src/a/b/s.py").write_text("ok")
        poly.stage(self.tmp / "src", self.tmp / "dst", "a/b/s.py")
        self.assertEqual((self.tmp / "dst/a/b/s.py").read_text(), "ok")

    def test_bad_paths_and_symlinks(self):
        (self.tmp / "link").symlink_to("/etc")
        for name in ("/etc/passwd", "../x", "a/../../x", "link/passwd", "link"):
            with self.assertRaises(ValueError, msg=name):
                poly.safe_path(self.tmp, name)


@unittest.skipUnless(shutil.which("bwrap"), "bubblewrap not installed")
class Grading(Base):
    def test_pass_fail_and_tmp(self):
        ex, work = self.tmp / "ex", self.tmp / "work"
        ex.mkdir(), work.mkdir()
        (ex / "s_test.py").write_text(
            "import unittest, pathlib, s\nclass T(unittest.TestCase):\n    def test(self):\n"
            "        p = pathlib.Path('/tmp/f'); p.write_text('1'); self.assertEqual(s.f(), int(p.read_text()))\n")
        (ex / "s.py").write_text("")
        files = {"solution": ["s.py"], "test": ["s_test.py"]}
        for n, (body, expected) in enumerate((("return 1", True), ("return 2", False))):
            (work / "s.py").write_text(f"def f():\n    {body}\n")
            (self.tmp / str(n)).mkdir()
            passed, log = poly.grade(ex, work, files, self.tmp / str(n))
            self.assertEqual(passed, expected, log)


if __name__ == "__main__":
    unittest.main()
