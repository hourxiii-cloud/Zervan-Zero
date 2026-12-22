"""Self-test for the migration gate, ratchet and register (PR-01 rev 3).
Every Seat B mutation (M1-M12), every Seat B rev-2 executed attack (B-R2-01..06) and Seat C's own attacks are cases.
Run: python3 -I -B kit/migration/test_migration_gate.py   (needs git for the register cases)"""
import contextlib, hashlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, os.path.join(HERE, file))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


G = load("migration_gate", "migration_gate.py")
R = load("gate_ratchet", "gate_ratchet.py")
REG = load("register", "register.py")

CORE = '''def add(a, b):
    return a + b


def scale(x, k):
    return x * k


class Meter:
    def __init__(self):
        self.n = 0

    def read(self, v):
        return add(v, 0)


def deco(f):
    return f


@deco
def decorated(x):
    return x


def outer(n):
    def inner(m):
        return m + 1
    return inner(n)


if True:
    def cond_f():
        return 1
else:
    def cond_f():
        return 2
'''
TEST = '''import unittest
from pkg.core import add


def test_add():
    assert add(2, 3) == 5


class CoreTests(unittest.TestCase):
    def setUp(self):
        self.a = 2

    def helper(self):
        return self.a

    def test_add_method(self):
        self.assertEqual(add(self.helper(), 3), 5)


class SchemaTestCase(unittest.TestCase):
    def assert_ok(self, v):
        self.assertTrue(v)


class CoreFixtures(SchemaTestCase):
    def make(self):
        return 3

    def test_make(self):
        self.assert_ok(self.make())
'''
MAIN = ("from pkg.core import add, scale, Meter\nprint(add(1, 2), scale(2, 3), Meter().read(1))\n"
        "from pkg.core import decorated, outer, cond_f\nprint(decorated(1), outer(1), cond_f())\n")
FILES = {
    "pkg/core.py": CORE, "pkg/__init__.py": "", "main.py": MAIN, "tests/test_core.py": TEST,
    "tools/run.sh": "#!/bin/sh\npython3 main.py\n",
    "Makefile": "check:\n\tsh tools/run.sh && python3 -m pytest tests/test_core.py\n",
    "contracts/meter.schema.json": '{"type": "object"}\n', "data/table.bin": "0123456789\n",
}
SCALE_CALL = "from pkg.core import add, scale, Meter\nprint(add(1, 2), scale(2, 3), Meter().read(1))"
NO_SCALE = "from pkg.core import add, Meter\nprint(add(1, 2), Meter().read(1))"
OLD_SCALE = "def scale(x, k):\n    return x * k\n"


def sha(s):
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def build(root, files):
    for rel, body in files.items():
        p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "wb").write(body.encode() if isinstance(body, str) else body)
        if rel.endswith(".sh"):
            os.chmod(p, 0o755)


def required(root):
    req = []
    for rel in ("pkg/core.py", "tests/test_core.py", "tools/run.sh"):
        for q, u in G.units(os.path.join(root, rel))[0].items():
            req.append({"identity": f"{rel}::{q}", "path": rel, "qualname": q, "kind": "script" if q == "<script>" else "def",
                        "owner": "fixture", "body_sha256": u[0], "superseded_sha256": [], "artifact": False,
                        "executable": rel.endswith(".sh")})
    for rel, kind in (("contracts/meter.schema.json", "schema"), ("data/table.bin", "artifact")):
        req.append({"identity": f"{rel}::<artifact>", "path": rel, "qualname": "<artifact>", "kind": kind,
                    "owner": "fixture", "body_sha256": sha(FILES[rel]), "artifact": True})
    return req


def run(mutate=None, req_edit=None, excl=None, rulings=None):
    root = tempfile.mkdtemp()
    try:
        build(root, FILES); req = required(root)
        if req_edit:
            req_edit(req)
        if mutate:
            mutate(root)
        return G.gate(req, excl or [], rulings or {}, root)
    finally:
        shutil.rmtree(root)


def edit(rel, old, new):
    def f(root):
        p = os.path.join(root, rel); s = open(p).read(); assert old in s, (rel, old); open(p, "w").write(s.replace(old, new))
    return f


def write(rel, body):
    return lambda root: build(root, {rel: body})


def rm(rel):
    return lambda root: os.remove(os.path.join(root, rel))


def seq(*fs):
    return lambda root: [f(root) for f in fs]


def move(src, dst):
    def f(root):
        d = os.path.join(root, dst); os.makedirs(os.path.dirname(d), exist_ok=True); shutil.move(os.path.join(root, src), d)
        p = os.path.join(root, "main.py"); s = open(p).read(); open(p, "w").write(s.replace("pkg.core", "other.misc"))
    return f


def placed_copies(runtime_scale, kit_scale="return x * k"):
    """Module placed twice (layer1/ runtime and kit/layer1/ verification kit) with chosen scale bodies."""
    def f(root):
        for d, body in (("layer1", runtime_scale), ("kit/layer1", kit_scale)):
            build(root, {f"{d}/pkg/core.py": CORE.replace("return x * k", body)})
        os.remove(os.path.join(root, "pkg/core.py"))
    return f


V_RULING = lambda body: {"HG-V": {"versions": {"pkg/core.py::scale": body}}}
cases = [
    ("baseline", {}, None),
    ("M1 required function deleted (its module changes too)", {"mutate": edit("pkg/core.py", OLD_SCALE, "")}, (1, 3)),
    ("M2 required module deleted", {"mutate": rm("pkg/core.py")}, 2),
    ("M3 unauthorized body change", {"mutate": edit("pkg/core.py", "return x * k", "return x * k + 1")}, 3),
    ("M4 required artifact deleted", {"mutate": rm("data/table.bin")}, 4),
    ("M5 exclusion without valid ruling", {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-X",
                                                      "ruling_sha256": "0" * 64, "change_sha256": "1" * 64}],
                                            "mutate": edit("pkg/core.py", OLD_SCALE, "")}, (3, 5)),
    ("M6 identical body in unrelated module", {"mutate": move("pkg/core.py", "other/misc.py")}, 6),
    ("M7 present but disconnected", {"mutate": edit("main.py", SCALE_CALL, NO_SCALE)}, 7),
    ("M8 required schema deleted", {"mutate": rm("contracts/meter.schema.json")}, 8),
    ("M9 required shell script deleted", {"mutate": rm("tools/run.sh")}, 9),
    ("M10 test replaced with unconditional success", {"mutate": edit("tests/test_core.py", "assert add(2, 3) == 5", "assert True")}, 10),
    ("M11 superseded historical version substituted",
     {"mutate": edit("pkg/core.py", "return x * k", "return k * x"),
      "req_edit": lambda req: [r.update(superseded_sha256=[G.sha(b"def scale(x, k):\n    return k * x\n")])
                               for r in req if r["qualname"] == "scale"]}, 11),
    ("M12 approval reference mismatched to the change",
     {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-1", "ruling_sha256": "a" * 64, "change_sha256": "b" * 64}],
      "rulings": {"HG-1": {"sha256": "a" * 64, "covers": ["pkg/core.py::add"], "change_sha256": "c" * 64}},
      "mutate": edit("pkg/core.py", OLD_SCALE, "")}, (3, 12)),
    ("N1 nested function changed", {"mutate": edit("pkg/core.py", "return m + 1", "return m + 2")}, 3),
    ("N2 conditional duplicate definition removed (the else: line is module-level code too)",
     {"mutate": edit("pkg/core.py", "else:\n    def cond_f():\n        return 2\n", "")}, (1, 3)),
    ("N3 decorator changed", {"mutate": edit("pkg/core.py", "@deco\ndef decorated", "@deco\n@deco\ndef decorated")}, 3),
    ("N4 module only outside Zero's placement roots", {"mutate": seq(write("candidates/c1/pkg/core.py", CORE), rm("pkg/core.py"))}, 6),
    ("valid ruling excludes cleanly",
     {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-2", "ruling_sha256": "d" * 64, "change_sha256": "e" * 64}],
      "rulings": {"HG-2": {"sha256": "d" * 64, "covers": ["pkg/core.py::scale"], "change_sha256": "e" * 64},
                  "HG-2V": {"versions": {"pkg/core.py::<module>": G.enumerate_defs(CORE.replace(OLD_SCALE, ""))["<module>"][0]}}},
      "mutate": seq(edit("pkg/core.py", OLD_SCALE, ""), edit("main.py", SCALE_CALL, NO_SCALE))}, None),
    ("valid exclusion WITHOUT the module version ruling still fails on the module",
     {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-2", "ruling_sha256": "d" * 64, "change_sha256": "e" * 64}],
      "rulings": {"HG-2": {"sha256": "d" * 64, "covers": ["pkg/core.py::scale"], "change_sha256": "e" * 64}},
      "mutate": seq(edit("pkg/core.py", OLD_SCALE, ""), edit("main.py", SCALE_CALL, NO_SCALE))}, 3),
    # ---- Seat B rev-2 executed attacks
    ("B-R2-01 caller replaced by a comment naming the function",
     {"mutate": edit("main.py", SCALE_CALL, NO_SCALE + "  # scale(2, 3) used to be called here")}, 7),
    ("B-R2-01 as Seat B ran it: import kept, call replaced by a comment",
     {"mutate": edit("main.py", "print(add(1, 2), scale(2, 3), Meter().read(1))",
                     "print(add(1, 2), Meter().read(1))  # scale(2, 3) used to be called here")}, 7),
    ("B-R2-01b shell comment naming the script",
     {"mutate": seq(edit("Makefile", "sh tools/run.sh && ", "# sh tools/run.sh\n\t"))}, 7),
    ("B-R2-02 qualified call is the only reference",
     {"mutate": write("main.py", "import pkg.core\nprint(pkg.core.add(1, 2), pkg.core.scale(2, 3), pkg.core.Meter().read(1))\n"
                                 "print(pkg.core.decorated(1), pkg.core.outer(1), pkg.core.cond_f())\n")}, None),
    ("B-R2-03 corrupted runtime copy behind a correct kit copy", {"mutate": placed_copies("return 0")}, 3),
    ("B-R2-03b both placed copies correct", {"mutate": placed_copies("return x * k")}, None),
    ("B-R2-03c unit deleted from one placed copy", {"mutate": seq(placed_copies("return x * k"),
                                                                  edit("layer1/pkg/core.py", OLD_SCALE, ""))}, (1, 3)),
    ("B-R2-05 return before an unreachable assertion",
     {"mutate": edit("tests/test_core.py", "    assert add(2, 3) == 5", "    return\n    assert add(2, 3) == 5")}, 10),
    ("B-R2-05b if True: return before the assertion",
     {"mutate": edit("tests/test_core.py", "    assert add(2, 3) == 5", "    if True:\n        return\n    assert add(2, 3) == 5")}, 10),
    # ---- Seat C attacks
    ("C-01 name mentioned by a file that does not import the module",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE), write("unrelated.py", "def scale(): pass\nscale()\n"))}, 7),
    ("C-02 line endings changed to CRLF (exact bytes)", {"mutate": edit("pkg/core.py", OLD_SCALE, OLD_SCALE.replace("\n", "\r\n"))}, 3),
    ("C-03 artifact correct at root, wrong copy in layer1/",
     {"mutate": write("layer1/data/table.bin", "tampered\n")}, 3),
    ("C-04 artifact only outside its placement", {"mutate": seq(write("elsewhere/table.bin", FILES["data/table.bin"]), rm("data/table.bin"))}, 6),
    ("C-05 ambiguous Central version, no ruling",
     {"req_edit": lambda req: [r.update(body_sha256="", ambiguous_candidates=["x"]) for r in req if r["qualname"] == "scale"]}, 3),
    ("C-06 ambiguous Central version resolved by a version ruling",
     {"req_edit": lambda req: [r.update(body_sha256="", ambiguous_candidates=["x"]) for r in req if r["qualname"] == "scale"],
      "rulings": V_RULING(G.sha(b"def scale(x, k):\n    return x * k\n"))}, None),
    ("C-08 constructor and unittest setUp, never called by name, are connected",
     {}, None),
    ("C-09 constructor unconnected when its class is unreferenced",
     {"mutate": edit("main.py", "Meter().read(1)", "1")}, 7),
    ("C-10 tests named only by a workflow trigger filter (paths:) are not connected",
     {"mutate": seq(write("Makefile", "check:\n\tsh tools/run.sh\n"),
                    write(".github/workflows/w.yml", "on:\n  push:\n    paths: [\"tests/**\", \"tests/test_core.py\"]\njobs:\n  a:\n    steps:\n      - run: echo hi\n"))}, 7),
    ("C-11 runner manifest lists one method: listed tests and their class connect, the unlisted module-level test does not",
     {"mutate": seq(write("Makefile", "check:\n\tsh tools/run.sh\n"),
                    write("kit/QUALIFIED_TESTS.json", '{"tests": ["test_core.CoreTests.test_add_method"]}'))}, 7),
    ("C-12 discovering runner pointed at the test directory connects its tests",
     {"mutate": seq(write("Makefile", "check:\n\tsh tools/run.sh\n"),
                    write(".github/workflows/w.yml", "jobs:\n  a:\n    steps:\n      - run: |\n          python3 -m pytest tests\n"))}, None),
    # ---- Seat B rev-3 executed attacks
    ("B-R3-01 caller replaced by an unrelated module of the same name and a local variable",
     {"mutate": seq(edit("main.py", SCALE_CALL, "import unrelated.core\nscale = 0\nfrom pkg.core import add, Meter\nprint(add(1, 2), Meter().read(1))"))}, 7),
    ("B-R3-01b unrelated module attribute of the same name",
     {"mutate": seq(edit("main.py", SCALE_CALL, "import unrelated.core\nprint(unrelated.core.scale)\nfrom pkg.core import add, Meter\nprint(add(1, 2), Meter().read(1))"))}, 7),
    ("B-R3-02 module disabled by a module-level raise, function bytes unchanged",
     {"mutate": edit("pkg/core.py", OLD_SCALE, 'raise RuntimeError("disabled")\n' + OLD_SCALE)}, 3),
    ("B-R3-02b module-level rebinding of a required name", {"mutate": edit("pkg/core.py", "if True:", "scale = None\nif True:")}, 3),
    ("B-R3-03 descriptive string naming the test file does not run it",
     {"mutate": seq(write("Makefile", "check:\n\tsh tools/run.sh\n"),
                    write("notes.py", 'DOC = "see tests/test_core.py for the checks"\nPATH = "tests/test_core.py"\n'))}, 7),
    ("B-R3-03b exact path in a file that runs processes is a command reference",
     {"mutate": seq(write("Makefile", "check:\n\tsh tools/run.sh\n"),
                    write("runner.py", 'import subprocess\nsubprocess.run(["python3", "-m", "pytest", "tests/test_core.py"])\n'))}, None),
    ("B-R3-04 function that only references itself",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE),
                    edit("pkg/core.py", "    return x * k\n", "    return scale(x, k - 1) if k else 0\n")),
      "req_edit": lambda req: [r.update(body_sha256=G.sha(b"def scale(x, k):\n    return scale(x, k - 1) if k else 0\n"))
                               for r in req if r["qualname"] == "scale"]}, 7),
    # ---- Seat B rev-4 findings
    ("B-R4-01 executable bit removed from a required script", {"mutate": lambda root: os.chmod(os.path.join(root, "tools/run.sh"), 0o644)}, 3),
    ("B-R4-01b evidence does not depend on umask (0644 vs 0664 give identical evidence)",
     {"mutate": lambda root: os.chmod(os.path.join(root, "tools/run.sh"), 0o664)}, 3),
    ("B-R4-02 imported name rebound before use",
     {"mutate": edit("main.py", SCALE_CALL, "from pkg.core import add, scale, Meter\nscale = lambda *a: None\nprint(add(1, 2), scale(2, 3), Meter().read(1))")}, 7),
    ("B-R4-03 relative import resolves inside its own package",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE), write("pkg/user.py", "from .core import scale\nscale(1, 2)\n"))}, None),
    ("B-R4-03b relative import beyond the top stays unresolved",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE), write("pkg/user.py", "from ...core import scale\nscale(1, 2)\n"))}, 7),
    ("B-R4-04 loader given another file; target name only in an unrelated string",
     {"mutate": edit("main.py", SCALE_CALL, NO_SCALE + "\nimport importlib.util\n_s = importlib.util.spec_from_file_location('x', 'other.py')\n"
                                                      "_m = importlib.util.module_from_spec(_s)\nunused = 'pkg/core.py'\nprint(_m.scale)")}, 7),
    ("B-R4-04b loader path through a variable binds",
     {"mutate": edit("main.py", SCALE_CALL, NO_SCALE + "\nimport importlib.util\nPATH = 'pkg/core.py'\n_s = importlib.util.spec_from_file_location('x', PATH)\n"
                                                      "_m = importlib.util.module_from_spec(_s)\nprint(_m.scale(2, 3))")}, None),
    ("B-R4-05 process call with another command; script named only in an unrelated string",
     {"mutate": seq(write("Makefile", "check:\n\tpython3 -m pytest tests/test_core.py\n"),
                    write("runner.py", 'import subprocess\nsubprocess.run(["true"])\nunused = "tools/run.sh"\n'))}, 7),
    ("B-R4-05b process argument through a variable binds",
     {"mutate": seq(write("Makefile", "check:\n\tpython3 -m pytest tests/test_core.py\n"),
                    write("runner.py", 'import subprocess\nSCRIPT = "tools/run.sh"\nsubprocess.run(["sh", SCRIPT])\n'))}, None),
    ("B-R4-06 unrelated obj.f in its own module does not connect module-level f",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE), edit("pkg/core.py", "class Meter:", "def probe(obj):\n    return obj.scale\n\n\nclass Meter:")),
      "req_edit": lambda req: [r.update(body_sha256=G.enumerate_defs(CORE.replace("class Meter:", "def probe(obj):\n    return obj.scale\n\n\nclass Meter:"))["<module>"][0])
                               for r in req if r["qualname"] == "<module>" and r["path"] == "pkg/core.py"]}, 7),
    ("B-R4-07 definition moved past module-level code changes the module",
     {"mutate": seq(edit("pkg/core.py", OLD_SCALE + "\n\n", ""), edit("pkg/core.py", "if True:", OLD_SCALE + "\n\nif True:"))}, 3),
    ("C-14 method used through a local built from its class in its own module",
     {"mutate": seq(edit("main.py", SCALE_CALL, "from pkg.core import add, scale\nprint(add(1, 2), scale(2, 3))"),
                    edit("pkg/core.py", "def deco(f):", "def use_meter():\n    m = Meter()\n    return m.read(1)\n\n\ndef deco(f):")),
      "req_edit": lambda req: [r.update(body_sha256=G.enumerate_defs(CORE.replace("def deco(f):", "def use_meter():\n    m = Meter()\n    return m.read(1)\n\n\ndef deco(f):"))["<module>"][0])
                               for r in req if r["qualname"] == "<module>" and r["path"] == "pkg/core.py"]}, None),
    # ---- Seat B rev-5 findings
    ("B-R5-01 required script replaced by a symlink to an outside file with identical bytes",
     {"mutate": lambda root: (lambda p, ext: (shutil.copy2(p, ext), os.remove(p), os.symlink(ext, p)))(
         os.path.join(root, "tools/run.sh"), tempfile.mktemp())}, 3),
    ("B-R5-01b required module replaced by an in-tree symlink", {"mutate": lambda root: (
        shutil.move(os.path.join(root, "pkg/core.py"), os.path.join(root, "pkg/core_real.py")),
        os.symlink("core_real.py", os.path.join(root, "pkg/core.py")))}, 3),
    ("B-R5-02 imported name deleted before use",
     {"mutate": edit("main.py", SCALE_CALL, "from pkg.core import add, scale, Meter\ndel scale\nprint(add(1, 2), Meter().read(1))")}, 7),
    ("B-R5-03 imported name rebound by a match capture",
     {"mutate": edit("main.py", SCALE_CALL, "from pkg.core import add, scale, Meter\nmatch 1:\n    case scale:\n        pass\nprint(add(1, 2), scale, Meter().read(1))")}, 7),
    ("B-R5-04 script named only as cwd= of a process call",
     {"mutate": seq(write("Makefile", "check:\n\tpython3 -m pytest tests/test_core.py\n"),
                    write("runner.py", 'import subprocess\nsubprocess.run(["true"], cwd="tools/run.sh")\n'))}, 7),
    ("B-R5-05 module object from one spec, path given to an unrelated spec",
     {"mutate": edit("main.py", SCALE_CALL, NO_SCALE + "\nimport importlib.util\na = importlib.util.module_from_spec(spec)\nprint(a.scale)\n"
                                                      "importlib.util.spec_from_file_location('x', 'pkg/core.py')")}, 7),
    ("B-R5-05b loader path naming another directory's core.py does not connect pkg/core.py",
     {"mutate": edit("main.py", SCALE_CALL, NO_SCALE + "\nimport importlib.util\n_s = importlib.util.spec_from_file_location('x', 'other/core.py')\n"
                                                      "_m = importlib.util.module_from_spec(_s)\nprint(_m.scale(2, 3))")}, 7),
    ("B-R5-06 relative import in a file with no package",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE), write("caller.py", "from .core import scale\nscale(1, 2)\n"))}, 7),
    ("C-13 module loaded by file path and attribute read",
     {"mutate": edit("main.py", SCALE_CALL, NO_SCALE + "\nimport importlib.util\n_s = importlib.util.spec_from_file_location('m', 'pkg/core.py')\n"
                                                      "_m = importlib.util.module_from_spec(_s)\nprint(_m.scale(2, 3))")}, None),
    ("C-07 gate's own files do not count as references",
     {"mutate": seq(edit("main.py", SCALE_CALL, NO_SCALE),
                    write("kit/migration/x.py", "from pkg.core import scale\nscale(1, 2)\n"))}, 7),
]

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}{': ' + detail if detail else ''}")


# ---------------------------------------------------------------- gate cases
for name, kw, cls in cases:
    rep = run(**kw)
    got = {k: v for k, v in rep["by_class"].items() if v}
    want = "PASS" if cls is None else "FAIL"
    want_set = set() if cls is None else {G.CLASSES[c - 1] for c in (cls if isinstance(cls, tuple) else (cls,))}
    hit = set(got) == want_set
    check(name, rep["result"] == want and hit, f"gate={rep['result']} classes={got}")

_e = [run(mutate=lambda root, m=m: os.chmod(os.path.join(root, "tools/run.sh"), m))["failures"][0]["evidence"] for m in (0o644, 0o664)]
check("exec-bit evidence identical under 0644 and 0664", _e[0] == _e[1], str(_e[0])[:80])

# ---------------------------------------------------------------- enumeration, schema, CLI
_r = tempfile.mkdtemp(); build(_r, FILES)
_ids = {r["qualname"] for r in required(_r)}
check("enumeration covers nested, conditional, duplicate, decorated definitions and methods",
      all(w in _ids for w in ("outer", "outer.inner", "cond_f", "cond_f#2", "decorated", "Meter.read")))
for label, bad in (("empty set", []), ("owner empty", [dict(required(_r)[0], owner="")]),
                   ("duplicate identity", required(_r)[:1] * 2), ("missing key", [{"identity": "x"}])):
    try:
        G.gate(bad, [], {}, _r); check(f"schema refuses {label}", False)
    except ValueError:
        check(f"schema refuses {label}", True)
_reqf = os.path.join(_r, "req.json"); json.dump({"required": required(_r)}, open(_reqf, "w"))
cli = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "migration_gate.py"), "--required", _reqf, "--zero", _r],
                     capture_output=True, text=True)
check("B-R2-06 CLI accepts the register object and reports", cli.returncode == 0 and '"result": "PASS"' in cli.stdout,
      f"exit {cli.returncode}")
json.dump({"required": []}, open(_reqf, "w"))
cli = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "migration_gate.py"), "--required", _reqf, "--zero", _r],
                     capture_output=True, text=True)
check("CLI exits 2 on an empty required set", cli.returncode == 2, f"exit {cli.returncode}")
shutil.rmtree(_r)

# ---------------------------------------------------------------- ratchet comparison (B-R2-15)
st = lambda c, e=(): {"class": c, "evidence": list(e)}
base = {"total": 3, "sha256": {R.INPUTS[0]: "a" * 64},
        "failing": {"m::f": st("F2"), "m::g": st("F7", ["p=1"]), "m::h": st("F3", ["p=2"])}}
rp = lambda failing: {"failures": [{"identity": i, "class": s["class"] + " x", "evidence": s["evidence"]} for i, s in failing.items()],
                      "by_class": {"x": len(failing)}}
ratchet_cases = [
    ("R1 unchanged", rp(base["failing"]), "a" * 64, False),
    ("R2 required set hash differs", rp(base["failing"]), "b" * 64, True),
    ("R3 satisfied requirement regresses while total falls", rp({"m::z": st("F3")}), "a" * 64, True),
    ("R4 total rises", {**rp(base["failing"]), "by_class": {"x": 4}}, "a" * 64, True),
    ("R5 forward tier move F2→F7", rp({**base["failing"], "m::f": st("F7", ["p=9"])}), "a" * 64, False),
    ("R6 backward tier move F7→F2", rp({**base["failing"], "m::g": st("F2")}), "a" * 64, True),
    ("R7 same class, evidence changed (deterioration inside F3)", rp({**base["failing"], "m::h": st("F3", ["p=3"])}), "a" * 64, True),
    ("R8 same tier, class changed F3→F11", rp({**base["failing"], "m::h": st("F11", ["p=2"])}), "a" * 64, True),
    ("R10 module placed without the unit F2→F1 is forward", rp({**base["failing"], "m::f": st("F1", ["p=ABSENT"])}), "a" * 64, False),
    ("R11 F1→F2 (placed module removed) is backward",
     rp({**base["failing"], "m::h": st("F2")}), "a" * 64, True),
    ("R9 requirement resolved", rp({k: v for k, v in base["failing"].items() if k != "m::f"}), "a" * 64, False),
]
for name, rep_, h, want in ratchet_cases:
    reg, notes = R.compare(base, rep_, h)
    check(name, bool(reg) == want, f"regressions={len(reg)} notes={len(notes)}")

# ---------------------------------------------------------------- ratchet object identity (B-R5-01)
_d = tempfile.mkdtemp(); build(_d, {"a.sh": "x\n"}); _ext = tempfile.mktemp(); shutil.copy2(os.path.join(_d, "a.sh"), _ext)
_before = R.ident(os.path.join(_d, "a.sh")); os.remove(os.path.join(_d, "a.sh")); os.symlink(_ext, os.path.join(_d, "a.sh"))
check("B-R5-01 ratchet sees a file replaced by a symlink to identical bytes as changed", R.ident(os.path.join(_d, "a.sh")) != _before)
shutil.rmtree(_d); os.remove(_ext)

# ---------------------------------------------------------------- ratchet modes (B-R2-04/07/08, B-R3-05)
_t, _c = tempfile.mkdtemp(), tempfile.mkdtemp()
for d in (_t, _c):
    build(d, {"kit/migration/RULINGS.json": "{}\n", "kit/migration/EXCLUSIONS.json": "[]\n", "layer1/x.py": "x = 1\n"})
_saved = R.TRUSTED_ROOT; R.TRUSTED_ROOT = _t
try:
    check("mode SELF on the trusted tree", R.mode_of(_t)[0] == "SELF")
    check("mode NORMAL: identical governing files", R.mode_of(_c)[0] == "NORMAL")
    build(_c, {"layer1/x.py": "x = 2\n"})
    check("mode NORMAL: code-only change", R.mode_of(_c)[0] == "NORMAL")
    build(_c, {"kit/migration/RULINGS.json": '{"HG-FAKE": {"covers": ["a"]}}\n'})
    check("B-R2-04 fabricated ruling + code in one PR is MIXED (fail)", R.mode_of(_c)[0] == "MIXED")
    check("B-R3-05 changed list naming only the ruling cannot turn code+ruling into RULING",
          R.mode_of(_c, ["kit/migration/RULINGS.json"])[0] == "MIXED")
    build(_c, {"layer1/x.py": "x = 1\n"})
    check("ruling-only PR is RULING (listed, not evaluated)", R.mode_of(_c)[0] == "RULING")
    build(_c, {"kit/migration/RULINGS.json": "{}\n", ".github/workflows/migration-gate-trusted.yml": "x\n", "layer1/y.py": "y\n"})
    check("B-R2-08 workflow edit + code is MIXED", R.mode_of(_c)[0] == "MIXED")
    os.remove(os.path.join(_c, "layer1/y.py"))
    with contextlib.redirect_stdout(io.StringIO()):
        rc = R.main(["--repo", _c])
    check("workflow-only change is a RULING PR (exit 0, nothing evaluated)", rc == 0)
finally:
    R.TRUSTED_ROOT = _saved
    shutil.rmtree(_t); shutil.rmtree(_c)

# ---------------------------------------------------------------- register (B-R2-09/11/12/14)
def gitrun(repo, *a, date=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True, env=env).stdout


def nested_zip(depth, name, data):
    for i in range(depth):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr(name, data)
        data, name = b.getvalue(), f"level{i}.zip"
    return data


_g = tempfile.mkdtemp(); _out = tempfile.mkdtemp()
try:
    gitrun(_g, "init", "-q", "-b", "main")
    build(_g, {"m.py": "def f():\n    return 1\n", "doc.md": "v1\n", "c.cpython-312.pyc": b"\x00",
               "deep.zip": nested_zip(10, "deepmod.py", "def deep():\n    return 10\n")})
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c1", date="2026-01-02T00:00:00")
    build(_g, {"m.py": "def f():\n    return 2\n", "crlf.py": b"def g():\r\n    return 3\r\n"})
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c2 newer by ancestry, OLDER timestamp", date="2026-01-01T00:00:00")
    gitrun(_g, "checkout", "-qb", "side", "HEAD~1")
    build(_g, {"doc.md": "side\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "side", date="2026-01-03T00:00:00")
    gitrun(_g, "checkout", "-q", "main")
    build(_g, {"doc.md": "main\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c3", date="2026-01-04T00:00:00")
    csvp = os.path.join(_out, "files.csv"); open(csvp, "w").write("path,stage\nm.py,03 Test stage\n")
    with contextlib.redirect_stdout(io.StringIO()):
        REG.main(_g, csvp, _out)
    reg = {r["identity"]: r for r in json.load(open(os.path.join(_out, "REQUIRED_CENTRAL_488bbf9.json")))["required"]}
    f = reg.get("m.py::f", {})
    check("B-R2-09 version chosen by ancestry, not timestamp", f.get("body_sha256") == G.sha(b"def f():\n    return 2\n"))
    check("B-R2-09 diverged branches with different versions are AMBIGUOUS (fail-closed)",
          reg.get("doc.md::<artifact>", {}).get("body_sha256") == "" and len(reg["doc.md::<artifact>"]["ambiguous_candidates"]) == 2)
    check("B-R2-11 ZIP nested 10 deep is opened", "deepmod.py::deep" in reg)
    check("B-R2-12 artifacts are required units", reg.get("doc.md::<artifact>", {}).get("artifact") is True)
    check("compiled bytecode excluded by rule", not any(k.startswith("c.cpython") for k in reg))
    check("B-R2-14 exact bytes (CRLF kept)", reg.get("crlf.py::g", {}).get("body_sha256") == G.sha(b"def g():\r\n    return 3\r\n"))
    check("B-R2-13 owner bound from the stage map", f.get("owner") == "03 Test stage")
    outs = []
    for seed in ("1", "2"):
        o = tempfile.mkdtemp()
        subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "register.py"), _g, csvp, o], check=True,
                       capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed})
        outs.append(tuple(open(os.path.join(o, n), "rb").read() for n in ("REQUIRED_CENTRAL_488bbf9.json", "REGISTER_REPORT.json")))
        shutil.rmtree(o)
    check("register output is byte-identical across hash seeds", outs[0] == outs[1])
finally:
    shutil.rmtree(_g); shutil.rmtree(_out)

n, bad = len(results), results.count(False)
print(f"{n - bad}/{n} self-tests passed")
sys.exit(1 if bad else 0)
