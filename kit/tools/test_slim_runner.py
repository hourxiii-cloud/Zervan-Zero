#!/usr/bin/env python3
"""Self-test of the regression runner inside verify_slim.py. Runs in temporary folders; the repository is not touched.

    python3 -I -B kit/tools/test_slim_runner.py

The runner must report every listed test that passes as ok, and must never report ok for one that fails, is skipped, does not
exist, is misspelled, or only looks as if it ran. Every test must come from its own file in its own folder, and the code it
tests from the one folder declared for that scope (SCOPES)."""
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


FILES = {"tests/test_c.py": CLASSES, "tests/test_f.py": FUNCTIONS, "test_top.py": FUNCTIONS, "stage/x/bridge/__init__.py": "",
         "stage/x/bridge/part.py": "VALUE = 7\n", "stage/x/tests/test_s.py": STAGE}


def run(start, ids, files=FILES, base="", touched=None):
    """Statuses the runner reports for ids listed under start, or None when it exits with an error. touched: a file name to
    look for in the tree afterwards; the result is then (statuses, whether it exists)."""
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "root"
        for name, text in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            if isinstance(text, Path):
                (root / name).symlink_to(root / text)
            else:
                (root / name).write_text(text)
        runner, listed, out = (Path(folder) / n for n in ("runner.py", "listed.json", "out.json"))
        runner.write_text(S.RUNNER)
        listed.write_text(json.dumps({start: ids}))
        cp = subprocess.run([sys.executable, "-I", "-B", str(runner), str(root), start, str(listed), str(out), base],
                            capture_output=True, text=True)
        found = json.loads(out.read_text()) if cp.returncode == 0 else None
        return found if touched is None else (found, (root / touched).exists())


check("RN1 a passing test method and a passing plain function are both ok",
      run("tests", ["test_c.T.test_good", "test_f.test_good"]) == {"test_c.T.test_good": "ok", "test_f.test_good": "ok"})
check("RN2 plain functions at the top of the tree run", run("", ["test_top.test_good"]) == {"test_top.test_good": "ok"})
check("RN3 a stage's tests can import the stage's own packages",
      run("stage/x/tests", ["test_s.test_stage"], base="stage/x") == {"test_s.test_stage": "ok"})
check("RN4 a failing method and a skipped method are not ok",
      run("tests", ["test_c.T.test_bad", "test_c.T.test_skip"]) == {"test_c.T.test_bad": "FAIL", "test_c.T.test_skip": "SKIP"})
for n, name, want in ((5, "test_bad", "FAIL"), (6, "test_error", "ERROR"), (7, "test_returns", "FAIL"), (8, "test_yields", "FAIL"),
                      (9, "test_async", "FAIL"), (10, "test_needs", "ERROR")):
    check(f"RN{n} a plain function that must not count: {name}", run("tests", [f"test_f.{name}"]) == {f"test_f.{name}": want})
check("RN11 a misspelled, missing or non-test name is reported as not found",
      run("tests", ["test_c.T.test_goood", "test_f.test_goood", "test_f.helper", "test_f.test_value"]) == {})
check("RN12 a listed function whose module does not exist is not found", run("tests", ["test_none.test_good"]) == {})
check("RN13 a test that is not listed does not run", run("tests", ["test_f.test_good"]) == {"test_f.test_good": "ok"})

# Seat B, PR-26 R1: B-PR26-R1-01 (test source) and B-PR26-R1-02 (import source)
ONE, METHOD = "def test_a(): pass\n", "import unittest\nclass T(unittest.TestCase):\n    def test_a(self): pass\n"
MARK = "open('ran', 'w').close()\n"
S_, S_BASE = "st/tests", "st"


def scoped(ids, files, base=S_BASE, **kw):
    return run(S_, ids, {"st/tests/test_other.py": ONE, **files}, base, **kw)


check("RN14 a function missing from its folder is not found, and the same-named file elsewhere is never executed",
      scoped(["test_m.test_a"], {"test_m.py": MARK + ONE, "st/test_m.py": MARK + ONE}, touched="ran") == ({}, False)
      and scoped(["test_m.test_a"], {"test_m.py": MARK + ONE}, base="", touched="ran") == ({}, False))
check("RN15 a method missing from its folder is not found when another test there imports a class of that name",
      scoped(["test_m.T.test_a"], {"st/test_m.py": METHOD, "st/tests/test_other.py": "from test_m import T\n"}) == {})
check("RN16 a function that the listed file only imports is not found",
      scoped(["test_m.test_a"], {"st/helper.py": ONE, "st/tests/test_m.py": "from helper import test_a\n"}) == {})
check("RN17 a method inherited from a shared base class still counts for the listed file",
      scoped(["test_m.T.test_a"], {"st/shared.py": "class B:\n    def test_a(self): pass\n",
             "st/tests/test_m.py": "import unittest\nfrom shared import B\nclass T(B, unittest.TestCase): pass\n"})
      == {"test_m.T.test_a": "ok"})
USES = {"st/tests/test_m.py": "from bridge import V\ndef test_a(): assert V == 'stage'\n"}
check("RN18 a stage's own package is used, not a same-named one at the root",
      scoped(["test_m.test_a"], {**USES, "bridge/__init__.py": "V = 'root'\n", "st/bridge/__init__.py": "V = 'stage'\n"})
      == {"test_m.test_a": "ok"})
check("RN19 a root scope uses the root's package, not a stage's",
      scoped(["test_m.test_a"], {**USES, "bridge/__init__.py": "V = 'stage'\n", "st/bridge/__init__.py": "V = 'wrong'\n"}, "")
      == {"test_m.test_a": "ok"})
check("RN20 a missing stage package is never replaced by the root's",
      scoped(["test_m.test_a"], {**USES, "bridge/__init__.py": "V = 'stage'\n"}) is None)
check("RN21 a stage module shadowed by one that is already loaded stops the run",
      scoped(["test_m.test_a"], {"st/tests/test_m.py": "import json\n" + ONE, "st/json.py": ""}) is None)
check("RN22 a package in the test folder that hides the stage's own stops the run",
      scoped(["test_m.test_a"], {**USES, "st/tests/bridge/__init__.py": "V = 'stage'\n", "st/bridge/__init__.py": ""}) is None)
check("RN23 a module swapped in while a test runs stops the run",
      scoped(["test_m.test_a"], {"st/late.py": "", "x/late.py": "", "st/tests/test_m.py":
             "def test_a():\n    import sys; sys.path.insert(0, 'x'); import late\n"}) is None)
check("RN24 a listed test file that is a folder is not found",
      scoped(["test_m.test_a"], {"st/tests/test_m/x.py": "", "test_m.py": ONE}, base="") == {})
check("RN26 a wrong import source stops the run before any test runs",
      scoped(["test_m.test_a"], {"st/tests/test_m.py": "import bridge\ndef test_a(): open('ran', 'w').close()\n",
             "st/tests/bridge/__init__.py": "", "st/bridge/__init__.py": ""}, touched="ran") == (None, False))
check("RN27 a module of the test folder shadowed by one that is already loaded stops the run",
      scoped(["test_m.test_a"], {"st/tests/test_m.py": "import json\n" + ONE, "st/tests/json.py": ""}) is None)
check("RN28 a listed test file that is a link is not found, and what it points to is never executed",
      scoped(["test_m.test_a"], {"st/tests/test_m.py": Path("away/test_m.py"), "away/test_m.py": MARK + ONE}, touched="ran")
      == ({}, False))
listed = json.loads((Path(__file__).resolve().parents[1] / "QUALIFIED_TESTS.json").read_text(encoding="utf-8"))
check("RN25 every qualified test folder has a declared import source, and none is declared without tests",
      sorted(listed) == sorted(S.SCOPES))

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
