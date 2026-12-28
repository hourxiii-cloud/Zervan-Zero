#!/usr/bin/env python3
"""Self-test of the regression runner inside verify_slim.py. Runs in temporary folders; the repository is not touched.

    python3 -I -B kit/tools/test_slim_runner.py

The runner must report every listed test that passes as ok, and must never report ok for one that fails, is skipped, does not
exist, is misspelled, or only looks as if it ran."""
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("slim_under_test", Path(__file__).resolve().parents[1] / "verify_slim.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
results = []


def check(name, good):
    results.append(bool(good))
    print(("PASS  " if good else "FAIL  ") + name)


CLASSES = """import unittest
class T(unittest.TestCase):
    def test_good(self): pass
    def test_bad(self): self.fail()
    def test_skip(self): self.skipTest("x")
"""
FUNCTIONS = """def test_good(): assert True
def test_bad(): assert False
def test_error(): raise KeyError("x")
def test_returns(): return False
def test_yields(): yield 1
async def test_async(): assert False
def test_needs(fixture): pass
def helper(): pass
test_value = 1
"""
STAGE = "from bridge.part import VALUE\ndef test_stage(): assert VALUE == 7\n"


def run(start, ids):
    """Statuses the runner reports for ids listed under start, or None when it exits with an error."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "root"
        for name, text in {"tests/test_c.py": CLASSES, "tests/test_f.py": FUNCTIONS, "test_top.py": FUNCTIONS,
                           "stage/x/bridge/__init__.py": "", "stage/x/bridge/part.py": "VALUE = 7\n",
                           "stage/x/tests/test_s.py": STAGE}.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(text)
        runner, listed, out = (Path(folder) / n for n in ("runner.py", "listed.json", "out.json"))
        runner.write_text(S.RUNNER)
        listed.write_text(json.dumps({start: ids}))
        cp = subprocess.run([sys.executable, "-I", "-B", str(runner), str(root), start, str(listed), str(out)],
                            capture_output=True, text=True)
        return json.loads(out.read_text()) if cp.returncode == 0 else None


check("RN1 a passing test method and a passing plain function are both ok",
      run("tests", ["test_c.T.test_good", "test_f.test_good"]) == {"test_c.T.test_good": "ok", "test_f.test_good": "ok"})
check("RN2 plain functions at the top of the tree run", run("", ["test_top.test_good"]) == {"test_top.test_good": "ok"})
check("RN3 a stage's tests can import the stage's own packages",
      run("stage/x/tests", ["test_s.test_stage"]) == {"test_s.test_stage": "ok"})
check("RN4 a failing method and a skipped method are not ok",
      run("tests", ["test_c.T.test_bad", "test_c.T.test_skip"]) == {"test_c.T.test_bad": "FAIL", "test_c.T.test_skip": "SKIP"})
for n, name, want in ((5, "test_bad", "FAIL"), (6, "test_error", "ERROR"), (7, "test_returns", "FAIL"), (8, "test_yields", "FAIL"),
                      (9, "test_async", "FAIL"), (10, "test_needs", "ERROR")):
    check(f"RN{n} a plain function that must not count: {name}", run("tests", [f"test_f.{name}"]) == {f"test_f.{name}": want})
check("RN11 a misspelled, missing or non-test name is reported as not found",
      run("tests", ["test_c.T.test_goood", "test_f.test_goood", "test_f.helper", "test_f.test_value"]) == {})
check("RN12 a listed function whose module does not exist stops the run", run("tests", ["test_none.test_good"]) is None)
check("RN13 a test that is not listed does not run", run("tests", ["test_f.test_good"]) == {"test_f.test_good": "ok"})

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
