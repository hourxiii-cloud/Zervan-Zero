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
check("RN15 a method missing from its folder is not found when another listed test there imports a class of that name",
      scoped(["test_m.T.test_a", "test_other.U.test_a"], {"st/test_m.py": METHOD, "st/tests/test_other.py":
             "from test_m import T\n" + METHOD.replace("class T", "class U")}) == {"test_other.U.test_a": "ok"})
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

# Seat B, PR-26 R2: B-PR26-R2-01 (code outside the scope) and B-PR26-R2-02 (test bodies that never run)
OUT = "open('ran', 'w').close()\n"
PATH = "import sys; sys.path.insert(0, '.')\n"
LOAD = ("import importlib.util as u\ns = u.spec_from_file_location('x', '{}'); m = u.module_from_spec(s)\n"
        "s.loader.exec_module(m)\n")


def outside(code, where="away.py", base=S_BASE):
    return scoped(["test_m.test_a"], {"st/tests/test_m.py": code, where: OUT}, base, touched="ran") == (None, False)


check("RN29 a root-only module is stopped before it runs, imported by the test file or while the test runs",
      outside(PATH + "import away\n" + ONE) and outside("def test_a():\n    import sys; sys.path.insert(0, '.'); import away\n"))
check("RN30 so is one that is loaded by path, run as a script, executed from its text, or hidden by the test",
      outside(LOAD.format("away.py") + ONE) and outside("import runpy; runpy.run_path('away.py')\n" + ONE)
      and outside("exec(compile(open('away.py').read(), 'away.py', 'exec'))\n" + ONE)
      and outside("def test_a():\n    try:\n        import sys; sys.path.insert(0, '.'); import away\n    except ImportError: pass\n"))
check("RN31 a root scope may not run a package copy or a stage",
      outside(LOAD.format("packages/p/away.py") + ONE, "packages/p/away.py", "")
      and outside(LOAD.format("stage/y/away.py") + ONE, "stage/y/away.py", ""))
check("RN32 a root scope may run the root's own code, and any scope a file it writes outside the tree",
      scoped(["test_m.test_a"], {"st/tests/test_m.py": LOAD.format("away.py") + ONE, "away.py": ""}, "") == {"test_m.test_a": "ok"}
      and scoped(["test_m.test_a"], {"st/tests/test_m.py": "import tempfile, os\nd = tempfile.mkdtemp(dir='..')\n"
                 "p = os.path.join(d, 't.py'); open(p, 'w').close()\n" + LOAD.replace("'{}'", "p") + ONE}) == {"test_m.test_a": "ok"})

check("RN39 a stage's tests may not start a process, where code cannot be followed; a root scope's may",
      all(scoped(["test_m.test_a"], {"st/tests/test_m.py": "import os, subprocess, sys\ndef test_a():\n    " + c + "\n"}) is None
          for c in ("subprocess.run([sys.executable, '-c', ''])", "os.system('true')"))
      and scoped(["test_m.test_a"], {"st/tests/test_m.py": "import subprocess, sys\ndef test_a(): "
                 "subprocess.run([sys.executable, '-c', ''], check=True)\n"}, "") == {"test_m.test_a": "ok"})

check("RN40 a stage's test that copes with an absent module still runs, although the root has one of that name",
      scoped(["test_m.test_a"], {"st/tests/test_m.py": "try:\n    import away\nexcept ImportError:\n    away = None\n"
             "def test_a(): assert away is None\n", "away.py": OUT}, touched="ran") == ({"test_m.test_a": "ok"}, False))


def method(body, base="TestCase", top=""):
    """Status of T.test_a in a scoped file, 'none' when it is not reported."""
    found = scoped(["test_m.T.test_a"], {"st/tests/test_m.py":
                   f"import functools, unittest\n{top}class T(unittest.{base}):\n" + "".join(f"    {x}\n" for x in body)})
    return (found or {}).get("test_m.T.test_a", "none")


GOOD = "def test_a(self): pass"
check("RN33 async, generator, async generator and value-returning methods are not ok",
      [method(b) for b in (["async def test_a(self): self.fail()"], ["def test_a(self):", "    yield", "    self.fail()"],
                           ["async def test_a(self):", "    yield"], ["def test_a(self): return True"],
                           ["async def b(self): self.fail()", "def test_a(self): return self.b()"])] == ["FAIL"] * 5)
check("RN34 a supported async test runs: ok when it passes, FAIL when it fails or returns a value",
      [method(b, "IsolatedAsyncioTestCase") for b in (["async def test_a(self): self.assertTrue(True)"], [GOOD],
       ["async def test_a(self): self.fail()"], ["async def test_a(self): return 1"], ["async def test_a(self):", "    yield"])]
      == ["ok", "ok", "FAIL", "FAIL", "FAIL"])
check("RN35 a supported async fixture runs",
      method(["async def asyncSetUp(self): self.x = 1", "async def test_a(self): self.assertEqual(self.x, 1)"],
             "IsolatedAsyncioTestCase") == "ok"
      and method(["async def asyncSetUp(self): self.fail()", GOOD], "IsolatedAsyncioTestCase") == "FAIL")
check("RN36 a test whose own fixture would never run is not ok",
      all(method([f, GOOD]) != "ok" and method([f, GOOD], "IsolatedAsyncioTestCase") != "ok" for f in
          ("async def setUp(self): self.fail()", "def tearDown(self): yield")) and method(["async def asyncSetUp(self): pass", GOOD]) != "ok"
      and method(["def setUp(self): self.addCleanup(self.c)", "async def c(self): self.fail()", GOOD]) != "ok")
check("RN37 a test whose class or module fixture would never run is not ok",
      method(["@classmethod", "async def setUpClass(cls): pass", GOOD]) != "ok"
      and method(["@classmethod", "def tearDownClass(cls): yield", GOOD]) != "ok"
      and method([GOOD], top="async def setUpModule(): pass\n") != "ok" and method([GOOD], top="def tearDownModule(): yield\n") != "ok")
check("RN38 ordinary fixtures, cleanups and decorators still work, and a skip is still a skip",
      method(["def setUp(self):", "    self.x = 1; self.addCleanup(functools.partial(int)); self.addCleanup(self.c)",
              "def c(self): return 5", "def tearDown(self): return 5", "def test_a(self): self.assertEqual(self.x, 1)"]) == "ok"
      and method(["@unittest.skip('x')", GOOD]) == "SKIP" and method(["@unittest.expectedFailure", GOOD]) != "ok"
      and method(["def test_a(self):", "    with self.subTest(i=1): self.skipTest('x')"]) != "ok")

# Seat B, PR-26 R3: B-PR26-R3-01. Every rule on every configured scope, not on an example of one.
STAGE_HOME = "stage/azimuth_osprey"


def grid(name, cell):
    """cell(scope, base) returns (found, wanted); every configured scope must match."""
    wrong = [scope or "(top)" for scope, base in S.SCOPES.items() if len(set(map(repr, cell(scope, base)))) != 1]
    check(name + (f" -- wrong in {wrong}" if wrong else ""), S.SCOPES and not wrong)


def at(folder, name):
    return f"{folder}/{name}" if folder else name


def cell(scope, body, files=None, names=("test_m.test_a",)):
    """(status of the first name, whether any marked file ran) in one configured scope."""
    found, ran = run(scope, list(names), {at(scope, "test_m.py"): body, **(files or {})}, S.SCOPES[scope], touched="ran")
    return ("stopped" if found is None else found.get(names[0], "not found")), ran


def may_run(place, wanted):
    return lambda scope, base: (cell(scope, LOAD.format(place(scope, base)) + ONE, {place(scope, base): OUT}),
                                ("ok", True) if wanted(scope, base) else ("stopped", False))


grid("RN41 each scope may run its own folder", may_run(lambda s, b: at(s, "own.py"), lambda s, b: True))
grid("RN42 each scope may run its declared source", may_run(lambda s, b: at(b, "lib/own.py"), lambda s, b: True))
grid("RN43 only a root scope may run a root module", may_run(lambda s, b: "lib/away.py", lambda s, b: b == ""))
grid("RN44 no scope may run a package copy", may_run(lambda s, b: "packages/other/x.py", lambda s, b: False))
grid("RN45 no scope may run the package around a packaged test folder",
     may_run(lambda s, b: "packages/Zervan_Qualified_Math_Canon_Candidate/x.py", lambda s, b: False))
grid("RN46 no scope may run a stage that is not its own", may_run(lambda s, b: "stage/other/x.py", lambda s, b: False))
grid("RN47 only a stage's own tests may run that stage", may_run(lambda s, b: STAGE_HOME + "/x.py", lambda s, b: b == STAGE_HOME))
T_ = ("test_m.T.test_a",)
CASE = "import unittest\nclass T(unittest.TestCase):\n"
for number, name, body, names, wanted in (
        (48, "a passing function is ok", ONE, ("test_m.test_a",), "ok"),
        (49, "a passing method is ok", CASE + "    def test_a(self): pass\n", T_, "ok"),
        (50, "a failing method is FAIL", CASE + "    def test_a(self): self.fail()\n", T_, "FAIL"),
        (51, "an async method is FAIL", CASE + "    async def test_a(self): self.fail()\n", T_, "FAIL"),
        (52, "an async setUp is FAIL", CASE + "    async def setUp(self): self.fail()\n    def test_a(self): pass\n", T_, "FAIL")):
    grid(f"RN{number} in each scope, {name}", lambda s, b: (cell(s, body, names=names), (wanted, False)))
BESIDE = {"packages/__init__.py": "", "packages/p/__init__.py": "", "packages/p/test_n.py": OUT + ONE, "stage/__init__.py": "",
          "stage/y/__init__.py": "", "stage/y/test_n.py": OUT + ONE}
grid("RN53 in each scope, a test file that is not listed is never executed, beside the listed one or in a package or stage",
     lambda s, b: (cell(s, CASE + "    def test_a(self): pass\n", {**BESIDE, at(s, "test_n.py"): OUT + ONE}, T_), ("ok", False)))
ELSEWHERE = {"elsewhere/test_z.py": OUT + ONE + METHOD, "packages/p/test_z.py": OUT + ONE + METHOD}
grid("RN54 in each scope, a listed function or method whose file is missing is not found, and no namesake is executed",
     lambda s, b: ([cell(s, ONE, {**ELSEWHERE, **({"test_z.py": OUT + ONE + METHOD} if s else {})}, (n,))
                    for n in ("test_z.test_a", "test_z.T.test_a")], [("not found", False)] * 2))
listed = json.loads((Path(__file__).resolve().parents[1] / "QUALIFIED_TESTS.json").read_text(encoding="utf-8"))
check("RN25 every qualified test folder has a declared import source, and none is declared without tests",
      sorted(listed) == sorted(S.SCOPES))

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
