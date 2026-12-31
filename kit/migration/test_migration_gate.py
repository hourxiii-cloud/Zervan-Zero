"""Self-test for the migration gate, ratchet and register (PR-01 rev 3).
Every Seat B mutation (M1-M12), every Seat B rev-2 executed attack (B-R2-01..06) and Seat C's own attacks are cases.
Run: python3 -I -B kit/migration/test_migration_gate.py   (needs git for the register cases)"""
import ast, contextlib, hashlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))


def load(name, file):
    spec = importlib.util.spec_from_file_location(name, file if os.path.isabs(file) else os.path.join(HERE, file))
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
    ("B-R2-01c trailing shell comment naming the script",
     {"mutate": seq(write("Makefile", "check:\n\techo ok  # sh tools/run.sh\n\tpython3 -m pytest tests/test_core.py\n"))}, 7),
    ("B-R2-01d indented comment without a space after #",
     {"mutate": seq(write("Makefile", "check:\n\t   #sh tools/run.sh\n\tpython3 -m pytest tests/test_core.py\n"))}, 7),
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
    check("a workflow-only change is RULING mode (its effect is judged on a whole tree in G1 and RJ)", R.mode_of(_c)[0] == "RULING")
finally:
    R.TRUSTED_ROOT = _saved
    shutil.rmtree(_t); shutil.rmtree(_c)

# ---------------------------------------------------------------- mutation-testing gaps (Seat C, rev 7)
# exact tier order (pinned literally, so a changed tier value is caught)
_order = [{"F2", "F4", "F5", "F8", "F9", "F12"}, {"F1"}, {"F6"}, {"F3", "F10", "F11"}, {"F7"}]
check("tier table is exactly absent < placed-without-unit < elsewhere < wrong-version < unreferenced",
      all(R.TIER[c] == i for i, grp in enumerate(_order) for c in grp) and len(R.TIER) == 12)
_codes = [c for grp in _order for c in grp]
_bad = []
for a_ in _codes:
    for b_ in _codes:
        if a_ == b_:
            continue
        ta = next(i for i, g in enumerate(_order) if a_ in g); tb = next(i for i, g in enumerate(_order) if b_ in g)
        reg_, _ = R.compare({"total": 1, "sha256": {R.INPUTS[0]: "h"}, "failing": {"u": {"class": a_, "evidence": []}}},
                            {"failures": [{"identity": "u", "class": b_ + " x", "evidence": []}], "by_class": {"x": 1}}, "h")
        if bool(reg_) != (tb <= ta):
            _bad.append(f"{a_}->{b_}")
check("every class transition: backward or same-tier = regression, forward = allowed (132 pairs)", not _bad, ",".join(_bad[:5]))

# trivial-test classification (F10) at unit level
def _fn(src):
    return ast.parse(src).body[0]
for src_, want in (("def test_a(self):\n    self.assertTrue(True)\n", True), ("def test_a(self):\n    self.assertEqual(1, 1)\n", True),
                   ("def test_a(self):\n    self.assertIs(None, None)\n", True), ("def test_a():\n    pass\n", True),
                   ("def test_a():\n    'doc only'\n", True), ("def test_a():\n    assert 1\n", True),
                   ("def test_a():\n    if True:\n        return\n    assert f()\n", True),
                   ("def test_a(self):\n    self.assertEqual(f(1), 2)\n", False), ("def test_a(self):\n    self.assertTrue(f())\n", False),
                   ("def test_a(self):\n    self.assertEqual(1, 2)\n", False), ("def test_a():\n    assert 0\n", False),
                   ("def test_a():\n    if x:\n        return\n    assert f()\n", False), ("def helper():\n    pass\n", False),
                   ("def test_a(self):\n    self.assertFalse(True)\n", False), ("def test_a(self):\n    self.assertTrue(0)\n", False)):
    check(f"trivial_test {'True ' if want else 'False'} for {src_.splitlines()[1].strip()[:40]!r}", G.trivial_test(_fn(src_)) == want)

# binding invalidation and loader / command / discover forms (_py_refs unit level)
RF = lambda src, rel="x.py": G._py_refs(src.encode(), rel)
for label, src_ in (("with-as", "from m import f\nwith open('x') as f:\n    pass\nf()\n"),
                    ("for target", "from m import f\nfor f in []:\n    pass\nf()\n"),
                    ("walrus", "from m import f\nif (f := 1):\n    pass\nf()\n"),
                    ("except-as", "from m import f\ntry:\n    pass\nexcept E as f:\n    pass\nf()\n"),
                    ("parameter", "from m import f\ndef g(f):\n    return f\nf()\n"),
                    ("second import", "from m import f\nfrom n import f\nf()\n"),
                    ("comprehension target", "from m import f\n[f for f in []]\nf()\n"),
                    ("def of same name", "from m import f\ndef f():\n    pass\nf()\n"),
                    ("augmented assignment", "from m import f\nf += 1\nf()\n")):
    check(f"binding invalidated by {label}", RF(src_)[0] == set(), str(RF(src_)[0]))
check("plain from-import use is a reference", RF("from m import f\nf()\n")[0] == {("m", "f")})
check("import M as A; A.f is (M, f)", RF("import pkg.core as A\nA.f()\n")[0] == {("pkg.core", "f")})
check("from P import m; m.f is (P.m, f)", ("pkg.core", "f") in RF("from pkg import core\ncore.f()\n")[0])
check("import_module result attribute is (name, attr)",
      ("pkg.core", "f") in RF("import importlib\nm = importlib.import_module('pkg.core')\nm.f()\n")[0])
check("SourceFileLoader(...).load_module() attribute binds the path",
      RF("from importlib.machinery import SourceFileLoader\nm = SourceFileLoader('x', 'tools/a.py').load_module()\nm.g()\n")[2] == {("tools/a.py", "g")})
check("spec_from_file_location(location=...) keyword binds",
      RF("import importlib.util as u\ns = u.spec_from_file_location('x', location='a.py')\nm = u.module_from_spec(s)\nm.g\n")[2] == {("a.py", "g")})
check("discover start_dir= keyword", "tests" in RF("import unittest\nunittest.TestLoader().discover(start_dir='tests')\n")[4])
check("discover positional", "tests" in RF("import unittest\nunittest.TestLoader().discover('tests')\n")[4])
check("pytest command in a process call points discovery", "tests" in RF("import subprocess\nsubprocess.run(['python3', '-m', 'pytest', 'tests'])\n")[4])
check("discover with unrelated keyword does not point discovery", RF("import unittest\nunittest.TestLoader().discover(pattern='tests')\n")[4] == set())
check("execv: path and argv both count", {"a.sh", "b.sh"} <= RF("import os\nos.execv('a.sh', ['b.sh'])\n")[3])
check("executable= keyword counts", "c.sh" in RF("import subprocess\nsubprocess.run(['x'], executable='c.sh')\n")[3])
check("env= keyword does not count", "d.sh" not in RF("import subprocess\nsubprocess.run(['x'], env={'A': 'd.sh'})\n")[3])
check("__init__ relative re-export resolves in its package",
      ("pkg.core", "f") in RF("from .core import f\n", "layer1/pkg/__init__.py")[0])
check("__init__ relative beyond the top is dropped", RF("from ...core import f\n", "layer1/pkg/__init__.py")[0] == set())
check("module_names of a package __init__ (root is a placement root too)",
      G.module_names("layer1/pkg/sub/__init__.py") == {"pkg.sub", "sub", "layer1.pkg.sub"})
check("module_names of a root module", G.module_names("core.py") == {"core"})
check("shell 'python3 -c' dotted token is a reference",
      ("pkg.core", "f") in {k for k in G.scan_zero(
          (lambda d: (build(d, {"run.sh": "python3 -c 'import pkg; pkg.core.f()'\n", "pkg/core.py": "def f():\n    pass\n"}), d)[1])(tempfile.mkdtemp()))["sym"]})

# Seat B rev-6 findings and provenance positives
check("B-R6-01 loader module object reassigned before the attribute read gives no evidence",
      RF("from importlib.util import spec_from_file_location, module_from_spec\ns = spec_from_file_location('x', 'pkg/core.py')\n"
         "m = module_from_spec(s)\nm = object()\nm.f\n")[2] == set())
check("B-R6-02 local functions named like importlib loaders give no evidence",
      RF("def spec_from_file_location(a, b):\n    return None\ndef module_from_spec(s):\n    return object()\n"
         "s = spec_from_file_location('x', 'pkg/core.py')\nm = module_from_spec(s)\nm.f\n")[2] == set())
check("B-R6-03 local function named run is not a process call",
      RF("def run(x):\n    pass\nrun('target.sh')\n")[3] == set())
check("B-R6-03b object with a run method is not a process call",
      RF("class P:\n    def run(self, x):\n        pass\nP().run('target.sh')\n")[3] == set())
check("B-R6-04 overwritten command value gives no evidence",
      RF("import subprocess\np = 'target.sh'\np = 'true'\nsubprocess.run(p)\n")[3] == set())
check("provenance: from importlib.util import ... binds",
      RF("from importlib.util import spec_from_file_location, module_from_spec\ns = spec_from_file_location('x', 'pkg/core.py')\n"
         "m = module_from_spec(s)\nm.f\n")[2] == {("pkg/core.py", "f")})
check("provenance: from importlib import util binds",
      RF("from importlib import util\ns = util.spec_from_file_location('x', 'a.py')\nm = util.module_from_spec(s)\nm.g\n")[2] == {("a.py", "g")})
check("provenance: from subprocess import run is a process call", "t.sh" in RF("from subprocess import run\nrun(['sh', 't.sh'])\n")[3])
check("provenance: os.system is a process call", "t.sh" in RF("import os\nos.system('sh t.sh')\n")[3])
check("provenance: runpy.run_path is a process call", "t.py" in RF("import runpy\nrunpy.run_path('t.py')\n")[3])
check("provenance: loader = unittest.TestLoader(); loader.discover(...)",
      "tests" in RF("import unittest\nloader = unittest.TestLoader()\nloader.discover('tests')\n")[4])
check("provenance: unittest.defaultTestLoader.discover", "tests" in RF("import unittest\nunittest.defaultTestLoader.discover('tests')\n")[4])
check("provenance: a local discover() is not discovery", RF("def discover(x):\n    pass\ndiscover('tests')\n")[4] == set())
check("single assignment through a variable still binds", "t.sh" in RF("import subprocess\nC = 't.sh'\nsubprocess.run(['sh', C])\n")[3])
check("variable deleted before the call gives no evidence", RF("import subprocess\nC = 't.sh'\ndel C\nsubprocess.run(['sh', C])\n")[3] == {"sh"})

check("subscripted receivers (items[0].run(...)) are not process calls and do not crash",
      RF("import subprocess\nitems = [subprocess]\nitems[0].run('t.sh')\nobjs()[1].attr.discover('x')\n")[3:] == (set(), set()))

# runner manifest forms
def _manifest_case(listed, qual, path="tests/test_m.py", key="tests"):
    d = tempfile.mkdtemp()
    build(d, {path: "import unittest\n\n\ndef test_fn():\n    pass\n\n\nclass Base(unittest.TestCase):\n    def helper(self):\n        pass\n\n"
                    "    def spare(self):\n        pass\n\n\n"
                    "class CaseT(Base):\n    def setUp(self):\n        pass\n\n    def test_x(self):\n        self.helper()\n\n"
                    "    def test_y(self):\n        pass\n",
              "kit/QUALIFIED_TESTS.json": json.dumps({key: listed})})
    ix = G.scan_zero(d)
    try:
        return G.connected(path, qual, None, ix, ix["files"])
    finally:
        shutil.rmtree(d)
check("manifest: listed module-level test function", _manifest_case(["test_m.test_fn"], "test_fn"))
check("manifest: unlisted module-level test function", not _manifest_case(["test_m.CaseT.test_x"], "test_fn"))
check("manifest: listed method", _manifest_case(["test_m.CaseT.test_x"], "CaseT.test_x"))
check("manifest: hook of a class with a listed test", _manifest_case(["test_m.CaseT.test_x"], "CaseT.setUp"))
check("manifest: class with a listed test", _manifest_case(["test_m.CaseT.test_x"], "CaseT"))
check("manifest: method of another class not connected", not _manifest_case(["test_m.Other.test_x"], "CaseT.test_x"))
check("manifest: base TestCase used as base of a listed class", _manifest_case(["test_m.CaseT.test_x"], "Base"))
check("manifest: nothing listed, nothing runs", not _manifest_case([], "CaseT.test_x"))
check("manifest: hook of a class whose tests are not listed is not connected", not _manifest_case(["test_m.Other.test_x"], "CaseT.setUp"))

check("manifest: only the listed method of a class runs (test_y unlisted)", not _manifest_case(["test_m.CaseT.test_x"], "CaseT.test_y"))
check("manifest: base TestCase helper used by a listed subclass test", _manifest_case(["test_m.CaseT.test_x"], "Base.helper"))
check("manifest: base TestCase helper nobody calls", not _manifest_case(["test_m.CaseT.test_x"], "Base.spare"))
check("manifest: file under kit/layer1/ maps to its assembled start directory",
      _manifest_case(["test_m.CaseT.test_x"], "CaseT.test_x", path="kit/layer1/tests/test_m.py"))
check("manifest: nested start directory (candidate/v42/tests)",
      _manifest_case(["test_m.CaseT.test_x"], "CaseT.test_x", path="layer1/candidate/v42/tests/test_m.py", key="candidate/v42/tests"))
check("manifest: a different start directory does not match",
      not _manifest_case(["test_m.CaseT.test_x"], "CaseT.test_x", path="layer1/candidate/v42/tests/test_m.py", key="tests"))

# module unit walk (first line, line right after a definition)
_mu = lambda src_: G.enumerate_defs(src_.encode())["<module>"][0]
check("module unit: first line of the module is covered", _mu("import os\ndef g():\n    return 1\n") != _mu("import sys\ndef g():\n    return 1\n"))
check("module unit: line right after a definition is covered", _mu("def g():\n    return 1\nX = 2\n") != _mu("def g():\n    return 1\nX = 3\n"))
check("module unit: a definition's own body is not part of it", _mu("def g():\n    return 1\nX = 2\n") == _mu("def g():\n    return 5\nX = 2\n"))

# golden values computed by hand, not by the code under test
_src = b"import os\n\n@deco\ndef f():\n    return 1\nX = 2\nif True:\n    def g():\n        pass\nclass C:\n    def m(self):\n        pass\n"
_skel = b"import os\n\n\x00DEF f\nX = 2\nif True:\n\x00DEF g\n\x00DEF C\n"
_d = G.enumerate_defs(_src)
check("golden: module unit = exact bytes outside outermost definitions, with ordered markers",
      _d["<module>"][0] == hashlib.sha256(_skel).hexdigest())
check("golden: definition body = exact bytes from the decorator line to the last line",
      _d["f"][0] == hashlib.sha256(b"@deco\ndef f():\n    return 1\n").hexdigest()
      and _d["C.m"][0] == hashlib.sha256(b"    def m(self):\n        pass\n").hexdigest()
      and _d["g"][0] == hashlib.sha256(b"    def g():\n        pass\n").hexdigest())
check("golden: exactly these units", sorted(_d) == ["<module>", "C", "C.m", "f", "g"])
check("deleting a subscript or attribute does not crash reference analysis",
      G._py_refs(b"d = {}\ndel d['k']\nclass A:\n    pass\na = A()\ndel a.x\n", "x.py")[0] == set())

# connectivity edges seen on the real tree
def _conn(files_, rel_, qual_):
    d = tempfile.mkdtemp(); build(d, files_); ix = G.scan_zero(d)
    try:
        return G.connected(rel_, qual_, None, ix, ix["files"])
    finally:
        shutil.rmtree(d)
_mk = {"Makefile": "check:\n\techo ok\n"}
check("Makefile connected when a workflow runs make", _conn({**_mk, ".github/workflows/w.yml": "jobs:\n  a:\n    steps:\n      - run: make check\n"}, "Makefile", "<script>"))
check("Makefile alone is not connected", not _conn(_mk, "Makefile", "<script>"))
check("Makefile naming make itself does not connect it", not _conn({"Makefile": "check:\n\tmake other\n"}, "Makefile", "<script>"))
_cls = {"pkg/k.py": "class K:\n    def __init__(self):\n        pass\n\n    def used(self):\n        return 1\n\n    def spare(self):\n        return 2\n\n"
                    "    def __hidden(self):\n        return 3\n\n\nclass Orphan:\n    def a(self):\n        return self.b()\n\n    def b(self):\n        return 1\n",
        "main.py": "from pkg.k import K\nprint(K().used())\n"}
check("constructor of a used class is connected", _conn(_cls, "pkg/k.py", "K.__init__"))
check("used method of a used class is connected", _conn(_cls, "pkg/k.py", "K.used"))
check("method nobody calls in a used class is NOT connected", not _conn(_cls, "pkg/k.py", "K.spare"))
check("private __name method (not a dunder) nobody calls is NOT connected", not _conn(_cls, "pkg/k.py", "K.__hidden"))
check("method of a class nobody uses is NOT connected, even if its sibling calls it", not _conn(_cls, "pkg/k.py", "Orphan.b"))

# gate classification edges
rep_ = run(excl=[{"identity": "pkg/core.py::scale", "ruling_id": "HG-3", "ruling_sha256": "a" * 64, "change_sha256": "b" * 64}],
           rulings={"HG-3": {"sha256": "a" * 64, "covers": ["pkg/core.py::scale"], "change_sha256": "c" * 64}})
check("M12b ruling covers the identity but not the change -> F12",
      {f["class"][:3].strip() for f in rep_["failures"]} == {"F12"})
# R9-02 (found by the PR-02 break box: the exclusion's ruling hash was untested; D3 now relies on exclusions)
_X = "data/table.bin::<artifact>"
_good_r = {"HG-X": {"sha256": "a" * 64, "covers": [_X], "change_sha256": "c" * 64}}
_good_e = {"identity": _X, "ruling_id": "HG-X", "ruling_sha256": "a" * 64, "change_sha256": "c" * 64}
rep_ = run(mutate=rm("data/table.bin"), excl=[_good_e], rulings=_good_r)
check("R9-02 a valid exclusion takes a failing identity out of the result", rep_["failures"] == [] and rep_["result"] == "PASS",
      str([(f["identity"], f["class"][:3]) for f in rep_["failures"]]))
for label, e_, r_, want in (
        ("ruling hash differs", {**_good_e, "ruling_sha256": "b" * 64}, _good_r, "F5"),
        ("ruling id unknown", {**_good_e, "ruling_id": "HG-NONE"}, _good_r, "F5"),
        ("identity not in covers", _good_e, {"HG-X": {**_good_r["HG-X"], "covers": []}}, "F12"),
        ("change hash differs", {**_good_e, "change_sha256": "d" * 64}, _good_r, "F12")):
    rep_ = run(mutate=rm("data/table.bin"), excl=[e_], rulings=r_)
    check(f"R9-02 exclusion with {label} -> {want} (the identity is not silently dropped)",
          [(f["identity"], f["class"][:3].strip()) for f in rep_["failures"]] == [(_X, want)],
          str([(f["identity"], f["class"][:3]) for f in rep_["failures"]]))
# R9-03 (Sourcery on PR #44, confirmed): a file a D3-style ruling keeps must stand at its path
_kr = {"HG-X": {**_good_r["HG-X"], "keep_paths": {_X: ["data/table.bin"]}}}
rep_ = run(excl=[_good_e], rulings=_kr)
check("R9-03 kept file present -> the excluded identity does not fail", rep_["failures"] == [], str(rep_["failures"])[:200])
rep_ = run(mutate=rm("data/table.bin"), excl=[_good_e], rulings=_kr)
check("R9-03 kept file deleted -> F4 (not silently dropped)",
      [(f["identity"], f["class"][:3].strip()) for f in rep_["failures"]] == [(_X, "F4")], str(rep_["failures"])[:200])
def _link_table(root):
    p_ = os.path.join(root, "data/table.bin"); os.rename(p_, p_ + ".real"); os.symlink(p_ + ".real", p_)
rep_ = run(mutate=_link_table, excl=[_good_e], rulings=_kr)
check("R9-03 kept file replaced by a symlink -> F4 on the ruled identity itself",
      [(f["identity"], f["class"][:3].strip()) for f in rep_["failures"]] == [(_X, "F4")], str(rep_["failures"])[:200])
# PL (HG-2026-12-29-P1, -P2): a ruling corrects WHERE an artifact is judged, never what it must contain, and only to the
# location the register itself records or to the same path in other letter case
_REAL, _CASE = "real/table.bin", "Data/table.bin"
def _pl(path, mutate=None, ident=_X, central=_REAL, excl=None, more=None, also=None):
    rulings = {"HG-P": {"sha256": "a" * 64, "covers": [], "placements": {ident: path, **(also or {})}}, **(more or {})}
    return run(mutate=mutate, excl=excl, rulings=rulings,
               req_edit=lambda req: [r.update(central_location=central) for r in req if r["artifact"]])
def _plf(*a, **k):
    return [(f["identity"], f["class"][:3].strip()) for f in _pl(*a, **k)["failures"]]
def _to(path):
    def f(root):
        os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
        shutil.move(os.path.join(root, "data/table.bin"), os.path.join(root, path))
    return f
def _linked(path):
    return lambda root: (os.rename(os.path.join(root, path), os.path.join(root, path) + ".r"),
                         os.symlink(os.path.join(root, path) + ".r", os.path.join(root, path)))
_none = run(mutate=_to(_REAL))
check("PL01 without the ruling, a file at its real location only -> F6",
      [(f["identity"], f["class"][:3].strip()) for f in _none["failures"]] == [(_X, "F6")])
check("PL01 an empty placements object changes nothing", run(mutate=_to(_REAL), rulings={"HG-P": {"placements": {}}}) == _none)
check("PL02 with it, the recorded Central location passes", _plf(_REAL, _to(_REAL)) == [])
check("PL03 the same path in other letter case passes", _plf(_CASE, _to(_CASE)) == [])
for _p in (_REAL, _CASE):
    check(f"PL04 {_p}: altered content -> F3", _plf(_p, seq(_to(_p), write(_p, "altered\n"))) == [(_X, "F3")])
    check(f"PL05 {_p}: missing -> F4", _plf(_p, rm("data/table.bin")) == [(_X, "F4")])
    check(f"PL06 {_p}: the file only somewhere else -> F6", _plf(_p, _to("other/table.bin")) == [(_X, "F6")])
    check(f"PL07 {_p}: the file only at the registered path -> F6", _plf(_p) == [(_X, "F6")])
    check(f"PL08 {_p}: a link -> F3", _plf(_p, seq(_to(_p), _linked(_p))) == [(_X, "F3")])
    check(f"PL09 {_p}: a second, altered copy under another placement root -> F3",
          _plf(_p, seq(_to(_p), write("layer1/" + _p, "altered\n"))) == [(_X, "F3")])
def _plerr(want, *a, **k):
    try:
        _pl(*a, **k)
    except ValueError as e:
        return want in str(e), str(e)
    except Exception as e:
        return False, repr(e)
    return False, "accepted"
_M = "contracts/meter.schema.json::<artifact>"
for _l, _want, _a, _k in (
        ("a path that is neither", "may only move", ("other/table.bin",), {}),
        ("another folder with the same file name", "may only move", ("data/other/table.bin",), {}),
        ("its own registered path", "may only move", ("data/table.bin",), {}),
        ("a wildcard", "may only move", ("real/*",), {}),
        ("a folder", "may only move", ("real",), {}),
        ("an absolute path", "plain relative path", ("/data/table.bin",), {}),
        ("a path that climbs out", "plain relative path", ("../data/table.bin",), {"central": "../data/table.bin"}),
        ("a path with dots inside", "plain relative path", ("real/../real/table.bin",), {}),
        ("an empty path", "plain relative path", ("",), {}),
        ("a path that is no text", "plain relative path", (3,), {}),
        ("an identity nobody requires", "not a required artifact", (_REAL,), {"ident": "nope::<artifact>"}),
        ("code, which is judged by its units", "not a required artifact", ("Pkg/core.py",), {"ident": "pkg/core.py::scale"}),
        ("a second ruling for the same artifact", "already placed or excluded", (_REAL,), {"more": {"HG-Q": {"sha256": "b" * 64, "placements": {_X: _CASE}}}}),
        ("an artifact that is excluded too", "already placed or excluded", (_REAL,), {"excl": [_good_e], "more": _good_r}),
        ("two artifacts sent to one place", "already belongs to", (_REAL,), {"also": {_M: _REAL}}),
        ("two places that differ only in letter case", "already belongs to", (_REAL,), {"more": {"HG-Q": {"placements": {_M: "Real/table.bin"}}}, "central": None}),
        ("a place another requirement stands at", "already belongs to", ("contracts/meter.schema.json",), {"central": "contracts/meter.schema.json"}),
        ("a place that differs from another requirement's only in letter case", "already belongs to", ("Contracts/meter.schema.json",), {"central": "Contracts/meter.schema.json"})):
    if _l.startswith("two places"):                             # each artifact has its own recorded location here
        try:
            run(req_edit=lambda req: [r.update(central_location=_REAL if r["identity"] == _X else "Real/table.bin") for r in req if r["artifact"]],
                rulings={"HG-P": {"placements": {_X: _REAL}}, **_k["more"]}); _ok, _msg = False, "accepted"
        except ValueError as e:
            _ok, _msg = _want in str(e), str(e)
    else:
        _ok, _msg = _plerr(_want, *_a, **_k)
    check(f"PL10 refused: {_l}", _ok, _msg)
_rd = tempfile.mkdtemp(); build(_rd, FILES); json.dump(required(_rd), open(os.path.join(_rd, "q.json"), "w"))
def _cli(ruling):                                               # the gate as it is really started
    json.dump({"HG-P": ruling}, open(os.path.join(_rd, "r.json"), "w"))
    return subprocess.run([sys.executable, "-B", G.__file__, "--required", os.path.join(_rd, "q.json"), "--rulings",
                           os.path.join(_rd, "r.json"), "--zero", _rd], capture_output=True, text=True)
for _bad in (None, [], [1], "", "x", 0, 3, False, True):        # null: B-PR32-R1-01
    try:
        run(rulings={"HG-P": {"placements": _bad}}); _ok, _msg = False, "accepted"
    except ValueError as e:
        _ok, _msg = "placements must be an object" in str(e), str(e)
    check(f"PL11 malformed placements {json.dumps(_bad)} -> ValueError", _ok, _msg)
    _cp = _cli({"placements": _bad})
    check(f"PL11 ...and the gate itself stops (exit 2) on {json.dumps(_bad)}", _cp.returncode == 2 and "placements must be an object" in _cp.stderr, _cp.stderr[-120:])
for _l, _r in (("no placements field", {}), ("an empty placements object", {"placements": {}})):
    _cp = _cli(_r)
    check(f"PL11 {_l} is accepted by the gate itself", _cp.returncode == 0 and '"result": "PASS"' in _cp.stdout, _cp.stderr[-120:])
_here = os.path.dirname(os.path.abspath(G.__file__))
_rl, _rq = G.strict_json(os.path.join(_here, "RULINGS.json")), G.validate_required(G.strict_json(os.path.join(_here, "REQUIRED_CENTRAL_488bbf9.json")))
_S = "change_requests/v47.8/source/"
check("PL12 the shipped rulings place exactly six artifacts, each at the ruled path", G.placements_of(_rq, _rl) == {
    **{n + "::<artifact>": _S + n for n in ("CANON_PREP_SUMMARY.md", "ONE_PUSH_HANDOFF.md", "pipe-cavern-v47_3.html")},
    **{f"Chunking/FastCDC/1/{n}::<artifact>": f"chunking/fastcdc/1/{n}" for n in ("DETERMINISM.md", "README.md", "profile.json")}})
_dj = os.path.join(tempfile.mkdtemp(), "R.json")
for _l, _t in (("an identity twice in one ruling", '{"HG-P": {"placements": {"a": "b", "a": "c"}}}'), ("a ruling twice", '{"HG-P": {}, "HG-P": {}}'),
               ("the same pair twice", '{"HG-P": {"placements": {"a": "b", "a": "b"}}}')):
    open(_dj, "w").write(_t)
    try:
        G.strict_json(_dj); _ok, _msg = False, "accepted"
    except ValueError as e:
        _ok, _msg = "written twice" in str(e), str(e)
    check(f"PL13 a governing file with {_l} is refused", _ok, _msg)
_cp = subprocess.run([sys.executable, "-B", G.__file__, "--required", os.path.join(_rd, "q.json"), "--rulings", _dj, "--zero", _rd], capture_output=True, text=True)
check("PL14 the gate itself stops (exit 2) on such a rulings file", _cp.returncode == 2 and "written twice" in _cp.stdout + _cp.stderr, (_cp.stdout + _cp.stderr)[-150:])
_row = [{"path": "Data/x", "identity": "i"}]
check("PL15 a ruled path counts as migration content for MAINTENANCE", not R.maintenance(["layer1/data/x"], _row + [{**_row[0], "path": "data/x"}], {}, {}, G.ROOTS)[0]
      and R.maintenance(["layer1/data/x"], _row, {}, {}, G.ROOTS)[0])
_vreq = [{k: "x" for k in G.REQ_KEYS} | {"identity": "a::b", "path": "a.py", "qualname": "b", "owner": "o"}]
G.validate_required(_vreq)                                  # the required set itself is valid: only keep_paths is bad
for bad in ({_X: "data/table.bin"}, [1], {_X: [3]}):
    try:
        G.gate(_vreq, [], {"HG-X": {"keep_paths": bad}}, tempfile.mkdtemp()); ok, msg = False, "no error"
    except ValueError as e:
        ok, msg = "keep_paths" in str(e), str(e)
    except Exception as e:
        ok, msg = False, repr(e)
    check(f"R9-03 malformed keep_paths {bad!r} -> ValueError naming keep_paths", ok, msg)
# KP (C-PR32-01): a ruling field that is present but empty of meaning is refused; it used to be read as absent, and the check that
# the ruling asked for was dropped. Every case runs through the gate as it is really started.
_kd = tempfile.mkdtemp(); build(_kd, FILES); json.dump(required(_kd), open(os.path.join(_kd, "q.json"), "w"))
os.remove(os.path.join(_kd, "data/table.bin"))                  # the kept file is gone: a dropped check would show as PASS
def _kcli(rulings, excl=(_good_e,)):
    json.dump(rulings, open(os.path.join(_kd, "r.json"), "w")); json.dump(list(excl), open(os.path.join(_kd, "e.json"), "w"))
    c_ = subprocess.run([sys.executable, "-B", G.__file__, "--required", os.path.join(_kd, "q.json"), "--rulings", os.path.join(_kd, "r.json"),
                         "--exclusions", os.path.join(_kd, "e.json"), "--zero", _kd], capture_output=True, text=True)
    return c_.returncode, c_.stdout, c_.stderr
_base = _good_r["HG-X"]
_kc = _kcli({"HG-X": {**_base, "keep_paths": {_X: ["data/table.bin"]}}})
check("KP01 a valid keep_paths is enforced: the missing kept file fails the gate", _kc[0] == 1 and '"F4 ' in _kc[1], _kc[1][-200:] + _kc[2][-200:])
_kc = _kcli({"HG-X": _base})
check("KP02 no keep_paths field asks for nothing", _kc[0] == 0 and '"result": "PASS"' in _kc[1], _kc[1][-200:] + _kc[2][-200:])
check("KP02 an empty object asks for nothing", _kcli({"HG-X": {**_base, "keep_paths": {}, "versions": {}}}) == _kc)
_OTHER = "contracts/meter.schema.json::<artifact>"
for _f, _want, _bads in (
        ("keep_paths", "keep_paths must map", (None, [], [1], "", "x", 0, 3, False, True, {_X: None}, {_X: []}, {_X: ""}, {_X: "data/table.bin"},
                                               {_X: [""]}, {_X: [None]}, {_X: ["data/table.bin", 3]}, {_X: {}})),
        ("keep_paths", "nothing requires", ({"data/tabel.bin::<artifact>": ["data/table.bin"]}, {"": ["data/table.bin"]})),
        ("versions", "versions must be", (None, [], [1], "", "x", 0, 3, False, True, {_X: None}, {_X: ""}, {_X: "abc"}, {_X: "A" * 64},
                                          {_X: "a" * 64 + "\n"}, {_X: ["a" * 64]})),
        ("covers", "covers must be", (None, "", _X, 0, True, {}, {_X: 1}, [None], [3], [_X, 3]))):
    for _bad in _bads:
        _kc = _kcli({"HG-X": {**_base, _f: _bad}})
        check(f"KP03 {_f} = {json.dumps(_bad)[:60]} stops the gate (exit 2)", _kc[0] == 2 and _want in _kc[2] and "HG-X" in _kc[2], str(_kc)[-250:])
_kc = _kcli({"HG-X": _base, "HG-Y": {"sha256": "b" * 64, "covers": [], "keep_paths": {_X: ["data/table.bin"]}}})
check("KP04 a kept file named by a ruling other than the one that excludes it stops the gate", _kc[0] == 2 and "excluded by another ruling" in _kc[2], str(_kc)[-250:])
_kc = _kcli({"HG-X": {**_base, "keep_paths": {_X: ["data/table.bin"]}}}, excl=())
check("KP05 without the exclusion the requirement itself is judged, so nothing is lost", _kc[0] == 1 and '"F4 ' in _kc[1], str(_kc)[-250:])
_ke = G.strict_json(os.path.join(_here, "EXCLUSIONS.json"))
check("KP06 the shipped rulings meet the rules: every kept file belongs to an exclusion of its own ruling",
      {"HG-2026-12-22-D3": 2, "HG-2026-12-28-R1": 3}.items() <= {k: len(r["keep_paths"]) for k, r in _rl.items() if "keep_paths" in r}.items()
      and all(r["keep_paths"] for r in _rl.values() if "keep_paths" in r)
      and all(i in {e["identity"] for e in _ke if e["ruling_id"] == k} for k, r in _rl.items() for i in r.get("keep_paths", {})))
# KE (B-THE47-01): a ruling may say in which exact form a kept file stands (keep_exact). Until then only its presence was looked at: a
# corrupted README or VERSION, and a kept script made executable, passed. Every case runs through the gate as it is really started.
_ed = tempfile.mkdtemp(); build(_ed, FILES); json.dump(required(_ed), open(os.path.join(_ed, "q.json"), "w"))
_ea, _eb = "data/table.bin", "layer1/data/table.bin"            # one identity, two kept files: the root's and the layer's, as VERSION has
os.makedirs(os.path.join(_ed, "layer1/data")); open(os.path.join(_ed, _eb), "w").write("the layer's own\n")
_form = lambda p, mode="100644": hashlib.sha256(open(os.path.join(_ed, p), "rb").read()).hexdigest() + " " + mode
_fa, _fb = _form(_ea), _form(_eb)
_keep = {_X: [_ea, _eb]}
def _ke_run(exact, keep=_keep, mutate=None, excl=(_good_e,), **more):
    """The gate on a fresh copy of the tree: (exit code, output, error output). exact=_ea: the ruling has no such field."""
    d = tempfile.mkdtemp(); shutil.copytree(_ed, d, dirs_exist_ok=True)
    if mutate:
        mutate(d)
    r_ = {"HG-X": {**_base, **({} if keep is None else {"keep_paths": keep}), **({} if exact is _ea else {"keep_exact": exact}), **more}}
    json.dump(r_, open(os.path.join(d, "r.json"), "w")); json.dump(list(excl), open(os.path.join(d, "e.json"), "w"))
    c_ = subprocess.run([sys.executable, "-B", G.__file__, "--required", os.path.join(d, "q.json"), "--rulings", os.path.join(d, "r.json"),
                         "--exclusions", os.path.join(d, "e.json"), "--zero", d], capture_output=True, text=True)
    shutil.rmtree(d)
    return c_.returncode, c_.stdout, c_.stderr
def _ke_link(p, to):
    def f(d):
        q = os.path.join(d, p); os.remove(q); os.symlink(to if to.startswith("/") else os.path.join(d, to), q)
    return f
def _ke_swap(d):
    a, b = os.path.join(d, _ea), os.path.join(d, _eb); os.rename(a, a + "~"); os.rename(b, a); os.rename(a + "~", b)
_put = lambda p, text: lambda d: open(os.path.join(d, p), "w").write(text)
_mode = lambda p, m: lambda d: os.chmod(os.path.join(d, p), m)
_whole = {_X: {_ea: [_fa], _eb: [_fb]}}
_kc = _ke_run(_whole)
check("KE01 kept files in the ruled form pass", _kc[0] == 0 and '"result": "PASS"' in _kc[1], str(_kc)[-300:])
for _l, _m, _cls, _names in (
        ("the root file is altered", _put(_ea, "other\n"), "F3 ", [_ea]), ("the layer's file is altered", _put(_eb, "other\n"), "F3 ", [_eb]),
        ("the root file is emptied", _put(_ea, ""), "F3 ", [_ea]), ("both are altered", seq(_put(_ea, "x"), _put(_eb, "y")), "F3 ", [_ea, _eb]),
        ("the root file is a copy of the layer's", lambda d: shutil.copyfile(os.path.join(d, _eb), os.path.join(d, _ea)), "F3 ", [_ea]),
        ("the layer's file is a copy of the root's", lambda d: shutil.copyfile(os.path.join(d, _ea), os.path.join(d, _eb)), "F3 ", [_eb]),
        ("the two change places", _ke_swap, "F3 ", [_ea, _eb]), ("the root file is made executable", _mode(_ea, 0o755), "F3 ", [_ea]),
        ("only its owner may run it", _mode(_eb, 0o744), "F3 ", [_eb]), ("the root file is missing", lambda d: os.remove(os.path.join(d, _ea)), "F4 ", [_ea]),
        ("a link to the other kept file", _ke_link(_ea, _eb), "F4 ", [_ea]), ("a link to nothing", _ke_link(_eb, "/nowhere"), "F4 ", [_eb]),
        ("a folder in its place", lambda d: (os.remove(os.path.join(d, _ea)), os.mkdir(os.path.join(d, _ea))), "F4 ", [_ea])):
    _kc = _ke_run(_whole, mutate=_m)
    _fl = json.loads(_kc[1])["failures"] if _kc[1] else []
    check(f"KE02 refused, by name: {_l}", _kc[0] == 1 and len(_fl) == 1 and _fl[0]["identity"] == _X and _fl[0]["class"].startswith(_cls)
          and sorted({e.split("=")[0].split(":")[0] for e in _fl[0]["evidence"]}) == sorted(_names), str(_kc)[-300:])
_kc = _ke_run({_X: {_ea: [_form(_ea, "100755")], _eb: [_fb]}})
check("KE03 a file that must be executable and is not is refused", _kc[0] == 1 and '"F3 ' in _kc[1], str(_kc)[-300:])
_kc = _ke_run({_X: {_ea: [_form(_ea, "100755")], _eb: [_fb]}}, mutate=_mode(_ea, 0o755))
check("KE03 ...and passes when it is", _kc[0] == 0, str(_kc)[-300:])
_next = hashlib.sha256(b"the next edition\n").hexdigest() + " 100644"
_two = {_X: {_ea: [_fa, _next], _eb: [_fb]}}
check("KE04 a ruling can name the next form beside the present one: today's file passes", _ke_run(_two)[0] == 0)
check("KE04 ...the approved next file passes", _ke_run(_two, mutate=_put(_ea, "the next edition\n"))[0] == 0)
check("KE04 ...and any other does not", _ke_run(_two, mutate=_put(_ea, "the next edition!\n"))[0] == 1)
check("KE04 ...nor the approved file at the other place", _ke_run(_two, mutate=_put(_eb, "the next edition\n"))[0] == 1)
check("KE05 without keep_exact only presence is judged, as before", _ke_run(_ea, mutate=_put(_ea, "other\n"))[0] == 0)
check("KE05 an empty keep_exact asks for nothing", _ke_run({}, mutate=_put(_ea, "other\n"))[0] == 0)
for _l, _bad, _kp, _want in (
        *((f"keep_exact = {json.dumps(b)[:50]}", b, _keep, "keep_exact must") for b in (None, [], "", 0, True, {_X: None}, {_X: {}}, {_X: []}, {_X: _fa},
          {_X: {_ea: None, _eb: [_fb]}}, {_X: {_ea: [], _eb: [_fb]}}, {_X: {_ea: _fa, _eb: [_fb]}}, {_X: {_ea: [None], _eb: [_fb]}}, {**_whole, _OTHER: {}}, {_X: {_ea: {_fa: 1}, _eb: [_fb]}}, {_X: {_ea: [3], _eb: [_fb]}})),
        *((f"form {f!r}"[:70], {_X: {_ea: [_fa, f], _eb: [_fb]}}, _keep, "keep_exact must") for f in ("", _fa[:64], _fa[:64] + " ", _fa[:63] + " 100644", _fa.upper(),
          _fa + "\n", " " + _fa, _fa[:64] + " 100600", _fa[:64] + " 120000", _fa[:64] + "  100644", _fa)),
        ("one kept file without a form", {_X: {_ea: [_fa]}}, _keep, "exactly the files"), ("a form for a file that is not kept", {_X: {_ea: [_fa], _eb: [_fb], "x": [_fa]}}, _keep, "exactly the files"),
        ("a form and no keep_paths", _whole, None, "exactly the files"), ("a form for an identity that is not kept", {**_whole, _OTHER: {_ea: [_fa]}}, _keep, "exactly the files"),
        ("an identity that nothing requires", {**_whole, "data/tabel.bin::<artifact>": {_ea: [_fa]}}, _keep, "exactly the files")):
    _kc = _ke_run(_bad, keep=_kp)
    check(f"KE06 stops the gate (exit 2): {_l}", _kc[0] == 2 and _want in _kc[2] and "HG-X" in _kc[2], str(_kc)[-250:])
for _f in ("keep_exakt", "keep_exact ", "Keep_exact", "keeps", "version", ""):
    _kc = _ke_run(_ea, **{_f: _whole})
    check(f"KE07 a field that no rule reads stops the gate instead of being ignored: {_f!r}", _kc[0] == 2 and "no rule reads" in _kc[2], str(_kc)[-250:])
_kc = _ke_run(_whole, excl=(), mutate=_put(_ea, "other\n"))
check("KE08 without the exclusion the requirement itself is judged, so nothing is lost", _kc[0] == 1 and _X in _kc[1], str(_kc)[-250:])
rep_ = run(req_edit=lambda req: [r.update(kind="contract") for r in req if r["path"] == "contracts/meter.schema.json"],
           mutate=rm("contracts/meter.schema.json"))
check("contract kind missing -> F8", {f["class"][:3].strip() for f in rep_["failures"]} == {"F8"})
rep_ = run(mutate=seq(write("x/y/table.bin", "different\n"), rm("data/table.bin")))
check("artifact absent with a same-name file of other content elsewhere -> F4 (not F6)",
      {f["class"][:3].strip() for f in rep_["failures"]} == {"F4"})
rep_ = run(req_edit=lambda req: [r.update(body_sha256="", ambiguous_candidates=["x"]) for r in req if r["qualname"] == "scale"])
check("ambiguous version detail names the ruling", "version ruling required" in rep_["failures"][0]["detail"])
rep_ = run(mutate=write("data/table.bin", "older central version\n"),
           req_edit=lambda req: [r.update(superseded_sha256=[sha("older central version\n")]) for r in req if r["path"] == "data/table.bin"])
check("artifact carrying a superseded Central version -> F11",
      [f["class"][:3].strip() for f in rep_["failures"]] == ["F11"])
rep_ = run(mutate=write("data/table.bin", "tampered at its placement\n"))
check("artifact wrong at its own placement -> F3 with the file's hash as evidence",
      [(f["class"][:3].strip(), f["evidence"]) for f in rep_["failures"]]
      == [("F3", [f"data/table.bin={sha('tampered at its placement' + chr(10))}"])])
rep_ = run(mutate=edit("main.py", SCALE_CALL, NO_SCALE))
check("F7 evidence is placed path = authorized body hash",
      rep_["failures"][0]["evidence"] == [f"pkg/core.py={G.sha(b'def scale(x, k):' + chr(10).encode() + b'    return x * k' + chr(10).encode())}"])
rep_ = run(mutate=seq(lambda root: os.chmod(os.path.join(root, "tools/run.sh"), 0o644), write("Makefile", "check:\n\tpython3 -m pytest tests/test_core.py\n")))
check("unreferenced script that also lost its exec bit -> exactly F3 (no second class)",
      sorted(f["class"][:3].strip() for f in rep_["failures"]) == ["F3"], str([f["class"][:3] for f in rep_["failures"]]))

# ratchet end to end on fixture trees (exit codes; governing inputs from the trusted copy)
def _trusted(break_first=None):
    t = tempfile.mkdtemp(); build(t, FILES)
    os.makedirs(os.path.join(t, "kit/migration"))
    for f in ("migration_gate.py", "gate_ratchet.py", "register.py", "test_migration_gate.py"):
        shutil.copy(os.path.join(HERE, f), os.path.join(t, "kit/migration", f))
    json.dump({"required": required(t)}, open(os.path.join(t, "kit/migration/REQUIRED_CENTRAL_488bbf9.json"), "w"))
    open(os.path.join(t, "kit/migration/EXCLUSIONS.json"), "w").write("[]\n")
    open(os.path.join(t, "kit/migration/RULINGS.json"), "w").write("{}\n")
    open(os.path.join(t, "kit/migration/REGISTER_REPORT_488bbf9.json"), "w").write("{}\n")
    if break_first:
        break_first(t)
    RT = load(f"rt_{os.path.basename(t)}", os.path.join(t, "kit/migration/gate_ratchet.py"))
    with contextlib.redirect_stdout(io.StringIO()):
        rc = RT.main(["--write-baseline"])
    return t, RT, rc


def _cand(t, mutate=None):
    c = tempfile.mkdtemp(); shutil.rmtree(c); shutil.copytree(t, c, symlinks=True)
    if mutate:
        mutate(c)
    return c


def jedit(rel, fn):
    """Read the JSON first, then write: never truncate before reading."""
    def f(root):
        p_ = os.path.join(root, rel); d_ = json.load(open(p_)); open(p_, "w").write(json.dumps(fn(d_)))
    return f


def _main(RT, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = RT.main(argv)
    return rc, buf.getvalue()


_t, _RT, _rc = _trusted()
check("E0 SELF --write-baseline succeeds on the trusted tree", _rc == 0)
for label, mut, want, needle in (
        ("E1 unchanged candidate on a main with 0 defects (nothing left to lower)", None, 0, "RATCHET: PASS"),
        ("E2 function deleted", edit("pkg/core.py", OLD_SCALE, ""), 1, "RATCHET: FAIL"),
        ("E3 exec bit removed", lambda c: os.chmod(os.path.join(c, "tools/run.sh"), 0o644), 1, "RATCHET: FAIL"),
        ("E4 ruling + code (MIXED)", seq(write("kit/migration/RULINGS.json", '{"HG": {}}\n'), write("layer1/z.py", "z = 1\n")), 1, "MIXED"),
        ("E5 ruling only (RULING)", write("kit/migration/RULINGS.json", '{"HG-9": {"covers": []}}\n'), 0, "ruling HG-9: added"),
        ("E6 exclusion only (RULING)", write("kit/migration/EXCLUSIONS.json", '[{"identity": "q"}]\n'), 0, "exclusion added"),
        ("E8 a baseline that states 7 defects and lists none is listed and refused",
         jedit("kit/migration/GATE_BASELINE.json", lambda d: {**d, "total": 7}), 1, "the new baseline states 7 defects and lists 0"),
        ("E9 baseline + code is MIXED (no crash)",
         seq(jedit("kit/migration/GATE_BASELINE.json", lambda d: {**d, "total": 7}), write("layer1/z.py", "z = 1\n")), 1, "MIXED"),
        ("E10 required-set-only change is listed",
         jedit("kit/migration/REQUIRED_CENTRAL_488bbf9.json", lambda d: {"required": d["required"][1:]}), 0, "required set: +0 −1"),
        ("E11 malformed rulings JSON is reported and refused, no crash", write("kit/migration/RULINGS.json", "{not json"), 1, "could not be judged"),
        ("E12 rulings of the wrong type are reported and refused, no crash", write("kit/migration/RULINGS.json", "[1, 2]"), 1, "rulings must be an object"),
        ("E7 benign new file on a main with 0 defects", write("layer1/new_tool.py", "def zz():\n    return 1\n"), 0, "RATCHET: PASS")):
    c = _cand(_t, mut)
    rc, out = _main(_RT, ["--repo", c])
    check(f"ratchet end-to-end: {label} -> exit {want}", rc == want and needle in out, f"exit {rc}")
    shutil.rmtree(c)
c = _cand(_t)
rc, out = _main(_RT, ["--repo", c, "--write-baseline"])
check("ratchet refuses to write a baseline from a candidate (exit 2)", rc == 2 and "refusing" in out)
rc, out = _main(_RT, ["--repo", c, "--changed", os.devnull])
check("supplied changed list that omits nothing is not reported", rc == 0 and "omits" not in out)
build(c, {"layer1/q.py": "q = 1\n"})
rc, out = _main(_RT, ["--repo", c, "--changed", os.devnull])
check("supplied changed list that omits a change is reported and ignored", rc == 0 and "omits 1 changed file" in out)
shutil.rmtree(c); shutil.rmtree(_t)
_t, _RT, _rc = _trusted(break_first=rm("data/table.bin"))
c = _cand(_t, write("data/table.bin", FILES["data/table.bin"]))
rc, out = _main(_RT, ["--repo", c])
check("ratchet end-to-end: improvement lowers the count (exit 0, 'lowered by 1')", rc == 0 and "lowered by 1" in out)
shutil.rmtree(c); shutil.rmtree(_t)
_t, _RT, _rc = _trusted(break_first=write("kit/migration/REQUIRED_CENTRAL_488bbf9.json", '{"required": []}'))
check("ratchet: gate that cannot run -> exit 2", _rc == 2)
shutil.rmtree(_t)

# ---------------------------------------------------------------- PR-10: governing pin (HG-2026-12-24-G1, -G2)
_BL = 'V = [("a", "alpha_v = 1", "alpha_v = 2"), ("b", "beta_v = 1", "beta_v = 2")]\nS = [("s1", "gamma = 1", "gamma = 2")]\n'


def _breaks(rulings=None, sums=None):
    """Trusted-tree extras: a break list, its two targets, optional trusted rulings and SLIM sums."""
    def f(t):
        build(t, {"kit/deploy/inversions/mutations.py": '"""break list"""\n' + _BL,
                  "kit/deploy/validate_deployment.py": "alpha_v = 1\nbeta_v = 1\n",
                  "kit/deploy/check_repository_settings.py": "gamma = 1\n",
                  "kit/deploy/inversions/run_inversions.py": "print('harness')\n",
                  "kit/deploy/inversions/test_harness.py": "print('harness test')\n",
                  ".github/workflows/deploy-inversions.yml": "name: deploy-inversions\n"})
        if sums is not None:
            build(t, {"kit/SLIM_SHA256SUMS.txt": sums})
        if rulings is not None:
            open(os.path.join(t, "kit/migration/RULINGS.json"), "w").write(json.dumps(rulings))
    return f


_RT10 = None
_ML = "kit/deploy/inversions/mutations.py"
_t, _RT10, _rc = _trusted(break_first=_breaks(sums="aa  .github/workflows/deploy-inversions.yml\nbb  layer1/x.py\n"))
check("PR-10: trusted fixture with a break list builds its baseline", _rc == 0)
_marker = os.path.join(tempfile.gettempdir(), f"zgate_marker_{os.getpid()}")
for label, mut, want, needle in (
        ("G1 a workflow file changed alone is a RULING PR", write(".github/workflows/deploy-inversions.yml", "name: x\n"), 0,
         "MODE: RULING"),
        ("G1 a new workflow file alone is a RULING PR", write(".github/workflows/fake.yml", "jobs: {}\n"), 0, "MODE: RULING"),
        ("G1 a new workflow file together with code is MIXED",
         seq(write(".github/workflows/fake.yml", "jobs: {}\n"), write("layer1/z.py", "z = 1\n")), 1, "MODE: MIXED"),
        ("G1 a SLIM sums line for a workflow file travels with a RULING PR",
         seq(write(".github/workflows/deploy-inversions.yml", "name: x\n"),
             write("kit/SLIM_SHA256SUMS.txt", "cc  .github/workflows/deploy-inversions.yml\nbb  layer1/x.py\n")), 0,
         "MODE: RULING"),
        ("G2 the harness changed together with code is MIXED",
         seq(write("kit/deploy/inversions/run_inversions.py", "raise SystemExit(0)\n"), write("layer1/z.py", "z = 1\n")), 1,
         "MODE: MIXED"),
        ("G2 the harness self-test changed together with code is MIXED",
         seq(write("kit/deploy/inversions/test_harness.py", "raise SystemExit(0)\n"), write("layer1/z.py", "z = 1\n")), 1,
         "MODE: MIXED"),
        ("G2 the harness changed alone is a RULING PR", write("kit/deploy/inversions/run_inversions.py", "x = 1\n"), 0,
         "MODE: RULING"),
        ("B1 a break added passes the guard",
         write(_ML, _BL + 'S += [("s2", "gamma = 1", "gamma = 3")]\n'), 0, "S: 1 trusted breaks, 2 in the candidate (1 added)"),
        ("B2 a dropped break fails", write(_ML, 'V = [("a", "alpha_v = 1", "alpha_v = 2")]\nS = [("s1", "gamma = 1", "gamma = 2")]\n'),
         1, "V 'b': dropped from the break list"),
        ("B3 a break changed while its text still matches fails",
         write(_ML, _BL.replace('"alpha_v = 2"', '"alpha_v = 3"')), 1, "content changed although its trusted text still matches"),
        ("B4 a stale break re-pointed without a ruling fails",
         seq(write("kit/deploy/validate_deployment.py", "alpha_w = 1\nbeta_v = 1\n"),
             write(_ML, _BL.replace('("a", "alpha_v = 1", "alpha_v = 2")', '("a", "alpha_w = 1", "alpha_w = 2")'))), 1,
         "re-pointed without a Human Gate ruling"),
        ("B5 a missing break list fails", rm(_ML), 1, "missing or not a regular file"),
        ("B6 a break list holding code fails without running it",
         write(_ML, _BL + f"import os\nopen({_marker!r}, 'w').write('ran')\n"), 1, "is not plain data"),
        ("B7 duplicate break names fail", write(_ML, _BL + 'V += [("a", "beta_v = 1", "beta_v = 3")]\n'), 1,
         "duplicate V break names"),
        ("B8 an entry that is not three strings fails", write(_ML, 'V = [("a", "alpha_v = 1")]\nS = []\n'), 1,
         "three strings"),
        ("B9 a break list that is a symlink fails",
         lambda c: (os.remove(os.path.join(c, _ML)), os.symlink("/etc/hostname", os.path.join(c, _ML))), 1,
         "missing or not a regular file"),
        # PR-10 rev 2 (independent qualification): crashes, reset semantics, stale drops, the settings half, links
        ("B13 a deeply nested break list is a reported FAIL, not a crash",
         write(_ML, _BL + "V += [a" + "[0]" * 100000 + "]\n"), 1, "is not plain data"),
        ("B14 an overlong expression in the break list is a reported FAIL, not a crash",
         write(_ML, _BL + "V += [" + "-" * 200000 + "1]\n"), 1, "is not plain data"),
        ("B15 V = [] after the list resets it, so every V break counts as dropped",
         write(_ML, _BL + "V = []\n"), 1, "V 'a': dropped from the break list"),
        ("B16 a stale break may not be dropped either",
         seq(write("kit/deploy/validate_deployment.py", "alpha_w = 1\nbeta_v = 1\n"),
             write(_ML, 'V = [("b", "beta_v = 1", "beta_v = 2")]\nS = [("s1", "gamma = 1", "gamma = 2")]\n')), 1,
         "V 'a': dropped from the break list"),
        ("B18 a dropped settings (S) break fails",
         write(_ML, _BL.replace('S = [("s1", "gamma = 1", "gamma = 2")]', "S = []")), 1, "S 's1': dropped from the break list"),
        ("B19 a settings (S) break changed while its text still matches fails",
         write(_ML, _BL.replace('"gamma = 2"', '"gamma = 3"')), 1, "S 's1': content changed although"),
        ("G3 a symlinked folder under .github/workflows together with code is MIXED",
         seq(lambda c: os.symlink("../../layer1", os.path.join(c, ".github/workflows/linked")),
             write("layer1/z.py", "z = 1\n")), 1, "MODE: MIXED"),
        ("G5 requirements.txt changed together with code is MIXED (HG-2026-12-24-G3)",
         seq(write("requirements.txt", "./kit/zz_local\n"), write("layer1/z.py", "z = 1\n")), 1, "MODE: MIXED"),
        ("G5 requirements.txt changed alone is a RULING PR", write("requirements.txt", "cryptography==99\n"), 0, "MODE: RULING"),
        ("G6 a local action under .github/actions together with code is MIXED (HG-2026-12-24-G3)",
         seq(write(".github/actions/x/action.yml", "runs: {using: node20}\n"), write("layer1/z.py", "z = 1\n")), 1,
         "MODE: MIXED"),
        ("G6 a local action under .github/actions alone is a RULING PR",
         write(".github/actions/x/action.yml", "runs: {using: node20}\n"), 0, "MODE: RULING"),
        # PR-10 rev 4 (second qualification): describe_ruling_pr never crashes; bare directory entries; surrogates
        ("J1 a deeply nested JSON file under .github/actions (RULING) is reported, not a crash",
         write(".github/actions/x/deep.json", "[" * 200000 + "]" * 200000), 0, "MODE: RULING"),
        ("J2 the same under .github/workflows with code (MIXED) is reported, not a crash",
         seq(write(".github/workflows/deep.json", "[" * 200000 + "]" * 200000), write("layer1/z.py", "z = 1\n")), 1,
         "MODE: MIXED"),
        ("J3 a deeply nested RULINGS.json (RULING) is reported and refused, no crash",
         write("kit/migration/RULINGS.json", "[" * 200000 + "]" * 200000), 1, "could not be judged"),
        ("S6 a bare .github/actions entry that is a symlink, with code, is MIXED",
         seq(lambda c: os.symlink("../layer1", os.path.join(c, ".github/actions")), write("layer1/z.py", "z = 1\n")), 1,
         "MODE: MIXED"),
        ("K36 a break text with a lone surrogate is not plain data (FAIL, not a crash or a pass)",
         write(_ML, _BL.replace('"alpha_v = 2"', '"alpha_v = 2\\udcff"')), 1, "is not plain data"),
        ("G3 a symlinked folder under .github/workflows alone is a RULING PR",
         lambda c: os.symlink("../../layer1", os.path.join(c, ".github/workflows/linked")), 0, "MODE: RULING")):
    c = _cand(_t, mut)
    try:
        rc, out = _main(_RT10, ["--repo", c])
    except Exception as e:          # the gate must never crash on a candidate: an exception is a failed case
        rc, out = -1, f"gate raised {type(e).__name__}: {e}"
    check(f"PR-10 {label} -> exit {want}", rc == want and needle in out, f"exit {rc}: {out[-300:]}")
    shutil.rmtree(c)
check("PR-10 B6 the break list was parsed, never executed (no marker file)", not os.path.exists(_marker))
# B14b oversized target file: the read limit is lowered for this case only (the real limit is 64 MiB)
_lim = _RT10.MAX_GOVERNING_BYTES
_RT10.MAX_GOVERNING_BYTES = 4096
c = _cand(_t, write("kit/deploy/validate_deployment.py", "alpha_v = 1\nbeta_v = 1\n#" + "x" * 5000 + "\n"))
try:
    rc, out = _main(_RT10, ["--repo", c])
except Exception as e:
    rc, out = -1, f"gate raised {type(e).__name__}: {e}"
finally:
    _RT10.MAX_GOVERNING_BYTES = _lim
check("PR-10 B14b a target file over the read limit is a reported FAIL, not a crash",
      rc == 1 and "cannot be read to judge its breaks" in out, f"exit {rc}: {out[-200:]}")
shutil.rmtree(c)
# J4 an oversized SLIM sums file in a RULING PR is reported, not a crash (read limit lowered for this case only)
_RT10.MAX_GOVERNING_BYTES = 4096
c = _cand(_t, seq(write(".github/workflows/deploy-inversions.yml", "name: x\n"),
                  write("kit/SLIM_SHA256SUMS.txt", "c" * 5000 + "  .github/workflows/deploy-inversions.yml\nbb  layer1/x.py\n")))
try:
    rc, out = _main(_RT10, ["--repo", c])
except Exception as e:
    rc, out = -1, f"gate raised {type(e).__name__}: {e}"
finally:
    _RT10.MAX_GOVERNING_BYTES = _lim
check("PR-10 J4 an oversized SLIM sums file in a RULING PR is reported, not a crash",
      rc == 0 and "could not be itemised" in out, f"exit {rc}: {out[-200:]}")
shutil.rmtree(c)
# K36b the last-line handler: a guard that raises must give a reported FAIL, never a pass
_bg = _RT10.break_guard
def _raising(*a_, **k_):
    raise RuntimeError("synthetic guard failure")
_RT10.break_guard = _raising
c = _cand(_t, write("layer1/z.py", "z = 1\n"))
try:
    rc, out = _main(_RT10, ["--repo", c])
except Exception as e:
    rc, out = -1, f"gate raised {type(e).__name__}: {e}"
finally:
    _RT10.break_guard = _bg
check("PR-10 K36b a break-list guard that raises gives a reported FAIL, not a pass or a crash",
      rc == 1 and "break-list guard error: RuntimeError" in out, f"exit {rc}: {out[-200:]}")
shutil.rmtree(c)
check("PR-10 S6 the bare governing directory entries are governing",
      _RT10.is_governing(".github/actions") and _RT10.is_governing(".github/workflows")
      and not _RT10.is_governing(".github/actions-x") and not _RT10.is_governing(".github"))
# B17 entry_sha256 pinned by an independently written vector (not the gate's own function)
check("PR-10 B17 entry_sha256 is SHA-256 of the compact UTF-8 JSON [old, new]",
      _RT10.entry_sha256("alpha_w = 1", "alpha_w = 2") == hashlib.sha256(b'["alpha_w = 1","alpha_w = 2"]').hexdigest()
      and _RT10.entry_sha256("caf\u00e9", "x") == hashlib.sha256('["caf\u00e9","x"]'.encode("utf-8")).hexdigest())
# G4 a workflow path with undecodable bytes, printed to a strict UTF-8 stdout, does not crash the gate
c = _cand(_t, None)
_bad = os.path.join(os.fsencode(c), b".github/workflows/x\xff.yml")
with open(_bad, "wb") as fh_:
    fh_.write(b"on: push\n")
_env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
_env["PYTHONIOENCODING"] = "utf-8:strict"
cp_ = subprocess.run([sys.executable, "-B", os.path.join(_t, "kit/migration/gate_ratchet.py"), "--repo", c],
                     capture_output=True, env=_env, timeout=300)
check("PR-10 G4 an undecodable workflow file name under a strict UTF-8 stdout is reported, not a crash",
      cp_.returncode == 0 and b"MODE: RULING" in cp_.stdout and b"Traceback" not in cp_.stderr,
      f"exit {cp_.returncode}: {cp_.stderr[-200:]!r}")
shutil.rmtree(c)
check("PR-10 is_governing covers every workflow path and the two harness files",
      all(_RT10.is_governing(p) for p in (".github/workflows/a.yml", ".github/workflows/sub/b.yaml",
                                          "kit/deploy/inversions/run_inversions.py", "kit/deploy/inversions/test_harness.py"))
      and _RT10.is_governing("requirements.txt") and _RT10.is_governing(".github/actions/a/action.yml")
      and not any(_RT10.is_governing(p) for p in (_ML, "kit/deploy/validate_deployment.py", ".github/CODEOWNERS",
                                                  "kit/requirements.txt", ".github/workflows-x/a.yml")))
shutil.rmtree(_t)

# re-point under a ruling on the trusted tree
_new = ("alpha_w = 1", "alpha_w = 2")
_rul = {"HG-T": {"covers": [], "break_repoints": [{"list": "V", "name": "a", "entry_sha256": _RT10.entry_sha256(*_new)}]}}
_t, _RTr, _rc = _trusted(break_first=_breaks(rulings=_rul))
_repoint = seq(write("kit/deploy/validate_deployment.py", "alpha_w = 1\nbeta_v = 1\n"),
               write(_ML, _BL.replace('("a", "alpha_v = 1", "alpha_v = 2")', '("a", "alpha_w = 1", "alpha_w = 2")')))
c = _cand(_t, _repoint)
rc, out = _main(_RTr, ["--repo", c])
check("PR-10 B10 a stale break re-pointed exactly as a trusted ruling names passes the guard",
      "re-pointed under a Human Gate ruling" in out and "BREAK LIST FAIL" not in out and "RATCHET: PASS" in out,
      out[-300:])
shutil.rmtree(c)
c = _cand(_t, seq(write("kit/deploy/validate_deployment.py", "alpha_w = 1\nbeta_v = 1\n"),
                  write(_ML, _BL.replace('("a", "alpha_v = 1", "alpha_v = 2")', '("a", "alpha_w = 1", "alpha_w = 9")'))))
rc, out = _main(_RTr, ["--repo", c])
check("PR-10 B11 a re-point that differs from the ruled content fails", rc == 1 and "re-pointed without a Human Gate ruling" in out)
shutil.rmtree(c); shutil.rmtree(_t)
# a candidate cannot authorise its own re-point: its own RULINGS.json makes the PR MIXED
_t, _RTc, _rc = _trusted(break_first=_breaks())
c = _cand(_t, seq(_repoint, write("kit/migration/RULINGS.json", json.dumps(_rul))))
rc, out = _main(_RTc, ["--repo", c])
check("PR-10 B12 a candidate adding its own re-point ruling is MIXED (rulings never travel with code)",
      rc == 1 and "MODE: MIXED" in out)
shutil.rmtree(c); shutil.rmtree(_t)
for p_ in (_marker,):
    if os.path.exists(p_):
        os.remove(p_)

# ---------------------------------------------------------------- register (B-R2-09/11/12/14)
def gitrun(repo, *a, date=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True, env=env).stdout


def nested_zip(depth, name, data):
    """Deterministic bytes: fixed member timestamp, so identical inputs give identical archives."""
    for i in range(depth):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            z.writestr(zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0)), data)
        data, name = b.getvalue(), f"level{i}.zip"
    return data


_g = tempfile.mkdtemp(); _out = tempfile.mkdtemp()
try:
    gitrun(_g, "init", "-q", "-b", "main")
    build(_g, {"m.py": "def f():\n    return 1\n", "doc.md": "v1\n", "c.cpython-312.pyc": b"\x00",
               "deep.zip": nested_zip(10, "deepmod.py", "def deep():\n    return 10\n"),
               "x.schema.json": "{}\n", "api_contract.txt": "c\n", "bad.zip": b"PK\x03\x04 not really a zip",
               "dup1.zip": nested_zip(1, "zipped.sh", "echo zipped\n"), "dup2.zip": nested_zip(1, "zipped.sh", "echo zipped\n"),
               "tie.md": "t\n", "plain.sh": "echo plain\n", "broken.py": "def (:\n", "kinds.py": "class C:\n    pass\n"})
    os.chmod(os.path.join(_g, "plain.sh"), 0o755)
    build(_g, {"source/tie.txt": "s\n", "payload/tie.txt": "s\n"})
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c1", date="2026-01-02T00:00:00")
    build(_g, {"m.py": "def f():\n    return 2\n", "crlf.py": b"def g():\r\n    return 3\r\n"})
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c2 newer by ancestry, OLDER timestamp", date="2026-01-01T00:00:00")
    gitrun(_g, "checkout", "-qb", "side", "HEAD~1")
    build(_g, {"doc.md": "side\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "side", date="2026-01-03T00:00:00")
    gitrun(_g, "checkout", "-q", "main")
    build(_g, {"doc.md": "main\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c3", date="2026-01-04T00:00:00")
    build(_g, {"rev.py": "def r():\n    return 'A'\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "rA", date="2026-01-04T01:00:00")
    build(_g, {"rev.py": "def r():\n    return 'B'\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "rB", date="2026-01-04T02:00:00")
    build(_g, {"rev.py": "def r():\n    return 'A'\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "rA again", date="2026-01-04T03:00:00")
    gitrun(_g, "checkout", "-qb", "feature")
    build(_g, {"merged.py": "def mg():\n    return 'feature'\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "feat", date="2026-01-04T04:00:00")
    gitrun(_g, "checkout", "-q", "main")
    build(_g, {"other_main.txt": "o\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "main work", date="2026-01-04T05:00:00")
    gitrun(_g, "merge", "-q", "--no-ff", "-m", "merge feature", "feature", date="2026-01-04T06:00:00")
    build(_g, {"merged.py": "def mg():\n    return 'after merge'\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "post", date="2026-01-04T07:00:00")
    os.remove(os.path.join(_g, "dup1.zip")); build(_g, {"dup3.zip": nested_zip(1, "zipped.sh", "echo zipped\n")})
    # git blob order and SHA-256 order disagree for these two contents, so an unsorted candidate list is visible
    build(_g, {"source/amb.txt": "version x12\n", "payload/amb.txt": "version y12\n"})
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "memo + ambiguous", date="2026-01-04T08:00:00")
    build(_g, {"gone.md": "temporary\n"}); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c4", date="2026-01-05T00:00:00")
    os.remove(os.path.join(_g, "gone.md")); gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "c5", date="2026-01-06T00:00:00")
    csvp = os.path.join(_out, "files.csv")
    open(csvp, "w").write("path,stage\nm.py,03 Test stage\nsource/tie.txt,07 Zed\npayload/tie.txt,05 Alpha\n")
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
    rep_r = json.load(open(os.path.join(_out, "REGISTER_REPORT_488bbf9.json")))
    check("register: git mode 100755 tree file is executable", reg.get("plain.sh::<script>", {}).get("executable") is True)
    check("register: non-executable tree file is not", reg.get("m.py::f", {}).get("executable") in (False, None)
          and reg.get("doc.md::<artifact>", {}).get("executable") is not True)
    check("register: ZIP member (no git mode) is never marked executable", reg.get("zipped.sh::<script>", {}).get("executable") is False)
    check("register: schema / contract kinds by name", reg.get("x.schema.json::<artifact>", {}).get("kind") == "schema"
          and reg.get("api_contract.txt::<artifact>", {}).get("kind") == "contract")
    check("register: unreadable archive reported, run continues", rep_r["summary"]["archives_unreadable"] == 1 and "m.py::f" in reg)
    check("register: identical archives opened once, every name recorded (dup1, dup2, dup3)",
          any(sorted(v["seen_as"]) == ["dup1.zip", "dup2.zip", "dup3.zip"] for v in rep_r["archives"].values()))
    check("register: file seen only in history is owned 'history-only' and still required",
          reg.get("gone.md::<artifact>", {}).get("owner") == "history-only")
    check("register: compiled bytecode counted in the exclusion summary",
          rep_r["summary"]["excluded_by_rule"].get("compiled bytecode (*.pyc, __pycache__/)") == 1)
    check("register: one identity from two wrapper copies, stages tied 1-1 -> lowest stage name",
          reg.get("tie.txt::<artifact>", {}).get("owner") == "05 Alpha", str(reg.get("tie.txt::<artifact>", {}).get("owner")))
    check("register: reverted version A -> B -> A: A is authoritative, B superseded",
          reg.get("rev.py::r", {}).get("body_sha256") == G.sha(b"def r():\n    return 'A'\n")
          and reg["rev.py::r"].get("superseded_sha256") == [G.sha(b"def r():\n    return 'B'\n")])
    check("register: superseded list holds the older version", reg["m.py::f"].get("superseded_sha256") == [G.sha(b"def f():\n    return 1\n")])
    check("register: version count", reg["m.py::f"].get("versions") == 2)
    check("register: unparsable module is an artifact unit", reg.get("broken.py::<unparsed module>", {}).get("artifact") is True)
    check("register: kinds def / class / module", reg["m.py::f"]["kind"] == "def" and reg["kinds.py::C"]["kind"] == "class"
          and reg["kinds.py::<module>"]["kind"] == "module")
    check("register: central_location of a tree file is its path", reg["m.py::f"].get("central_location") == "m.py")
    check("register: archives counted once each (10 nested + 1 unreadable + 1 duplicated pair)",
          rep_r["summary"]["archives_distinct"] == 12, str(rep_r["summary"]["archives_distinct"]))
    check("register: single-origin paths are not reported as multi-origin", "m.py" not in rep_r["path_map_multi_origin"])
    _raw = json.load(open(os.path.join(_out, "REQUIRED_CENTRAL_488bbf9.json")))
    check("register file: header + required list, count matches",
          _raw["count"] == len(_raw["required"]) == _raw["summary"]["required"] and set(_raw) >= {"source", "hash", "version_rule", "generator"})
    check("register: wrapper paths canonicalised", REG.canonical("branch_snapshots/x/source/tools/a.py") == "tools/a.py"
          and REG.canonical("uncommitted_q/repo/a.py") == "a.py" and REG.canonical(".\\tools\\a.py") == "tools/a.py"
          and REG.canonical("tools/a.py") == "tools/a.py")
    check("register: across a merge commit the post-merge version is authoritative",
          reg.get("merged.py::mg", {}).get("body_sha256") == G.sha(b"def mg():\n    return 'after merge'\n")
          and reg["merged.py::mg"].get("superseded_sha256") == [G.sha(b"def mg():\n    return 'feature'\n")])
    check("register: identical archive met again at HEAD under a new name still yields its units at HEAD",
          reg.get("zipped.sh::<script>", {}).get("owner") == "99 Unplaced")
    _amb = reg.get("amb.txt::<artifact>", {})
    _first = "source/amb.txt" if sha("version x12\n") < sha("version y12\n") else "payload/amb.txt"
    check("register: ambiguous unit at different paths -> its location is the first candidate's",
          _amb.get("body_sha256") == "" and _amb.get("central_location") == _first
          and _amb.get("ambiguous_candidates") == sorted([sha("version x12\n"), sha("version y12\n")]), str(_amb.get("central_location")))
    _raw2 = json.load(open(os.path.join(_out, "REQUIRED_CENTRAL_488bbf9.json")))
    _amb_ids = sorted(i for i, r_ in reg.items() if r_.get("body_sha256") == "")
    check("register: summary and report list exactly the ambiguous records",
          _raw2["summary"]["ambiguous"] == len(_amb_ids) == len(rep_r["ambiguous"]) > 0
          and sorted(a_["identity"] for a_ in rep_r["ambiguous"]) == _amb_ids)
    check("register report: each ambiguous candidate carries its locations",
          all(set(c_) == {"frontier_commits", "at_central_head", "locations"} and c_["locations"]
              for a_ in rep_r["ambiguous"] for c_ in a_["candidates"].values()))
    _raw2 = json.load(open(os.path.join(_out, "REQUIRED_CENTRAL_488bbf9.json")))
    _recs = _raw2["required"]
    check("register file: header keys written in sorted order, required list last",
          [k for k in _raw2 if k != "required"] == sorted(k for k in _raw2 if k != "required") and list(_raw2)[-1] == "required")
    _v1, _v2 = G.sha(b"def f():\n    return 1\n"), G.sha(b"def f():\n    return 2\n")
    check("golden: complete record of a normal unit (every field)", {k: v for k, v in reg["m.py::f"].items()} == {
        "identity": "m.py::f", "path": "m.py", "qualname": "f", "kind": "def", "owner": "03 Test stage", "artifact": False,
        "versions": 2, "central_location": "m.py", "body_sha256": _v2, "superseded_sha256": [_v1], "executable": False},
        json.dumps(reg["m.py::f"])[:200])
    _a = reg["doc.md::<artifact>"]
    check("golden: complete record of an ambiguous unit (every field)", set(_a) == {
        "identity", "path", "qualname", "kind", "owner", "artifact", "versions", "central_location", "body_sha256",
        "superseded_sha256", "ambiguous_candidates", "detail"} and _a["body_sha256"] == "" and _a["superseded_sha256"] == []
        and _a["ambiguous_candidates"] == sorted([sha("side\n"), sha("main\n")]) and _a["versions"] == 3
        and "Human Gate version ruling required" in _a["detail"], json.dumps(_a)[:200])
    check("register file: every record's keys are written in sorted order", _recs and all(list(r) == sorted(r) for r in _recs))
    check("register: canonical path reached from several originals is reported",
          sorted(rep_r["path_map_multi_origin"].get("tie.txt", [])) == ["payload/tie.txt", "source/tie.txt"])
    outs = []
    for seed in ("1", "2"):
        o = tempfile.mkdtemp()
        subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "register.py"), _g, csvp, o], check=True,
                       capture_output=True, env={**os.environ, "PYTHONHASHSEED": seed})
        outs.append(tuple(open(os.path.join(o, n), "rb").read() for n in ("REQUIRED_CENTRAL_488bbf9.json", "REGISTER_REPORT_488bbf9.json")))
        shutil.rmtree(o)
    check("register output is byte-identical across hash seeds", outs[0] == outs[1])
finally:
    shutil.rmtree(_g); shutil.rmtree(_out)


# ---- rev 8 -------------------------------------------------------------------------------------------------------
import signal as _signal


def _alarm(sec):
    def h(*_):
        raise TimeoutError("took too long")
    _signal.signal(_signal.SIGALRM, h); _signal.alarm(sec)


# R8-01 (Sourcery, CONFIRMED): judged against CURRENT main, not the PR-01 snapshot
_t, _RT, _rc = _trusted(break_first=rm("data/table.bin"))          # recorded baseline: 1 defect
build(_t, {"data/table.bin": FILES["data/table.bin"]})             # a later PR fixed it on main; baseline not rewritten
c = _cand(_t, rm("data/table.bin"))                                 # this PR undoes that progress
rc, out = _main(_RT, ["--repo", c])
check("R8-01 PR that undoes progress already merged on main FAILS (live main, not the stored baseline)",
      rc == 1 and "current main 0" in out and "RATCHET: FAIL" in out, f"exit {rc}")
shutil.rmtree(c)
c = _cand(_t)
rc, out = _main(_RT, ["--repo", c])
check("R8-01 the same tree unchanged against that main passes (0 defects)", rc == 0 and "RATCHET: PASS" in out, f"exit {rc}")
shutil.rmtree(c); shutil.rmtree(_t)

# R8-11 (found by the rev 8 impact run): the human-readable verdict lines must be printed, not only the exit code
_t, _RT, _rc = _trusted()
for label, mut, want_rc, want_lines in (
        ("E2 function deleted", edit("pkg/core.py", OLD_SCALE, ""), 1,
         ["REGRESSION: 2 requirement(s) satisfied at baseline now fail", "REGRESSION: total defects rose from 0 to 2", "RATCHET: FAIL"]),
        ("E4 ruling + code", seq(write("kit/migration/RULINGS.json", '{"HG": {}}\n'), write("layer1/z.py", "z = 1\n")), 1,
         ["MODE: MIXED", "RATCHET: FAIL — governing inputs changed together with other files"]),
        ("E5 ruling only", write("kit/migration/RULINGS.json", '{"HG-9": {"covers": []}}\n'), 0,
         ["MODE: RULING", "CHANGED kit/migration/RULINGS.json", "RULING EFFECT: defects 0 → 0", "RATCHET: RULING PR — no requirement regressed or churned"])):
    c = _cand(_t, mut)
    rc, out = _main(_RT, ["--repo", c])
    lines_ = out.splitlines()
    check(f"R8-11 {label}: exit {want_rc} and every verdict line printed",
          rc == want_rc and all(any(l.startswith(w) for l in lines_) for w in want_lines), f"exit {rc}: {out[-300:]}")
    shutil.rmtree(c)
shutil.rmtree(_t)

# TR (HG-2026-12-29-T1, conditions T1 to T8 agreed with Seat B): a MIXED PR passes only as exactly one transition approved on main
_NEW_SCALE = "def scale(x, k):\n    if k is None:\n        raise ValueError('k')\n    return x * k\n"
_SC, _TBL, _RUL, _SUM = "pkg/core.py::scale", "data/table.bin", "kit/migration/RULINGS.json", "kit/SLIM_SHA256SUMS.txt"
_usha = lambda text, q: G.enumerate_defs(text.encode())[q][0]
_canon = lambda v: sha(json.dumps(v, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
def _sums(root, keep=lambda p: True):
    rel = sorted(p for p in (os.path.relpath(os.path.join(d, f), root) for top in ("kit", "layer1") for d, _, fs in os.walk(os.path.join(root, top)) for f in fs)
                 if p != _SUM and "__pycache__" not in p and keep(p))
    open(os.path.join(root, _SUM), "w").write("".join(f"{sha(open(os.path.join(root, p), 'rb').read())}  {p}\n" for p in rel))
def _rulings(root, fn):
    p_ = os.path.join(root, _RUL); d_ = json.load(open(p_)); d_ = fn(d_) or d_; open(p_, "w").write(json.dumps(d_))
def _apply(root):                                               # the intended change: one unit, one governed note, one new file
    edit("pkg/core.py", OLD_SCALE, _NEW_SCALE)(root); build(root, {"kit/note.md": "new\n", "layer1/more.py": "more = 1\n"})
def _ruling(ident=_SC, to=None, text="the corrected scale", **more):
    return {"approved_by": "HG", "covers": [], "date": "d", "sha256": sha(text), "text": text, "versions": {ident: to or _usha(CORE.replace(OLD_SCALE, _NEW_SCALE), "scale")}, **more}
def _approval(files, ruling=None, units=None, **more):
    r_ = ruling or _ruling()
    return {"approved_by": "HG", "covers": [], "date": "d", "sha256": sha("approve"), "text": "approve",
            "transition": {"ruling_id": "HG-V", "ruling_sha256": _canon(r_), "units": units or {_SC: {"from": _usha(CORE, "scale"), "to": r_["versions"][_SC]}}, "files": files}, **more}
_plain = lambda a, b, x=False: {"from": None if a is None else sha(a), "to": sha(b), "executable": x}
_FILES = {"pkg/core.py": _plain(CORE, CORE.replace(OLD_SCALE, _NEW_SCALE)), "kit/note.md": _plain("old\n", "new\n"), "layer1/more.py": _plain(None, "more = 1\n")}
def _tr(cand=None, main=None, ruling=None, approve=None, files=None, units=None, resum=True, approvals=None, apply=_apply, late=None, main_late=None):
    """One main with one known defect and one approval, one candidate; both are changed as the case says."""
    r_ = ruling or _ruling()
    def m(t):
        rm(_TBL)(t); build(t, {"kit/note.md": "old\n"})
        if main: main(t)
        a_ = approvals if approvals is not None else {"HG-T": (approve or (lambda a: a))(_approval(files or _FILES, r_, units))}
        _rulings(t, lambda d: {**d, **a_}); _sums(t)
    t, RT, _ = _trusted(break_first=m); _sums(t)               # after the baseline is written
    if main_late: main_late(t)
    try:
        def c_(c):
            apply(c); _rulings(c, lambda d: {**d, "HG-V": r_})
            if cand: cand(c)
            if resum: _sums(c)
            if late: late(c)
        c = _cand(t, c_)
        rc, out = _main(RT, ["--repo", c]); shutil.rmtree(c)
        return rc, out
    finally:
        shutil.rmtree(t)
def _refused(label, want, **k):
    rc, out = _tr(**k)
    check(f"TR refused: {label}", rc == 1 and f"NOT A TRANSITION: " in out and any(want in l for l in out.splitlines() if l.startswith("NOT A TRANSITION")) and "RATCHET: FAIL — governing inputs changed" in out,
          f"exit {rc}: " + " | ".join(l for l in out.splitlines() if l.startswith(("NOT A", "RATCHET")))[-420:])
_rc, _out = _tr()
check("TR the approved transition passes, 1 → 1 defect, itemised", _rc == 0 and "RATCHET: PASS — TRANSITION HG-T" in _out and "defects 1 → 1, the same identities" in _out
      and "MODE: MIXED" in _out and all(x in _out for x in ("unit pkg/core.py::scale", "file kit/note.md", "file layer1/more.py: absent", f"file kit/note.md: {sha('old' + chr(10))[:12]} → ", "ruling HG-V: added", "approval HG-T on main: HG, d")), _out[-600:])
_gone = lambda k: (lambda d: {a: b for a, b in d.items() if a != k})
_exec = lambda p: (lambda c: os.chmod(os.path.join(c, p), 0o755))
def _sym(p):
    return lambda c: (os.rename(os.path.join(c, p), os.path.join(c, "x.real")), os.symlink(os.path.join(c, "x.real"), os.path.join(c, p)))
def _line(fn):
    def f(c):
        p_ = os.path.join(c, _SUM); t_ = open(p_).read(); open(p_, "w").write(fn(t_))
    return f
for _p, _t_ in (("kit/migration/gate_ratchet.py", "# x\n"), ("kit/migration/GATE_BASELINE.json", "{}"), ("kit/migration/EXCLUSIONS.json", "[ ]\n"),
                (".github/workflows/w.yml", "x: 1\n"), ("requirements.txt", "x\n")):
    _refused(f"T1 {_p} changes too", "T1 governing files", cand=write(_p, _t_))
_refused("T1 no ruling comes with it, only another governing file", "T1 governing files", cand=seq(lambda c: _rulings(c, _gone("HG-V")), write("requirements.txt", "x\n")))
_refused("T1 RULINGS.json made executable", "T1 kit/migration/RULINGS.json", cand=_exec(_RUL))
_refused("T1 RULINGS.json is a link", "T1 kit/migration/RULINGS.json", late=_sym(_RUL))
_refused("T1 the checksum file is a link", "T1 kit/SLIM_SHA256SUMS.txt", late=_sym(_SUM))
_refused("T1 the checksum file is gone", "T1 kit/SLIM_SHA256SUMS.txt", late=rm(_SUM))
_refused("T1 main itself has no checksum file", "T1 kit/SLIM_SHA256SUMS.txt", main_late=rm(_SUM))
_refused("T1 on main and in the candidate the checksum file is a link", "T1 kit/SLIM_SHA256SUMS.txt", main_late=_sym(_SUM), late=lambda c: (os.remove(os.path.join(c, _SUM)), os.symlink("elsewhere", os.path.join(c, _SUM))), resum=False)
_refused("T2 the rulings file is a number", "T2 RULINGS.json is not", late=write(_RUL, "3"))
_refused("T2 main holds no approval", "holds no approved transition", approvals={})
_refused("T2 the candidate brings its own approval", "holds no approved transition", approvals={}, cand=lambda c: _rulings(c, lambda d: {**d, "HG-T": _approval(_FILES)}))
_refused("T2 two approvals for one ruling", "named by 2 approvals", approvals={"HG-T": _approval(_FILES), "HG-U": _approval(_FILES)})
_refused("T2 the approval names another ruling", "named by 0 approvals", approve=lambda a: {**a, "transition": {**a["transition"], "ruling_id": "HG-W"}})
_refused("T2 a second ruling comes along", "T2 RULINGS.json is not", cand=lambda c: _rulings(c, lambda d: {**d, "HG-Z": {"covers": []}}))
_refused("T2 a ruling on main is changed", "T2 RULINGS.json is not", cand=lambda c: _rulings(c, lambda d: {**d, "HG-T": {}}))
_refused("T2 a ruling on main is dropped", "T2 RULINGS.json is not", cand=lambda c: _rulings(c, _gone("HG-T")))
_refused("T2 the ruling is not the approved one", "T2 ruling HG-V is not the approved", cand=lambda c: _rulings(c, lambda d: {**d, "HG-V": _ruling(text="other")}))
for _l, _r in (("covers", _ruling(covers=[_TBL + "::<artifact>"])), ("keep_paths", _ruling(keep_paths={})), ("placements", _ruling(placements={})), ("break_repoints", _ruling(break_repoints=[])),
               ("a transition of its own", _ruling(transition={})), ("a wrong hash of its text", _ruling(sha256="0" * 64)), ("a text that is no text", {**_ruling(), "text": 3})):
    _refused(f"T2 the approved ruling carries {_l}", "must carry the approved versions", ruling=_r)
_refused("T2 the ruling and the approval name different versions", "must carry the approved versions", units={_SC: {"from": _usha(CORE, "scale"), "to": "d" * 64}})
for _l, _f in (("a field too many", lambda a: {**a, "x": 1}), ("no text", lambda a: {**a, "text": " ", "sha256": sha(" ")}), ("a wrong hash of its text", lambda a: {**a, "sha256": "0" * 64}),
               ("covers", lambda a: {**a, "covers": ["x"]}), ("a null transition", lambda a: {**a, "transition": None}),
               ("no units", lambda a: {**a, "transition": {**a["transition"], "units": {}}}), ("no files", lambda a: {**a, "transition": {**a["transition"], "files": {}}}),
               ("a transition field missing", lambda a: {**a, "transition": _gone("files")(a["transition"])}), ("a blank ruling_id", lambda a: {**a, "transition": {**a["transition"], "ruling_id": ""}}),
               ("a short hash", lambda a: {**a, "transition": {**a["transition"], "ruling_sha256": "ab"}}),
               ("a unit that does not change", lambda a: {**a, "transition": {**a["transition"], "units": {_SC: {"from": "a" * 64, "to": "a" * 64}}}}),
               ("a file without a mode", lambda a: {**a, "transition": {**a["transition"], "files": {"kit/note.md": {"from": None, "to": "a" * 64}}}}),
               ("a number for approved_by", lambda a: {**a, "approved_by": 3}), ("a number for ruling_id", lambda a: {**a, "transition": {**a["transition"], "ruling_id": 3}}),
               *((f"{_n} = {json.dumps(_v)[:50]}", lambda a, _n=_n, _v=_v: {**a, "transition": {**a["transition"], _n: _v}}) for _n, _v in (
                   ("units", ["x"]), ("files", ["x"]), ("units", {_SC: 3}), ("files", {"kit/note.md": 3}), ("units", {_SC: {"from": "a" * 64, "to": "b" * 64, "x": 1}}),
                   ("units", {_SC: {"from": "a", "to": "b" * 64}}), ("units", {_SC: {"from": "a" * 64, "to": "b"}}), ("files", {"kit/note.md": {"from": 3, "to": "a" * 64, "executable": False}}),
                   ("files", {"kit/note.md": {"from": "a" * 64, "to": "a" * 64, "executable": False}}), ("files", {"kit/note.md": {"from": None, "to": "a" * 64, "executable": "no"}}))),
               ("a file that is deleted", lambda a: {**a, "transition": {**a["transition"], "files": {**_FILES, "kit/note.md": {"from": sha("old\n"), "to": None, "executable": False}}}})):
    _refused(f"T2 the approval has {_l}", "an approval on main is malformed", approve=_f)
_refused("T3 the unit is a defect on main", "is a defect on main", main=edit("pkg/core.py", OLD_SCALE, OLD_SCALE.replace("x * k", "k * x")), apply=lambda c: build(c, {"pkg/core.py": CORE.replace(OLD_SCALE, _NEW_SCALE), "kit/note.md": "new\n", "layer1/more.py": "more = 1\n"}))
_refused("T3 the unit already has a ruling on main", "already has a version ruling", main=lambda t: _rulings(t, lambda d: {**d, "HG-O": {"versions": {_SC: _usha(CORE, "scale")}}}))
_refused("T3 the from-version is not main's", "not the approved from-version", units={_SC: {"from": "e" * 64, "to": _usha(CORE.replace(OLD_SCALE, _NEW_SCALE), "scale")}})
_un = _ruling(ident="nope.py::f"); _un["versions"][_SC] = "f" * 64
_refused("T3 a unit nobody requires", "T3 nope.py::f is not a requirement", ruling=_un, units={i: {"from": "a" * 64, "to": b} for i, b in _un["versions"].items()})
_refused("T3 the unit is excluded on main", "is not a requirement that main judges", main=write("kit/migration/EXCLUSIONS.json", json.dumps([{"identity": _SC}])))
_refused("T4 the correction is missing", "T4 pkg/core.py::scale", apply=lambda c: build(c, {"kit/note.md": "new\n", "layer1/more.py": "more = 1\n"}))
_refused("T5 ...and by main's own rulings nothing moved", "T5 by main's rulings", apply=lambda c: build(c, {"kit/note.md": "new\n", "layer1/more.py": "more = 1\n"}))
_refused("T4 a second placed copy keeps the old version", "T4 pkg/core.py::scale", main=lambda t: build(t, {"layer1/pkg/core.py": CORE}))
_refused("T5 one more file", "T5 the changed files are not the approved", cand=write("layer1/extra.py", "e = 1\n"))
_refused("T5 an approved file does not change", "T5 the changed files are not the approved", cand=write("kit/note.md", "old\n"))
_refused("T5 an approved file has other content", "T5 kit/note.md: not the approved to-version", cand=write("kit/note.md", "newer\n"))
_refused("T5 an approved file is made executable", "T5 layer1/more.py: not the approved to-version", cand=_exec("layer1/more.py"))
_refused("T5 an approved file is a link", "T5 kit/note.md: not the approved to-version", late=_sym("kit/note.md"))
_refused("T5 main moved: the file is no longer the approved from-version", "T5 kit/note.md: main does not hold", main=write("kit/note.md", "moved on\n"))
_refused("T5 main no longer has the file", "T5 kit/note.md: main does not hold", main=rm("kit/note.md"))
_refused("T5 a file approved as new stands on main", "T5 layer1/more.py: main does not hold", main=write("layer1/more.py", "more = 0\n"))
_refused("T5 a checksum line of another file changes", "T5 kit/SLIM", resum=True, late=_line(lambda t: t.replace(t.splitlines()[0], "0" * 64 + t.splitlines()[0][64:])))
_refused("T5 a checksum line of another file is dropped", "T5 kit/SLIM", late=_line(lambda t: "".join(t.splitlines(True)[1:])))
_refused("T5 a checksum line is left out", "T5 kit/SLIM", late=_line(lambda t: "".join(l for l in t.splitlines(True) if "layer1/more.py" not in l)))
_refused("T5 the checksums are not updated", "T5 kit/SLIM", resum=False)
_two = CORE.replace(OLD_SCALE, _NEW_SCALE).replace("return a + b", "return b + a")
check("TR fixture: the second unit really changes", _two != CORE.replace(OLD_SCALE, _NEW_SCALE))
_refused("T5, T6 the approved file changes a second unit that the ruling does not name", "T6 the failing set is not identical", cand=write("pkg/core.py", _two), files={**_FILES, "pkg/core.py": _plain(CORE, _two)})
_refused("T5 ...and the difference by main's own rulings is named", "T5 by main's rulings", cand=write("pkg/core.py", _two), files={**_FILES, "pkg/core.py": _plain(CORE, _two)})
_refused("T6 another defect is fixed in passing", "T6 the failing set is not identical", cand=write(_TBL, FILES[_TBL]), files={**_FILES, _TBL: _plain(None, FILES[_TBL])})
_refused("T6 another defect changes its evidence", "T6 the failing set is not identical", cand=write(_TBL, "wrong\n"), files={**_FILES, _TBL: _plain(None, "wrong\n")})
_refused("T5 ...and by main's own rulings that is a difference too", "T5 by main's rulings", cand=write(_TBL, "wrong\n"), files={**_FILES, _TBL: _plain(None, "wrong\n")})
_px, _pn = "kit/layer1/packages/P/x.txt", "kit/layer1/packages/P/n.txt"      # x.txt is required, n.txt only belongs to the package
_pi = json.dumps({"schema": G.PACKAGES_SCHEMA, "root": G.PACKAGE_ROOT, "central_commit": "c" * 40, "ruling": "HG-2026-12-25-P1", "packages": [
    {"name": "P", "location": "o.zip!P.zip", "zip_sha256": "a" * 64, "members": [{"path": q, "sha256": sha(b), "size": 2, "executable": False} for q, b in (("n.txt", "n\n"), ("x.txt", "x\n"))]}]})
def _pm(note):
    row = {"identity": "x.txt::<artifact>", "path": "x.txt", "qualname": "<artifact>", "kind": "artifact", "owner": "fixture", "body_sha256": sha("x\n"),
           "artifact": True, "executable": False, "superseded_sha256": [], "central_location": "o.zip!P.zip!x.txt"}
    return lambda t: (build(t, {"kit/migration/PACKAGES.json": _pi, _px: "x\n", _pn: note}),
                      jedit("kit/migration/REQUIRED_CENTRAL_488bbf9.json", lambda d: {"required": d["required"] + [row]})(t))
_rc, _out = _tr(main=_pm("n\n"))
check("TR a complete package on main does not stand in the way", _rc == 0 and "TRANSITION HG-T" in _out, _out[-300:])
_refused("T6 a package file changes, although approved", "T6 the failing set is not identical", main=_pm("n\n"), cand=write(_pn, "m\n"), files={**_FILES, _pn: _plain("n\n", "m\n")})
_refused("T7 a package folder is incomplete on main already", "T7 a package folder is not complete", main=_pm("m\n"))
_bl = '"""break list"""\nV = []\nS = []\n'
_refused("T7 the break list is cut, although approved", "T7 break list", main=_breaks(), cand=write("kit/deploy/inversions/mutations.py", _bl), files={**_FILES, "kit/deploy/inversions/mutations.py": _plain('"""break list"""\n' + _BL, _bl)})
_refused("T7 a package folder without a FIRE entry, although approved", "T7 FIRE record", cand=write("kit/layer1/packages/P/x.txt", "x\n"), files={**_FILES, "kit/layer1/packages/P/x.txt": _plain(None, "x\n")})
_refused("T7 a flat placement removed", "T7 a flat placement", cand=rm("contracts/meter.schema.json"))
_refused("T8 the rulings file is not JSON", "could not be judged", late=write(_RUL, "{not json"))
_refused("T8 the ruling is no object", "T2 ruling HG-V", cand=lambda c: _rulings(c, lambda d: {**d, "HG-V": 3}))
def _used(t):                                                   # main after the merge: the same approval is spent
    _apply(t); _rulings(t, lambda d: {**d, "HG-V": _ruling()})
_refused("T8 the approval is used a second time", "T2 RULINGS.json is not", main=_used, cand=write("layer1/again.py", "a = 1\n") , apply=lambda c: _rulings(c, lambda d: {**d, "HG-Q": 1, "HG-R": 2}))
_t, _RT, _rc = _trusted()
c = _cand(_t, write(_RUL, json.dumps({"HG-T": _approval(_FILES), "HG-B": {**_approval(_FILES), "sha256": "0" * 64}})))
_rc, _out = _main(_RT, ["--repo", c])
check("TR an approval alone is a RULING PR; every unit and file is listed, and a malformed one is named", _rc == 0 and "MODE: RULING" in _out and "transition approval: complete" in _out
      and f"unit {_SC}: " in _out and "file layer1/more.py: None → " in _out and "HG-B: approved_by, date and text must be text" in _out, _out[-900:])
shutil.rmtree(c); shutil.rmtree(_t)

# R8-02 (Human Gate requirement): while defects remain, every PR must lower the count
_t, _RT, _rc = _trusted(break_first=rm("data/table.bin"))
c = _cand(_t)
rc, out = _main(_RT, ["--repo", c])
check("R8-02 no change while defects remain FAILS (no migration progress)", rc == 1 and "no migration progress" in out, f"exit {rc}")
shutil.rmtree(c)
# R9-01 Human Gate ruling D1 (2026-12-22): MAINTENANCE — no placement path changed, gate result identical
c = _cand(_t, write("layer1/new_tool.py", "def zz():\n    return 1\n"))
rc, out = _main(_RT, ["--repo", c])
check("R9-01 a change outside every placement path with an identical result passes as MAINTENANCE",
      rc == 0 and "RATCHET: PASS — MAINTENANCE" in out, f"exit {rc}: {out[-200:]}")
shutil.rmtree(c)
c = _cand(_t, write("docs/notes.md", "maintenance\n"))
rc, out = _main(_RT, ["--repo", c])
check("R9-01 a docs-only change passes as MAINTENANCE", rc == 0 and "MAINTENANCE" in out, f"exit {rc}")
shutil.rmtree(c)
c = _cand(_t, write("layer1/data/table.bin", "wrong bytes\n"))
rc, out = _main(_RT, ["--repo", c])
check("R9-01 a file written where a required unit is placed is NOT maintenance (FAIL)",
      rc == 1 and "not maintenance:" in out and "where required units are placed" in out and "no migration progress" in out,
      f"exit {rc}: {out[-300:]}")
shutil.rmtree(c)
c = _cand(_t, write("archive/data/table.bin", FILES["data/table.bin"]))
rc, out = _main(_RT, ["--repo", c])
check("R9-01 a non-placement change that alters the gate result is NOT maintenance (FAIL)",
      rc == 1 and "the gate result differs from current main" in out, f"exit {rc}: {out[-300:]}")
shutil.rmtree(c)
_req9 = {"required": [{"path": "a.py"}, {"path": "d/x.json"}]}
_R = ("layer1/", "kit/layer1/", "")
check("R9-01 placement_paths = every required path under every root",
      _RT.placement_paths(_req9, _R) == {"layer1/a.py", "kit/layer1/a.py", "a.py", "layer1/d/x.json", "kit/layer1/d/x.json", "d/x.json"})
st = {"i": {"class": "F4", "evidence": []}}
check("R9-01 maintenance(): empty change set -> not maintenance", _RT.maintenance([], _req9, st, st, _R)[0] is False)
check("R9-01 maintenance(): kit/layer1 placement hit -> not maintenance", _RT.maintenance(["kit/layer1/a.py"], _req9, st, st, _R)[0] is False)
check("R9-01 maintenance(): evidence change alone -> not maintenance",
      _RT.maintenance(["docs/z.md"], _req9, st, {"i": {"class": "F4", "evidence": ["x"]}}, _R)[0] is False)
check("R9-01 maintenance(): an identity newly failing -> not maintenance",
      _RT.maintenance(["docs/z.md"], _req9, st, {**st, "j": {"class": "F4", "evidence": []}}, _R)[0] is False)
check("R9-01 maintenance(): outside placements, identical -> maintenance", _RT.maintenance(["docs/z.md"], _req9, st, st, _R)[0] is True)

# R8-03 (Sourcery, CONFIRMED): a ruling PR carries its own SLIM checksum lines and is still a RULING PR
SUMS_REL = "kit/SLIM_SHA256SUMS.txt"
def _sums(lines):
    return write(SUMS_REL, "".join(l + "\n" for l in lines))
L_RUL = "0" * 64 + "  kit/migration/RULINGS.json"
L_OTHER = "1" * 64 + "  layer1/other.py"
_sums([L_RUL, L_OTHER])(_t)
c = _cand(_t, seq(write("kit/migration/RULINGS.json", '{"HG-9": {"covers": []}}\n'), _sums(["2" * 64 + "  kit/migration/RULINGS.json", L_OTHER])))
rc, out = _main(_RT, ["--repo", c])
check("R8-03 ruling + its SLIM sums line -> RULING (exit 0)", rc == 0 and "MODE: RULING" in out, f"exit {rc}")
shutil.rmtree(c)
c = _cand(_t, seq(write("kit/migration/RULINGS.json", '{"HG-9": {"covers": []}}\n'), _sums(["2" * 64 + "  kit/migration/RULINGS.json", "3" * 64 + "  layer1/other.py"])))
rc, out = _main(_RT, ["--repo", c])
check("R8-03 ruling + a sums line for a NON-governing file -> MIXED", rc == 1 and "MIXED" in out, f"exit {rc}")
shutil.rmtree(c)
c = _cand(_t, _sums([L_RUL, "3" * 64 + "  layer1/other.py"]))
rc, out = _main(_RT, ["--repo", c])
check("R8-03 sums change alone for a non-governing file is NORMAL (judged by the gate)", "MODE: NORMAL" in out, out[:80])
shutil.rmtree(c)
c = _cand(_t, _sums(["9" * 64 + "  kit/migration/RULINGS.json", L_OTHER]))
rc, out = _main(_RT, ["--repo", c])
check("R8-03 a governing sums line changed alone is a RULING PR (listed for the Human Gate)", rc == 0 and "MODE: RULING" in out, f"exit {rc}")
shutil.rmtree(c); shutil.rmtree(_t)

# R8-04 (Sourcery, CONFIRMED): special files in the candidate cannot hang or kill the trusted job
_t, _RT, _rc = _trusted()
for label, mk in (("symlink to /dev/zero", lambda c: os.symlink("/dev/zero", os.path.join(c, "layer1/zero.py"))),
                  ("symlink to /dev/zero as a scanned text file", lambda c: os.symlink("/dev/zero", os.path.join(c, "Makefile.txt"))),
                  ("FIFO", lambda c: os.mkfifo(os.path.join(c, "layer1/pipe.py"))),
                  ("symlink placed over a required file", lambda c: (os.remove(os.path.join(c, "pkg/core.py")),
                                                                    os.symlink("/dev/zero", os.path.join(c, "pkg/core.py"))))):
    c = _cand(_t); os.makedirs(os.path.join(c, "layer1"), exist_ok=True); mk(c)
    try:
        _alarm(60)
        rc, out = _main(_RT, ["--repo", c])
        _signal.alarm(0)
        check(f"R8-04 {label}: ratchet completes with a verdict (exit 0/1, no hang)", rc in (0, 1) and "RATCHET:" in out, f"exit {rc}")
    except TimeoutError:
        check(f"R8-04 {label}: ratchet completes with a verdict (exit 0/1, no hang)", False, "hung > 60 s")
    shutil.rmtree(c)
c = _cand(_t, lambda c: (os.remove(os.path.join(c, "pkg/core.py")), os.symlink("/dev/zero", os.path.join(c, "pkg/core.py"))))
rc, out = _main(_RT, ["--repo", c])
check("R8-04 a required file replaced by a symlink FAILS (not counted as placed)", rc == 1 and "RATCHET: FAIL" in out, f"exit {rc}")
shutil.rmtree(c); shutil.rmtree(_t)
big = tempfile.mkdtemp(); p_ = os.path.join(big, "x.bin")
with open(p_, "wb") as fh:
    fh.truncate(G.MAX_UNIT_BYTES + 1)
check("R8-04 a file over the size bound is not read whole", G.read_bounded(p_, G.MAX_UNIT_BYTES) is None)
check("R8-04 a file at the bound is read", G.read_bounded(p_, G.MAX_UNIT_BYTES + 1) is not None)
shutil.rmtree(big)
_probe2 = ("import resource, sys; resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30)); sys.path.insert(0, sys.argv[1]);"
           "import migration_gate as G; G.MAX_UNIT_BYTES = 4 << 30; open(sys.argv[2], 'w').write('x = 1\\n');"
           "print(G.read_bounded(sys.argv[2], G.MAX_UNIT_BYTES) == b'x = 1\\n')")
_tf = tempfile.mktemp(suffix=".py")
r_ = subprocess.run([sys.executable, "-I", "-B", "-c", _probe2, HERE, _tf], capture_output=True, text=True, timeout=60)
check("R8-04 a bound far above available memory does not reserve memory for a small file (1 GB cap, 4 GB bound)",
      r_.stdout.strip() == "True", (r_.stdout + r_.stderr)[-160:])
os.path.exists(_tf) and os.remove(_tf)
lk = tempfile.mkdtemp(); os.symlink("/dev/zero", os.path.join(lk, "z.py"))
_probe = ("import resource, sys; resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30)); sys.path.insert(0, sys.argv[1]);"
          "import migration_gate as G; print(G.units(sys.argv[2]) == ({}, b''))")
try:
    r_ = subprocess.run([sys.executable, "-I", "-B", "-c", _probe, HERE, os.path.join(lk, "z.py")], capture_output=True, text=True, timeout=30)
    check("R8-04 units() of a symlink to /dev/zero returns nothing, at once (2 GB cap, 30 s)", r_.stdout.strip() == "True",
          (r_.stdout + r_.stderr)[-160:])
except subprocess.TimeoutExpired:
    check("R8-04 units() of a symlink to /dev/zero returns nothing, at once (2 GB cap, 30 s)", False, "timed out")
shutil.rmtree(lk)
_t, _RT, _rc = _trusted()
c = _cand(_t, lambda c: os.symlink("does/not/exist", os.path.join(c, "dangling.py")))
_RT.TRUSTED_ROOT, _keep = _t, _RT.TRUSTED_ROOT
try:
    ok_ = "dangling.py" in _RT.changed_files(c)
except OSError as e:
    ok_ = False
check("R8-04 a dangling symlink in the candidate is a change, not a crash", ok_)
_RT.TRUSTED_ROOT = _keep
rc, out = _main(_RT, ["--repo", c])
check("R8-04 ...and the ratchet still gives a verdict", rc in (0, 1) and "RATCHET:" in out, f"exit {rc}")
shutil.rmtree(c)
c = _cand(_t, lambda c: (os.remove(os.path.join(c, "pkg/core.py")), os.symlink("does/not/exist", os.path.join(c, "pkg/core.py"))))
_RT.TRUSTED_ROOT, _keep = _t, _RT.TRUSTED_ROOT
try:
    ok_ = "pkg/core.py" in _RT.changed_files(c)
except OSError:
    ok_ = False
_RT.TRUSTED_ROOT = _keep
check("R8-04 a tracked file replaced by a dangling symlink is a change, not a crash (identity never follows links)", ok_)
rc, out = _main(_RT, ["--repo", c])
check("R8-04 ...and that PR FAILS with a verdict", rc == 1 and "RATCHET: FAIL" in out, f"exit {rc}")
shutil.rmtree(c); shutil.rmtree(_t)
_t, _RT, _rc = _trusted()
c = _cand(_t); os.makedirs(os.path.join(c, "kit/same")); shutil.copy(os.path.join(c, "pkg/core.py"), os.path.join(c, "kit/same/core.py"))
os.remove(os.path.join(c, "pkg/core.py")); os.symlink(os.path.join(c, "kit/same/core.py"), os.path.join(c, "pkg/core.py"))
_RT.TRUSTED_ROOT, _keep = _t, _RT.TRUSTED_ROOT
check("R8-04 a file replaced by a symlink to identical bytes is a CHANGE (link identity, not target bytes)",
      "pkg/core.py" in _RT.changed_files(c), str(_RT.changed_files(c)))
_RT.TRUSTED_ROOT = _keep
shutil.rmtree(c); shutil.rmtree(_t)

# R8-05: conflicting version rulings and malformed inputs are refused, never decided by order
_req = [{"identity": "pkg/core.py::scale", "path": "pkg/core.py", "qualname": "scale", "kind": "def", "owner": "o",
         "artifact": False, "body_sha256": "", "versions": 2, "central_location": "x", "superseded_sha256": []}]
_req = [{**r, **{k: r.get(k) for k in G.REQ_KEYS}} for r in _req]
for label, rul, exc in (("conflicting version rulings", {"HG-1": {"versions": {"a::b": "1" * 64}}, "HG-2": {"versions": {"a::b": "2" * 64}}}, []),
                        ("rulings not an object", [1], []), ("versions not an object", {"HG-1": {"versions": [1]}}, []),
                        ("exclusions not a list", {}, {"a": 1}), ("exclusion without a string identity", {}, [{"identity": 3}])):
    try:
        _e = tempfile.mkdtemp(); G.gate(_req, exc, rul, _e); ok = False
    except ValueError:
        ok = True
    except Exception as e:
        ok = False
    check(f"R8-05 {label} -> ValueError (INVALID INPUT, exit 2)", ok)
try:
    G.gate([{**_req[0]}], [], {"HG-1": {"versions": {"a::b": "1" * 64}}, "HG-2": {"versions": {"a::b": "1" * 64}}}, tempfile.mkdtemp())
    check("R8-05 two rulings that agree are accepted", True)
except Exception as e:
    check("R8-05 two rulings that agree are accepted", False, repr(e))
try:
    G.validate_required([{**_req[0], "identity": 7}]); ok = False
except ValueError:
    ok = True
check("R8-05 non-string identity in the required set -> ValueError", ok)

# R8-06 (Sourcery, CONFIRMED): canonical() keeps dotfiles; only a literal ./ prefix is stripped
for raw, want in ((".github/workflows/v.yml", ".github/workflows/v.yml"), (".gitignore", ".gitignore"),
                  ("./a.py", "a.py"), ("././.gitignore", ".gitignore"), ("source/.github/x.yml", ".github/x.yml"),
                  ("..hidden", "..hidden"), (".\\win\\p.py", "win/p.py")):
    check(f"R8-06 canonical({raw!r}) == {want!r}", REG.canonical(raw) == want, REG.canonical(raw))

# R8-07: ./ command paths name the same file
_t = tempfile.mkdtemp(); build(_t, {"tools/run.sh": "echo hi\n", "Makefile": "check:\n\t./tools/run.sh\n"})
os.chmod(os.path.join(_t, "tools/run.sh"), 0o755)
ix_ = G.scan_zero(_t)
check("R8-07 './tools/run.sh' in a command connects tools/run.sh", "Makefile" in ix_["exec"].get("tools/run.sh", set()))
build(_t, {"call.py": "import subprocess\nsubprocess.run(['./tools/run.sh'])\n"})
ix_ = G.scan_zero(_t)
check("R8-07 Python subprocess.run(['./tools/run.sh']) connects tools/run.sh", "call.py" in ix_["exec"].get("tools/run.sh", set()),
      str({k: v for k, v in ix_["exec"].items() if "run.sh" in k}))
shutil.rmtree(_t)

# R8-08..10: register — per-occurrence mode, superseded unparsed versions, shallow clone refused
_g = tempfile.mkdtemp(); _out = tempfile.mkdtemp()
try:
    gitrun(_g, "init", "-q", "-b", "main")
    build(_g, {"fix.py": "def (:\n", "onlybroken.py": "def (:\n", "flip.sh": "echo flip\n", "keep.sh": "echo keep\n",
               "flop.sh": "echo flop\n"})
    os.chmod(os.path.join(_g, "flip.sh"), 0o755); os.chmod(os.path.join(_g, "keep.sh"), 0o755)
    os.chmod(os.path.join(_g, "flop.sh"), 0o644)                    # build() makes .sh files 755; flop starts 644
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "broken first", date="2026-02-01T00:00:00")
    build(_g, {"fix.py": "def fixed():\n    return 1\n"}); os.chmod(os.path.join(_g, "flip.sh"), 0o644)
    os.chmod(os.path.join(_g, "flop.sh"), 0o755)
    gitrun(_g, "add", "-A"); gitrun(_g, "commit", "-qm", "fixed; flip loses its bit", date="2026-02-02T00:00:00")
    csvp = os.path.join(_out, "files.csv"); open(csvp, "w").write("path,stage\n")
    with contextlib.redirect_stdout(io.StringIO()):
        REG.main(_g, csvp, _out)
    reg = {r["identity"]: r for r in json.load(open(os.path.join(_out, "REQUIRED_CENTRAL_488bbf9.json")))["required"]}
    rep_r = json.load(open(os.path.join(_out, "REGISTER_REPORT_488bbf9.json")))
    _modes = sorted({l.split()[0] + " " + l.split("\t")[1] for c_ in gitrun(_g, "rev-list", "--all").split()
                     for l in gitrun(_g, "ls-tree", "-r", c_).splitlines() if l.endswith(("flip.sh", "flop.sh"))})
    check("R8-08 fixture really holds both modes for flip.sh and flop.sh", _modes ==
          ["100644 flip.sh", "100644 flop.sh", "100755 flip.sh", "100755 flop.sh"], str(_modes))
    check("R8-08 same blob 100755 then 100644: mode per occurrence -> not required executable",
          reg.get("flip.sh::<script>", {}).get("executable") is False, str(reg.get("flip.sh::<script>")))
    check("R8-08 same blob 100644 then 100755: not required executable either (order does not decide)",
          reg.get("flop.sh::<script>", {}).get("executable") is False, str(reg.get("flop.sh::<script>")))
    check("R8-08 a blob 100755 in every commit stays executable", reg.get("keep.sh::<script>", {}).get("executable") is True)
    check("R8-09 a broken historical version of a file that later parses is NOT a required unit",
          "fix.py::<unparsed module>" not in reg and "fix.py::fixed" in reg)
    check("R8-09 ...it is listed in the report", [r["path"] for r in rep_r["superseded_unparsed_versions"]] == ["fix.py"]
          and rep_r["summary"]["superseded_unparsed_versions"] == 1)
    check("R8-09 a file that never parses is still required as a file", reg.get("onlybroken.py::<unparsed module>", {}).get("artifact") is True)
    check("R8-10 no temporary output files are left behind", sorted(os.listdir(_out)) ==
          ["REGISTER_REPORT_488bbf9.json", "REQUIRED_CENTRAL_488bbf9.json", "files.csv"], str(sorted(os.listdir(_out))))
    sh = tempfile.mkdtemp(); shutil.rmtree(sh)
    subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + _g, sh], check=True, capture_output=True)
    o2 = tempfile.mkdtemp()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            REG.main(sh, csvp, o2)
        ok = False
    except SystemExit as e:
        ok = "shallow" in str(e)
    check("R8-10 a shallow clone is refused", ok)
    check("R8-10 ...and writes nothing", os.listdir(o2) == [])
    shutil.rmtree(sh); shutil.rmtree(o2)
finally:
    shutil.rmtree(_g); shutil.rmtree(_out)

# ---------------------------------------------------------------- PR-12: package placement (HG-2026-12-25-P1)
_PK_MOD = "def f(x):\n    return x + 1\n\n\nprint(f(1))\n"
_PK = {"source/mod.py": _PK_MOD, "data.json": '{"a": 1}\n', "README.md": "pkg A\n", "nested/inner.zip": b"PK\x05\x06" + b"\0" * 18,
       "tools/run.sh": "#!/bin/sh\necho run\n"}         # build() makes .sh files 0755; the index says executable
_PK_LOC = "outer.zip!dir/Pkg_A.zip"
_PKB = {"other.txt": "pkg B\n"}
_PKB_LOC = "outer.zip!Pkg_B.zip"


def _pk_bytes(v):
    return v.encode() if isinstance(v, str) else v


def _pk_index(extra=None, pkg_b=True):
    pk = [{"name": "Pkg_A", "location": _PK_LOC, "zip_sha256": "a" * 64,
           "members": sorted([{"path": p, "sha256": sha(_pk_bytes(b)), "size": len(_pk_bytes(b)), "executable": p.endswith(".sh")}
                            for p, b in _PK.items()],
                             key=lambda m: m["path"])}]
    if pkg_b:
        pk.append({"name": "Pkg_B", "location": _PKB_LOC, "zip_sha256": "b" * 64,
                   "members": [{"path": p, "sha256": sha(_pk_bytes(b)), "size": len(_pk_bytes(b)), "executable": False}
                               for p, b in _PKB.items()]})
    d = {"schema": G.PACKAGES_SCHEMA, "root": G.PACKAGE_ROOT, "central_commit": "c" * 40, "ruling": "HG-2026-12-25-P1",
         "packages": pk}
    if extra:
        extra(d)
    return d


def _pk_req():
    u = G.enumerate_defs(_PK_MOD.encode())
    base = {"owner": "fixture", "superseded_sha256": [], "executable": False}
    req = [{**base, "identity": "mod.py::f", "path": "mod.py", "qualname": "f", "kind": "def", "artifact": False,
            "body_sha256": u["f"][0], "central_location": _PK_LOC + "!source/mod.py"},
           {**base, "identity": "mod.py::<module>", "path": "mod.py", "qualname": "<module>", "kind": "module",
            "artifact": False, "body_sha256": u["<module>"][0], "central_location": _PK_LOC + "!source/mod.py"},
           {**base, "identity": "data.json::<artifact>", "path": "data.json", "qualname": "<artifact>", "kind": "artifact",
            "artifact": True, "body_sha256": sha(_PK["data.json"]), "central_location": _PK_LOC + "!data.json"},
           {**base, "identity": "other.txt::<artifact>", "path": "other.txt", "qualname": "<artifact>", "kind": "artifact",
            "artifact": True, "body_sha256": sha(_PKB["other.txt"]), "central_location": _PKB_LOC + "!other.txt"}]
    return req


def _pk_place(root, name="Pkg_A", files=None):
    build(root, {G.PACKAGE_ROOT + name + "/" + p: b for p, b in (files or _PK).items()})


def _pk_gate(mutate=None, index=None, req=None, rulings=None, place=True):
    root = tempfile.mkdtemp()
    try:
        if place:
            _pk_place(root)
        if mutate:
            mutate(root)
        return G.gate(req or _pk_req(), [], rulings or {}, root, _pk_index() if index is None else index)
    finally:
        shutil.rmtree(root)


def _pk_classes(rep):
    return {f["identity"]: G.CLASSES.index(f["class"]) + 1 for f in rep["failures"]}


_rep = _pk_gate()
_c = _pk_classes(_rep)
check("P1 a complete, exact package satisfies its units from its own folder (module and artifact pass)",
      "mod.py::<module>" not in _c and "data.json::<artifact>" not in _c and _c.get("mod.py::f") in (None, 7)
      and _rep["packages"] == {"index": True, "present": ["Pkg_A"], "failures": []}, str(_c))
check("P1 ...a unit of a package not present stays failing (F4)", _c.get("other.txt::<artifact>") == 4, str(_c))
_rep = _pk_gate(place=False)
check("P1 ...the same tree without the package: its units are absent (F2/F4) and no package problem",
      _pk_classes(_rep).get("data.json::<artifact>") == 4 and _pk_classes(_rep).get("mod.py::<module>") == 2
      and _rep["packages"]["failures"] == [])
for label, mut, needle in (
        ("P2 a package folder missing a file", lambda r: os.remove(os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/README.md")), "README.md: missing"),
        ("P3 a package folder with an extra file", lambda r: build(r, {G.PACKAGE_ROOT + "Pkg_A/extra.py": "x = 1\n"}), "extra.py: not a member"),
        ("P4 one changed byte", lambda r: open(os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/README.md"), "wb").write(b"pkg a\n"), "README.md: differs from Central"),
        ("P5 a symlinked file in a package folder",
         lambda r: (os.remove(os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/README.md")),
                    os.symlink("data.json", os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/README.md"))), "README.md: not a regular file"),
        ("P6 a symlinked folder inside a package folder",
         lambda r: os.symlink(os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/nested"), os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/sub")), "Pkg_A/sub: symbolic link"),
        ("P8 an unlisted package folder", lambda r: build(r, {G.PACKAGE_ROOT + "Pkg_Z/a.txt": "z\n"}), "Pkg_Z: not a listed package"),
        ("P9 a file directly under the packages root", lambda r: build(r, {G.PACKAGE_ROOT + "loose.txt": "l\n"}), "loose.txt: not a package folder"),
        ("P11 a member copied into the wrong package's folder",
         lambda r: (_pk_place(r, "Pkg_B", _PKB), build(r, {G.PACKAGE_ROOT + "Pkg_B/data.json": _PK["data.json"]})), "Pkg_B/data.json: not a member")):
    _rep = _pk_gate(mut)
    check(f"{label} fails the gate", _rep["result"] == "FAIL" and any(needle in x for x in _rep["packages"]["failures"]),
          str(_rep["packages"]["failures"])[:160])


def _p7(r):
    real = os.path.join(r, "elsewhere"); shutil.move(os.path.join(r, G.PACKAGE_ROOT.rstrip("/")), real)
    os.symlink(real, os.path.join(r, G.PACKAGE_ROOT.rstrip("/")))


_rep = _pk_gate(lambda r: (os.makedirs(os.path.join(r, "layer1")), os.symlink("../kit", os.path.join(r, "layer1/data.json"))))
check("P31 a link to a folder at a placement path is a placed copy that is not a regular file (F3), never 'no copy'",
      _pk_classes(_rep).get("data.json::<artifact>") == 3, str(_pk_classes(_rep)))
_rep = _pk_gate(_p7)
check("P7 the packages root as a symbolic link fails the gate", _rep["result"] == "FAIL"
      and any("symbolic link" in x for x in _rep["packages"]["failures"]), str(_rep["packages"]["failures"]))
_rep = _pk_gate(lambda r: (_pk_place(r, "Pkg_B", _PKB), build(r, {G.PACKAGE_ROOT + "Pkg_B/data.json": _PK["data.json"]})))
check("P11 ...and the copy in the wrong folder never places the unit's identity for another package",
      _pk_classes(_rep).get("other.txt::<artifact>") is None and _pk_classes(_rep).get("data.json::<artifact>") is None
      and len([h for f in _rep["failures"] for h in f["evidence"] if "Pkg_B/data.json" in h]) == 0)
_root = tempfile.mkdtemp(); _pk_place(_root)
_rep = G.gate(_pk_req(), [], {}, _root, None); shutil.rmtree(_root)
check("P10 a package folder with no package index fails the gate", _rep["result"] == "FAIL"
      and any("no package index" in x for x in _rep["packages"]["failures"]))
for label, idx, req_fn, needle in (
        ("P12 an index entry whose member hash disagrees with the register",
         _pk_index(lambda d: [m.update(sha256="0" * 64) for m in d["packages"][0]["members"] if m["path"] == "data.json"]),
         None, "contradicts the register"),
        ("P13 an index lacking a package the register names", _pk_index(pkg_b=False), None, "lacks the package"),
        ("P14 an index listing a location the register does not name",
         _pk_index(lambda d: d["packages"].append({"name": "Pkg_C", "location": "x.zip", "zip_sha256": "c" * 64,
                                                   "members": [{"path": "a", "sha256": "d" * 64, "size": 1, "executable": False}]})), None,
         "does not name"),
        ("P15 a package name collision", _pk_index(lambda d: d["packages"][1].__setitem__("name", "Pkg_A")), None, "duplicate package name"),
        ("P16 an unsafe member path", _pk_index(lambda d: d["packages"][1]["members"].append(
            {"path": "../escape", "sha256": "e" * 64, "size": 1, "executable": False})), None, "malformed member"),
        ("P16 a member path with a .git segment (qualification B1)", _pk_index(lambda d: d["packages"][1]["members"].append(
            {"path": "x/.git/config", "sha256": "e" * 64, "size": 1, "executable": False})), None, "malformed member"),
        ("P16 a duplicate member path (qualification B2)", _pk_index(lambda d: d["packages"][1]["members"].append(
            dict(d["packages"][1]["members"][0]))), None, "duplicate member"),
        ("P16 a member without its executable flag (qualification X3)", _pk_index(lambda d: d["packages"][1]["members"][0].pop(
            "executable")), None, "malformed member"),
        ("P17 a member path that is also a folder", _pk_index(lambda d: d["packages"][1]["members"].append(
            {"path": "other.txt/x", "sha256": "e" * 64, "size": 1, "executable": False})), None, "also a folder"),
        ("P16 a disallowed package name", _pk_index(lambda d: d["packages"][1].__setitem__("name", "../B")), None, "disallowed name"),
        ("P16 a wrong schema", _pk_index(lambda d: d.__setitem__("schema", "x")), None, "schema")):
    try:
        _pk_gate(index=idx); ok, msg = False, "no error"
    except ValueError as e:
        ok, msg = needle in str(e), str(e)
    check(f"{label} is invalid input", ok, msg[:120])
_rq = _pk_req()
_rep = _pk_gate(rulings={"HG-V": {"versions": {"data.json::<artifact>": sha(_PK["data.json"])}}})
check("P18 a version-ruled identity is not placed by a package copy (flat placement only: F6, found only elsewhere)",
      _pk_classes(_rep).get("data.json::<artifact>") == 6, str(_pk_classes(_rep)))
_rq = _pk_req(); _rq[2]["executable"] = True
_rep = _pk_gate(req=_rq)
check("P19 an executable unit with only a package copy fails (F3: needs an executable flat copy)",
      _pk_classes(_rep).get("data.json::<artifact>") == 3, str(_pk_classes(_rep)))
_rep = _pk_gate(req=_rq, mutate=lambda r: (build(r, {"layer1/data.json": _PK["data.json"]}),
                                           os.chmod(os.path.join(r, "layer1/data.json"), 0o755)))
check("P19 ...with an executable flat copy plus the 0644 package copy it passes",
      _pk_classes(_rep).get("data.json::<artifact>") is None, str(_pk_classes(_rep)))
_rep = _pk_gate(lambda r: build(r, {G.PACKAGE_ROOT + "Pkg_A/extra.py": "x = 1\n"}),
                req=[r_ for r_ in _pk_req() if r_["identity"] != "other.txt::<artifact>"],
                index=_pk_index(pkg_b=False))
check("P20 a package problem fails the gate even when no requirement fails", _rep["result"] == "FAIL"
      and not _rep["failures"], str(_rep["failures"])[:120])
check("P21 state_map leaves out package-folder evidence only (flat lines under layer1/ and kit/layer1/ stay: B18)",
      R.state_map({"failures": [{"identity": "i", "class": G.CLASSES[2], "evidence": [
          "layer1/a.py=1", "kit/layer1/a.py=3", "kit/layer1/packagesX/a.py=4", G.PACKAGE_ROOT + "Pkg_A/a.py=2"]}]})
      == {"i": {"class": "F3", "evidence": ["layer1/a.py=1", "kit/layer1/a.py=3", "kit/layer1/packagesX/a.py=4"]}})
for label, mut, needle in (
        ("P27 an executable member stored without its executable bit", lambda r: os.chmod(os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/tools/run.sh"), 0o644),
         "tools/run.sh: executable bit is not set"),
        ("P27 a member made executable that is not in its ZIP", lambda r: os.chmod(os.path.join(r, G.PACKAGE_ROOT, "Pkg_A/README.md"), 0o755),
         "README.md: executable bit is set")):
    _rep = _pk_gate(mut)
    check(f"{label} fails the gate (qualification X3)", _rep["result"] == "FAIL"
          and any(needle in x for x in _rep["packages"]["failures"]), str(_rep["packages"]["failures"])[:160])
_ok, _why = R.maintenance([G.PACKAGE_ROOT + "Pkg_A/README.md"], [], {}, {}, G.ROOTS)
check("P22 any change under the packages root is never MAINTENANCE", not _ok and "placed" in _why, _why)
check("P22 ...nor the packages root entry itself", not R.maintenance([G.PACKAGE_ROOT.rstrip("/")], [], {}, {}, G.ROOTS)[0])
check("P23 gate and ratchet agree on the packages root", G.PACKAGE_ROOT == R.PACKAGE_ROOT)
check("P24 PACKAGES.json and packages.py are governing", R.is_governing("kit/migration/PACKAGES.json")
      and R.is_governing("kit/migration/packages.py") and not R.is_governing(G.PACKAGE_ROOT + "Pkg_A/README.md"))


_FIRE_OK = {"schema": "ZERVAN-PACKAGE-FIRE-v1", "ruling": "HG-2026-12-25-F1", "packages": {
    "Pkg_A": {"runs": [{"cwd": "tools", "argv": ["sh", "run.sh"], "expect_exit": 0, "stream": "stdout", "expect_line": "run"}]},
    "Pkg_B": {"not_runnable": {"reason": "fixture", "ruling": "HG-FIX"}}}}


def _pk_trusted(fire=_FIRE_OK, rulings={"HG-FIX": {"covers": []}}):
    t = tempfile.mkdtemp(); build(t, {"layer1/keep.txt": "k\n", "layer1/data.json": _PK["data.json"],
                                      "kit/layer1/data.json": _PK["data.json"]})
    os.makedirs(os.path.join(t, "kit/migration"))
    for f_ in ("migration_gate.py", "gate_ratchet.py", "register.py", "test_migration_gate.py", "packages.py"):
        if os.path.exists(os.path.join(HERE, f_)):          # packages.py arrives in PR-13; the ratchet never needs it
            shutil.copy(os.path.join(HERE, f_), os.path.join(t, "kit/migration", f_))
    json.dump({"required": _pk_req()}, open(os.path.join(t, "kit/migration/REQUIRED_CENTRAL_488bbf9.json"), "w"))
    open(os.path.join(t, "kit/migration/EXCLUSIONS.json"), "w").write("[]\n")
    open(os.path.join(t, "kit/migration/RULINGS.json"), "w").write("{}\n")
    open(os.path.join(t, "kit/migration/REGISTER_REPORT_488bbf9.json"), "w").write("{}\n")
    json.dump(_pk_index(), open(os.path.join(t, "kit/migration/PACKAGES.json"), "w"))
    if fire is not None:
        json.dump(fire, open(os.path.join(t, "kit/migration/FIRE.json"), "w"))
    if rulings is not None:
        json.dump(rulings, open(os.path.join(t, "kit/migration/RULINGS.json"), "w"))
    RT = load(f"rtp_{os.path.basename(t)}", os.path.join(t, "kit/migration/gate_ratchet.py"))
    with contextlib.redirect_stdout(io.StringIO()):
        rc = RT.main(["--write-baseline"])
    return t, RT, rc


for _root in G.ROOTS:                                   # qualification N2: every placement root, not only layer1/
    check(f"P29 removed_flat_copies: a flat placement on main missing from the candidate is reported (root {_root!r})",
          R.removed_flat_copies(_pk_req(), G.ROOTS, trusted_regular={_root + "data.json", "x"}, cand_regular={"x"})
          == [_root + "data.json"])
check("P29 ...and nothing is reported when every flat placement stays",
      R.removed_flat_copies(_pk_req(), G.ROOTS, trusted_regular={"layer1/data.json"}, cand_regular={"layer1/data.json"}) == [])
_q = tempfile.mkdtemp(); build(_q, {"layer1/data.json": "x", "kit/f.txt": "f"}); os.makedirs(os.path.join(_q, "kit/d"))
os.symlink("../kit", os.path.join(_q, "layer1/linkdir")); os.symlink("data.json", os.path.join(_q, "layer1/linkfile"))
check("P29 regular_paths lists regular files only (no link to a folder or a file, no folder): qualification Q31",
      R.regular_paths(_q) == {"layer1/data.json", "kit/f.txt"}, str(sorted(R.regular_paths(_q))))
shutil.rmtree(_q)
check("F1 FIRE.json and fire.py are governing (HG-2026-12-25-F1)",
      R.is_governing("kit/migration/FIRE.json") and R.is_governing("kit/migration/fire.py"))
_ok_run = {"runs": [{"cwd": ".", "argv": ["x"], "expect_exit": 0, "stream": "stdout", "expect_line": "ok"}]}
for label, entry, rul, want in (
        ("F2 a well-formed runs entry", _ok_run, {}, None),
        ("F2 not_runnable naming a ruling on main", {"not_runnable": {"reason": "installer", "ruling": "HG-R"}}, {"HG-R": {}}, None),
        ("F3 not_runnable naming no ruling on main", {"not_runnable": {"reason": "installer", "ruling": "HG-R"}}, {}, "names no ruling"),
        ("F3 not_runnable without a reason", {"not_runnable": {"reason": " ", "ruling": "HG-R"}}, {"HG-R": {}}, "needs a reason"),
        ("F3 both runs and not_runnable", {**_ok_run, "not_runnable": {"reason": "r", "ruling": "HG-R"}}, {"HG-R": {}}, "exactly one"),
        ("F3 neither runs nor not_runnable", {}, {}, "exactly one"),
        ("F3 empty runs", {"runs": []}, {}, "non-empty"),
        ("F3 a run whose cwd leaves the package", {"runs": [{**_ok_run["runs"][0], "cwd": "../x"}]}, {}, "malformed"),
        ("F3 an absolute cwd", {"runs": [{**_ok_run["runs"][0], "cwd": "/tmp"}]}, {}, "malformed"),
        ("F3 argv not a list of strings", {"runs": [{**_ok_run["runs"][0], "argv": "python x.py"}]}, {}, "malformed"),
        ("F3 expect_exit a boolean", {"runs": [{**_ok_run["runs"][0], "expect_exit": False}]}, {}, "malformed"),
        ("F3 no expected line", {"runs": [{**_ok_run["runs"][0], "expect_line": ""}]}, {}, "malformed"),
        ("F3 no stream named (qualification E7)", {"runs": [{k: v for k, v in _ok_run["runs"][0].items() if k != "stream"}]}, {}, "malformed"),
        ("F3 a stream other than stdout or stderr", {"runs": [{**_ok_run["runs"][0], "stream": "both"}]}, {}, "malformed")):
    got = R.fire_entry_problem("P", entry, rul)
    check(f"{label} -> {'well formed' if want is None else 'refused'}", (got is None) if want is None else (got is not None and want in got), str(got))
_t, _RT, _rc = _pk_trusted(fire=None)
c = _cand(_t, lambda c: _pk_place(c)); rc, out = _main(_RT, ["--repo", c])
check("F4 a package drop when main has no FIRE record fails", rc == 1 and "main has no FIRE record" in out, out[-160:])
shutil.rmtree(c); shutil.rmtree(_t)
_t, _RT, _rc = _pk_trusted(fire={**_FIRE_OK, "packages": {"Pkg_B": _FIRE_OK["packages"]["Pkg_B"]}})
c = _cand(_t, lambda c: _pk_place(c)); rc, out = _main(_RT, ["--repo", c])
check("F4 a package drop whose package has no FIRE entry fails", rc == 1 and "Pkg_A: no entry in main's FIRE record" in out, out[-160:])
shutil.rmtree(c); shutil.rmtree(_t)
_t, _RT, _rc = _pk_trusted(rulings={})
c = _cand(_t, lambda c: _pk_place(c, "Pkg_B", _PKB)); rc, out = _main(_RT, ["--repo", c])
check("F4 a package drop marked not_runnable under a ruling main lacks fails", rc == 1 and "names no ruling on main" in out, out[-160:])
shutil.rmtree(c); shutil.rmtree(_t)
_t, _RT, _rc = _pk_trusted()
for label, mut, want, needle in (
        ("F5 a package drop with a FIRE entry passes the static rule (the run is the package-fire job's)", lambda c: _pk_place(c), 0, "lowered by"),
        ("F5 a not_runnable package under a ruling on main passes the static rule", lambda c: _pk_place(c, "Pkg_B", _PKB), 0, "lowered by"),
        ("F5 a FIRE.json edit plus a package drop is MIXED",
         lambda c: (_pk_place(c), jedit("kit/migration/FIRE.json", lambda d: {**d, "ruling": "x"})(c)), 1, "MIXED"),
        ("F6 a FIRE.json edit alone is a RULING PR, itemised",
         jedit("kit/migration/FIRE.json", lambda d: {**d, "packages": {**d["packages"], "Pkg_N": {"runs": [{"cwd": ".", "argv": ["x"],
               "expect_exit": 0, "stream": "stdout", "expect_line": "ok"}]}}}), 0, "FIRE entry added: Pkg_N: 1 run(s)"),
        ("F6 a changed FIRE entry is listed", jedit("kit/migration/FIRE.json", lambda d: {**d, "packages": {**d["packages"],
               "Pkg_A": {"runs": [{"cwd": ".", "argv": ["y"], "expect_exit": 0, "stream": "stdout", "expect_line": "ok"}]}}}), 0, "FIRE entry changed: Pkg_A")):
    c = _cand(_t, mut)
    rc, out = _main(_RT, ["--repo", c])
    check(f"ratchet end-to-end: {label} -> exit {want}", rc == want and needle in out, f"exit {rc} " + out[-160:].replace("\n", " | "))
    shutil.rmtree(c)
shutil.rmtree(_t)
_t, _RT, _rc = _pk_trusted()
check("P25 SELF --write-baseline on a trusted tree with a package index", _rc == 0)
for label, mut, want, needle in (
        ("P25 a complete package drop lowers the count", lambda c: _pk_place(c), 0, "lowered by"),
        ("P25 an incomplete package drop fails", lambda c: (_pk_place(c), os.remove(os.path.join(c, G.PACKAGE_ROOT, "Pkg_A/README.md"))),
         1, "not complete and exact"),
        ("P25 a package drop plus a PACKAGES.json edit is MIXED",
         lambda c: (_pk_place(c), jedit("kit/migration/PACKAGES.json", lambda d: {**d, "ruling": "x"})(c)), 1, "MIXED"),
        ("P25 a PACKAGES.json edit alone is a RULING PR, itemised", jedit("kit/migration/PACKAGES.json", lambda d: {**d, "ruling": "x"}), 0,
         "package index: 2 → 2 packages"),
        ("P28 a package that the register does not name is listed by name (qualification X4) and refused",
         jedit("kit/migration/PACKAGES.json", lambda d: {**d, "packages": d["packages"] + [{"name": "Pkg_N", "location": "n.zip",
               "zip_sha256": "f" * 64, "members": [{"path": "n", "sha256": "f" * 64, "size": 1, "executable": False}]}]}), 1,
         "package added: Pkg_N (1 members)"),
        ("P28 a member changed in PACKAGES.json is counted and refused",
         jedit("kit/migration/PACKAGES.json", lambda d: {**d, "packages": [dict(p, members=[dict(m, sha256="0" * 64) for m in p["members"]])
                                                                          if p["name"] == "Pkg_B" else p for p in d["packages"]]}), 1,
         "package changed: Pkg_B: members +0 −0 ~1"),
        ("P29 a package drop that deletes a passing flat copy fails (qualification X1)",
         lambda c: (_pk_place(c), os.remove(os.path.join(c, "layer1/data.json"))), 1, "flat placement(s) on current main removed"),
        ("P30 a passing flat copy replaced by a link to a folder, with its package dropped, fails (qualification Q31)",
         lambda c: (_pk_place(c), os.remove(os.path.join(c, "layer1/data.json")), os.symlink("../kit", os.path.join(c, "layer1/data.json"))),
         1, "flat placement(s) on current main removed"),
        ("P30 a passing flat copy under kit/layer1/ deleted with its package dropped fails (qualification N2)",
         lambda c: (_pk_place(c), os.remove(os.path.join(c, "kit/layer1/data.json"))), 1, "flat placement(s) on current main removed"),
        ("P25 an extra file in an otherwise complete package fails",
         lambda c: (_pk_place(c), build(c, {G.PACKAGE_ROOT + "Pkg_A/extra.txt": "e\n"})), 1, "not complete and exact")):
    c = _cand(_t, mut)
    rc, out = _main(_RT, ["--repo", c])
    check(f"ratchet end-to-end: {label} -> exit {want}", rc == want and needle in out, f"exit {rc} " + out[-160:].replace("\n", " | "))
    shutil.rmtree(c)
c = _cand(_t, lambda c: (_pk_place(c), os.remove(os.path.join(c, G.PACKAGE_ROOT, "Pkg_A/README.md"))))
rc, out = _main(_RT, ["--repo", c, "--write-baseline"])
check("P26 the ratchet refuses a baseline from a candidate, and the trusted SELF run fails on a broken package",
      rc == 2, f"exit {rc}")
shutil.rmtree(c)
_pk_place(_t); os.remove(os.path.join(_t, G.PACKAGE_ROOT, "Pkg_A/README.md"))
rc, out = _main(_RT, ["--write-baseline"])
check("P26 SELF --write-baseline is refused while a package folder is broken", rc == 2 and "package folder" in out, out[-120:])
shutil.rmtree(_t)

# ---------------------------------------------------------------- PR-12 qualification N7-N9: packages.py itself
# packages.py arrives in PR-13; these cases run wherever it is present (PR-13 and later).
if os.path.exists(os.path.join(HERE, "packages.py")):
    PKG = load("packages_under_test", "packages.py")

    def _zip(members):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w") as z:
            for name, data, mode in members:
                zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)); zi.create_system = 3
                zi.external_attr = (0o100000 | mode) << 16
                z.writestr(zi, data)
        return b.getvalue()

    _inner = _zip([("a.py", "def a():\n    return 1\n", 0o644), ("tools/run.sh", "#!/bin/sh\necho hi\n", 0o755),
                   ("data.txt", "d\n", 0o600)])
    _cg = tempfile.mkdtemp(); _cw = tempfile.mkdtemp()
    try:
        gitrun(_cg, "init", "-q")
        open(os.path.join(_cg, "outer.zip"), "wb").write(_zip([("Pkg_T.zip", _inner, 0o644)]))
        gitrun(_cg, "add", "-A"); gitrun(_cg, "commit", "-q", "-m", "c1")
        _head = subprocess.run(["git", "-C", _cg, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        _u = G.enumerate_defs(b"def a():\n    return 1\n")
        _rq = {"required": [{"identity": "a.py::a", "path": "a.py", "qualname": "a", "kind": "def", "owner": "t", "artifact": False,
                             "body_sha256": _u["a"][0], "central_location": "outer.zip!Pkg_T.zip!a.py"}]}
        _rp = os.path.join(_cw, "REQUIRED.json"); json.dump(_rq, open(_rp, "w"))
        PKG.REQUIRED = _rp; PKG.CENTRAL_COMMIT = _head
        _o1, _o2 = os.path.join(_cw, "i1.json"), os.path.join(_cw, "i2.json")
        with contextlib.redirect_stdout(io.StringIO()):
            PKG.build(_cg, _o1); PKG.build(_cg, _o2)
        _ix = json.load(open(_o1))
        _m = {m["path"]: m for m in _ix["packages"][0]["members"]}
        check("N9 packages.py build: one package named after its ZIP, every member listed, deterministic",
              [p["name"] for p in _ix["packages"]] == ["Pkg_T"] and sorted(_m) == ["a.py", "data.txt", "tools/run.sh"]
              and open(_o1, "rb").read() == open(_o2, "rb").read() and _ix["central_commit"] == _head)
        check("N7 packages.py build: the executable bit comes from the ZIP's Unix mode",
              _m["tools/run.sh"]["executable"] is True and _m["a.py"]["executable"] is False and _m["data.txt"]["executable"] is False)
        G.validate_packages(_ix, _rq["required"]); check("N9 the built index is valid input for the gate", True)
        PKG.CENTRAL_COMMIT = "0" * 40
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                PKG.build(_cg, os.path.join(_cw, "i3.json"))
            ok = False
        except SystemExit as e:
            ok = "must be checked out at" in str(e)
        check("N9 packages.py build refuses a Central clone whose HEAD is not the register's source", ok)
        PKG.CENTRAL_COMMIT = _head
        _sh = tempfile.mkdtemp(); shutil.rmtree(_sh)
        subprocess.run(["git", "clone", "-q", "--depth", "1", "file://" + _cg, _sh], check=True, capture_output=True)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                PKG.build(_sh, os.path.join(_cw, "i4.json"))
            ok = False
        except SystemExit as e:
            ok = "shallow" in str(e)
        check("N9 packages.py build refuses a shallow clone", ok); shutil.rmtree(_sh)
        PKG.INDEX = _o1
        _z = tempfile.mkdtemp()
        with contextlib.redirect_stdout(io.StringIO()):
            PKG.extract(_cg, "Pkg_T", _z)
        _d = os.path.join(_z, G.PACKAGE_ROOT, "Pkg_T")
        check("N7 packages.py extract restores the executable bit and writes the rest 0644",
              os.stat(os.path.join(_d, "tools/run.sh")).st_mode & 0o777 == 0o755
              and os.stat(os.path.join(_d, "a.py")).st_mode & 0o777 == 0o644
              and os.stat(os.path.join(_d, "data.txt")).st_mode & 0o777 == 0o644)
        _idx = {p["location"]: (p["name"], {m["path"]: (m["sha256"], m["executable"]) for m in p["members"]}) for p in _ix["packages"]}
        check("N7 ...and the extracted folder passes the gate's package check", G.package_check(_z, _idx) == (["Pkg_T"], []),
              str(G.package_check(_z, _idx)))
        shutil.rmtree(_z)
        for part in ("kit", "kit/layer1", "kit/layer1/packages"):
            _z = tempfile.mkdtemp(); _out = tempfile.mkdtemp()
            os.makedirs(os.path.join(_z, os.path.dirname(part)) or _z, exist_ok=True); os.symlink(_out, os.path.join(_z, part))
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    PKG.extract(_cg, "Pkg_T", _z)
                ok = False
            except SystemExit as e:
                ok = "symbolic link" in str(e)
            check(f"N8 packages.py extract refuses to write through a symlinked {part} (and writes nothing)",
                  ok and os.listdir(_out) == [])
            shutil.rmtree(_z); shutil.rmtree(_out)
        open(os.path.join(_cg, "outer.zip"), "wb").write(_zip([("Pkg_T.zip", _zip([("a.py", "def a():\n    return 2\n", 0o644)]), 0o644)]))
        gitrun(_cg, "add", "-A"); gitrun(_cg, "commit", "-q", "-m", "c2")
        PKG.CENTRAL_COMMIT = subprocess.run(["git", "-C", _cg, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                PKG.build(_cg, os.path.join(_cw, "i5.json"))
            ok = False
        except SystemExit as e:
            ok = "2 versions" in str(e)
        except Exception as e:                         # any other failure is not the required refusal
            ok = False
        check("N9 packages.py build refuses a package with two versions in Central's history", ok)
        _ng = tempfile.mkdtemp()
        try:
            PKG.build(_ng, os.path.join(_cw, "i6.json")); ok = False
        except SystemExit as e:
            ok = "not a git repository" in str(e)
        check("N9 packages.py build on a folder that is not a git repository stops with a message", ok); shutil.rmtree(_ng)
    finally:
        shutil.rmtree(_cg); shutil.rmtree(_cw)

# ---------------------------------------------------------------- PR-15: fire.py, the package FIRE runner (HG-2026-12-25-F1)
if os.path.exists(os.path.join(HERE, "fire.py")):
    FIREMOD = load("fire_under_test", "fire.py")

    def _fire_base(entries, rulings=None, base_has_pkg=False):
        b = tempfile.mkdtemp(); os.makedirs(os.path.join(b, "kit/migration"))
        if base_has_pkg:
            _pk_place(b)
        for f_ in ("migration_gate.py", "gate_ratchet.py"):
            shutil.copy(os.path.join(HERE, f_), os.path.join(b, "kit/migration", f_))
        json.dump({"required": _pk_req()}, open(os.path.join(b, "kit/migration/REQUIRED_CENTRAL_488bbf9.json"), "w"))
        json.dump(_pk_index(), open(os.path.join(b, "kit/migration/PACKAGES.json"), "w"))
        json.dump({"schema": "ZERVAN-PACKAGE-FIRE-v1", "packages": entries}, open(os.path.join(b, "kit/migration/FIRE.json"), "w"))
        json.dump(rulings or {}, open(os.path.join(b, "kit/migration/RULINGS.json"), "w"))
        return b

    def _fire(entries, mutate=None, rulings=None, place=True, extra=(), base_has_pkg=False, argv_fn=None):
        b = _fire_base(entries, rulings, base_has_pkg); c = tempfile.mkdtemp()
        try:
            if place:
                _pk_place(c)
            if mutate:
                mutate(c)
            if argv_fn:                                     # a record that needs the change's own path (FR14)
                fx = os.path.join(b, "kit/migration/FIRE.json"); d_ = json.load(open(fx)); argv_fn(d_, c); json.dump(d_, open(fx, "w"))
            before = R.tree_files(c); bsum = {p: R.ident(q) for p, q in before.items()}
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = FIREMOD.main(["--base", b, "--cand", c, *extra])
            after = {p: R.ident(q) for p, q in R.tree_files(c).items()}
            return rc, buf.getvalue(), bsum == after
        finally:
            shutil.rmtree(b); shutil.rmtree(c)

    _RUN = {"cwd": "tools", "argv": ["sh", "run.sh"], "expect_exit": 0, "stream": "stdout", "expect_line": "run"}
    rc, out, same = _fire({"Pkg_A": {"runs": [_RUN]}})
    check("FR1 a package whose recorded run fires as recorded passes", rc == 0 and "EXECUTION PASS: Pkg_A run 1/1" in out
          and "PACKAGE FIRE: PASS" in out and same, out[-200:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [{**_RUN, "expect_exit": 3}]}})
    check("FR2 a run with another exit code than recorded fails", rc == 1 and "EXECUTION FAIL" in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [{**_RUN, "expect_line": "something else"}]}})
    check("FR3 a run whose last line does not start with the recorded success line fails", rc == 1 and "expected to start with" in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sleep", "5"], "expect_exit": 0, "stream": "stdout", "expect_line": "x", "timeout": 1}]}})
    check("FR4 a run that exceeds its time limit fails", rc == 1 and "timed out" in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [_RUN]}}, mutate=lambda c: open(os.path.join(c, G.PACKAGE_ROOT, "Pkg_A/README.md"), "wb").write(b"x"))
    check("FR5 a package whose bytes differ from the index is refused and nothing runs", rc == 1 and "INTEGRITY FAIL" in out
          and "EXECUTION" not in out, out[-200:])
    rc, out, _ = _fire({})
    check("FR6 a package with no entry in the base's FIRE record fails and nothing runs", rc == 1 and "no entry" in out
          and "EXECUTION" not in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"not_runnable": {"reason": "installer", "ruling": "HG-R"}}}, rulings={"HG-R": {}})
    check("FR7 a not_runnable package under a ruling is reported and not run", rc == 0 and "EXECUTION NOT RUNNABLE: Pkg_A" in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"not_runnable": {"reason": "installer", "ruling": "HG-R"}}})
    check("FR7 ...and without that ruling on the base it fails", rc == 1 and "names no ruling" in out, out[-160:])
    rc, out, same = _fire({"Pkg_A": {"runs": [{"cwd": "tools", "argv": ["sh", "-c", "echo x > written.txt; rm -f run.sh; echo done"],
                                               "expect_exit": 0, "stream": "stdout", "expect_line": "done"}]}})
    check("FR8 a run that writes and deletes in its folder leaves the change's tree unchanged (runs are in a copy)", rc == 0 and same, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [_RUN]}}, place=False)
    check("FR9 a change that adds no package fires nothing and passes", rc == 0 and "0 package(s) to fire" in out, out[-160:])
    os.environ["ZERVAN_FIRE_TEST_SECRET"] = "leaked"
    rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", "echo ${ZERVAN_FIRE_TEST_SECRET:-none}"],
                                            "expect_exit": 0, "stream": "stdout", "expect_line": "none"}]}})
    del os.environ["ZERVAN_FIRE_TEST_SECRET"]
    check("FR10 a run does not see the runner's environment (only PATH, LANG, HOME, TMPDIR)", rc == 0, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["{python}", "-c", "import sys; print(sys.flags.ignore_environment, sys.flags.no_user_site)"],
                                            "expect_exit": 0, "stream": "stdout", "expect_line": "1 1"}]}})
    check("FR11 {python} runs with environment variables and user site-packages off", rc == 0, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [{**_RUN, "cwd": "../.."}]}})
    check("FR12 a run whose folder leaves the package is refused before anything runs", rc == 1 and "EXECUTION" not in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [_RUN]}}, extra=("--all",), base_has_pkg=True)
    check("FR13 --all fires every package present, also one main already has", rc == 0
          and "1 package(s) to fire (all present)" in out and "EXECUTION PASS: Pkg_A" in out, out[-160:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [_RUN]}}, base_has_pkg=True)
    check("FR13 ...and without --all a package main already has is not fired", rc == 0 and "0 package(s) to fire" in out, out[-160:])
    _pd = tempfile.mkdtemp(); build(_pd, {"p/a.txt": "a"})
    _ok, _why = FIREMOD.run_one(os.path.join(_pd, "p"), {"cwd": "..", "argv": ["true"], "expect_exit": 0, "stream": "stdout", "expect_line": "x"}, 5)
    check("FR12 ...and the runner itself refuses a folder outside the package (second line of defence)",
          not _ok and "not a folder inside the package" in _why, _why); shutil.rmtree(_pd)
    rc, out, same = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", "x"], "expect_exit": 0, "stream": "stdout", "expect_line": "done"}]}},
                          argv_fn=lambda d_, c: d_["packages"]["Pkg_A"]["runs"][0].__setitem__(
                              "argv", ["sh", "-c", f"echo x >> '{c}/{G.PACKAGE_ROOT}Pkg_A/README.md'; echo done"]))
    check("FR14 a run that writes into the change's own package folder (by full path) is caught", rc == 1
          and "repository changed while firing" in out, out[-200:])

    def _full(cmd_fn):                                  # a record whose command needs the change's or base's path
        return lambda d_, c: d_["packages"]["Pkg_A"]["runs"][0].__setitem__("argv", ["sh", "-c", cmd_fn(c)])
    _SH = {"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", "x"], "expect_exit": 0, "stream": "stdout", "expect_line": "done"}]}}
    rc, out, same = _fire(_SH, argv_fn=_full(lambda c: f"echo x > '{c}/kit/ZZ_WRITTEN.txt'; echo done"))
    check("FR15 a run that writes into the change tree outside the packages folder is caught (qualification E1)",
          rc == 1 and "repository changed while firing (change tree" in out and not same, out[-200:])
    rc, out, same = _fire(_SH, argv_fn=_full(lambda c: f"rm -f '{c}/.git/ZZ'; mkdir -p '{c}/.git'; echo x > '{c}/.git/ZZ'; echo done"))
    check("FR15 ...and only .git is left out of the whole-tree check", rc == 0, out[-200:])
    rc, out, same = _fire(_SH, argv_fn=_full(lambda c: f"mkdir '{c}/kit/ZZ_EMPTY_DIR'; echo done"))
    check("FR15 ...and a run that only adds an empty folder to the change tree is caught", rc == 1
          and "repository changed while firing (change tree" in out, out[-200:])
    rc, out, same = _fire(_SH, mutate=lambda c: os.symlink("a", os.path.join(c, "kit/ZZ_LINK")),
                          argv_fn=_full(lambda c: f"ln -sfn b '{c}/kit/ZZ_LINK'; echo done"))
    check("FR15 ...and a run that only retargets a link in the change tree is caught", rc == 1
          and "repository changed while firing (change tree" in out, out[-200:])
    rc, out, same = _fire(_SH, argv_fn=_full(lambda c: f"chmod +x '{c}/kit/migration/PACKAGES.json'; echo done"),
                          mutate=lambda c: (os.makedirs(os.path.join(c, "kit/migration"), exist_ok=True),
                                            open(os.path.join(c, "kit/migration/PACKAGES.json"), "w").write("{}")))
    check("FR15 ...and a run that only changes a file's mode in the change tree is caught (qualification NB10)", rc == 1
          and "repository changed while firing (change tree" in out, out[-200:])
    _bp = {}
    _orig_fire_base = _fire_base
    def _fire_base_spy(*a_, **k_):
        b_ = _orig_fire_base(*a_, **k_); _bp["b"] = b_; return b_
    _fire_base = _fire_base_spy
    rc, out, _ = _fire(_SH, argv_fn=_full(lambda c: f"echo x > '{_bp['b']}/kit/migration/ZZ.txt'; echo done"))
    _fire_base = _orig_fire_base
    check("FR15 ...and a run that writes into the base tree is caught", rc == 1 and "repository changed while firing (base tree" in out, out[-200:])
    rc, out, same = _fire(_SH, argv_fn=_full(lambda c: f"(sleep 2; echo late > '{c}/kit/ZZ_LATE.txt') </dev/null >/dev/null 2>&1 & echo done"))
    check("FR16 a run that leaves a background process behind fails and the process is killed (qualification E3/E4)",
          rc == 1 and "still running after the run ended (killed)" in out, out[-220:])
    _det = ("import subprocess; subprocess.Popen(['sleep', '30'], start_new_session=True, stdin=subprocess.DEVNULL, "
            "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print('done')")
    rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["{python}", "-c", _det], "expect_exit": 0, "stream": "stdout", "expect_line": "done"}]}})
    def _sleepers():
        n_ = 0
        for p_ in (x for x in os.listdir("/proc") if x.isdigit()) if os.path.isdir("/proc") else ():
            try:
                cl = open(f"/proc/{p_}/cmdline", "rb").read()
                st_ = open(f"/proc/{p_}/stat").read()
            except OSError:
                continue
            n_ += cl == b"sleep\x0030\x00" and st_[st_.rindex(")") + 2] != "Z"
        return n_
    check("FR16 ...also one that left the process group but works inside the run's folder, and it is gone afterwards",
          rc == 1 and "still running after the run ended (killed)" in out and _sleepers() == 0, out[-220:])
    rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", "(cd /; exec sleep 30) </dev/null >/dev/null 2>&1 & echo done"],
                                            "expect_exit": 0, "stream": "stdout", "expect_line": "done"}]}})
    check("FR16 ...also one that stays in the run's process group but moved its working folder out", rc == 1
          and "still running after the run ended (killed)" in out and _sleepers() == 0, out[-220:])
    import time as _time
    _t0 = _time.monotonic()
    rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", "sleep 30 & wait"], "expect_exit": 0,
                                            "stream": "stdout", "expect_line": "x", "timeout": 1}]}})
    check("FR4 ...a run that times out has its whole process group killed, children included",
          rc == 1 and "timed out" in out and _sleepers() == 0 and _time.monotonic() - _t0 < 15, out[-160:])
    if os.path.isdir("/proc"):
        _zd = tempfile.mkdtemp()
        _z = subprocess.Popen(["true"], cwd=_zd, start_new_session=True)
        for _ in range(200):                            # wait for it to exit, without reaping it (a zombie)
            try:
                _zs = open(f"/proc/{_z.pid}/stat").read()
            except OSError:
                break
            if _zs[_zs.rindex(")") + 2] == "Z":
                break
            _time.sleep(0.01)
        _found = FIREMOD._live(_z.pid, _zd)
        _z.wait(); shutil.rmtree(_zd)
        check("FR21 a finished process not yet reaped (a zombie) is not counted as still running", _found == [], str(_found))
    # PR-19 (Seat B, PR-15 evidence): one case for each of the four breaks of fire.py that survived qualification.
    _fd = tempfile.mkdtemp(); os.makedirs(os.path.join(_fd, FIREMOD.PACKAGE_ROOT, "Pkg_A")); os.makedirs(os.path.join(_fd, "elsewhere"))
    os.symlink(os.path.join(_fd, "elsewhere"), os.path.join(_fd, FIREMOD.PACKAGE_ROOT, "Pkg_LINK"))
    _names = FIREMOD.folders(_fd); shutil.rmtree(_fd)
    check("FR22 a symbolic link to a folder is not counted as a package folder (qualification FB22)", _names == {"Pkg_A"}, str(_names))
    rc, out, _ = _fire(_SH, mutate=lambda c: build(c, {"kit/nested/.git/config": "a"}),
                       argv_fn=_full(lambda c: f"echo x >> '{c}/kit/nested/.git/config'; echo done"))
    check("FR23 a run that changes a .git below the top level is caught: only the top .git is left out (qualification NB11)",
          rc == 1 and "repository changed while firing (change tree" in out, out[-200:])
    _in = tempfile.TemporaryFile(); _in.write(b"FROM_THE_RUNNER\n"); _in.seek(0); _keep = os.dup(0)
    try:
        os.dup2(_in.fileno(), 0)                        # the runner's own standard input now holds a line
        rc, out, _ = _fire({"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", "if read x; then echo got $x; else echo none; fi"],
                                                "expect_exit": 0, "stream": "stdout", "expect_line": "none"}]}})
    finally:
        os.dup2(_keep, 0); os.close(_keep); _in.close()
    check("FR24 a run gets an empty standard input, never the runner's own (qualification NB12)", rc == 0, out[-200:])
    _gp = subprocess.Popen(["sleep", "31"], start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL)
    _lv, FIREMOD._live = FIREMOD._live, lambda pgid, work: []     # nothing listed: only the group kill can end it
    try:
        FIREMOD._kill_left(_gp.pid, tempfile.gettempdir())
        try:
            _end = _gp.wait(timeout=10)
        except subprocess.TimeoutExpired:
            _end = None
    finally:
        FIREMOD._live = _lv
        if _gp.poll() is None:
            _gp.kill(); _gp.wait()
    check("FR25 the run's whole process group is killed, also a process the listing missed (qualification NB14)", _end == -9, str(_end))
    def _say(o, e, stream, line):
        return {"Pkg_A": {"runs": [{"cwd": ".", "argv": ["sh", "-c", f"printf '{o}'; printf '{e}' >&2"], "expect_exit": 0,
                                    "stream": stream, "expect_line": line}]}}
    rc, out, _ = _fire(_say("OK first\\nchatter\\n", "", "stdout", "OK"))
    check("FR17 the success line is the LAST non-empty line, not the first", rc == 1 and "'chatter'" in out, out[-200:])
    rc, out, _ = _fire(_say("chatter\\nOK last\\n\\n", "", "stdout", "OK"))
    check("FR17 ...and a matching last line after other lines passes", rc == 0, out[-200:])
    rc, out, _ = _fire(_say("result: OK\\n", "", "stdout", "OK"))
    check("FR18 a last line that only CONTAINS the success line fails (it must start with it)", rc == 1, out[-200:])
    rc, out, _ = _fire(_say("chatter from a test\\n", "Ran 1 test\\n\\nOK\\n", "stderr", "OK"))
    check("FR19 stream stderr: unittest's summary on stderr is read even when the test printed to stdout (qualification E7)",
          rc == 0, out[-200:])
    rc, out, _ = _fire(_say("chatter\\n", "OK\\n", "stdout", "OK"))
    check("FR19 ...stream stdout reads stdout only, never stderr", rc == 1 and "last stdout line: 'chatter'" in out, out[-200:])
    rc, out, _ = _fire(_say("", "OK\\n", "stdout", "OK"))
    check("FR19 ...and an empty stdout is not filled from stderr", rc == 1, out[-200:])
    _wk = tempfile.mkdtemp(); _pd = tempfile.mkdtemp(); build(_pd, {"p/a.txt": "a"}); os.makedirs(os.path.join(_wk, "pkgX"))
    _mk = FIREMOD.tempfile.mkdtemp
    FIREMOD.tempfile.mkdtemp = lambda prefix=None: _wk
    try:
        _ok, _why = FIREMOD.run_one(os.path.join(_pd, "p"), {"cwd": "../pkgX", "argv": ["true"], "expect_exit": 0,
                                                             "stream": "stdout", "expect_line": "x"}, 5)
    finally:
        FIREMOD.tempfile.mkdtemp = _mk
    check("FR20 the runner refuses a sibling folder whose name starts with the copy's name (qualification N2)",
          not _ok and "not a folder inside the package" in _why, _why); shutil.rmtree(_pd); shutil.rmtree(_wk, ignore_errors=True)

# RJ (Human Gate, 2026-12-30, option C part 1): a RULING PR is judged by its effect. RJ01 and RJ02 are the two commits of PR #76.
_BASE, _EXC, _REQ, _PKX = "kit/migration/GATE_BASELINE.json", "kit/migration/EXCLUSIONS.json", "kit/migration/REQUIRED_CENTRAL_488bbf9.json", "kit/migration/PACKAGES.json"
_ART = _TBL + "::<artifact>"
def _names(ident, body):                                        # a version ruling that names this body for this unit
    return lambda c: _rulings(c, lambda d: {**d, "HG-V": {"covers": [], "versions": {ident: body}}})
_st = lambda cls, *ev: {"class": cls, "evidence": list(ev)}
def _bl_edit(fn):
    return jedit(_BASE, lambda d: (lambda f: {**d, "failing": f, "total": len(f)})(fn(dict(d["failing"]))))
def _rj(label, cand, want, *needles, main=None, trusted=None, absent=()):
    t, RT, _ = (trusted or _trusted)(**({} if trusted else {"break_first": main}))
    c = _cand(t, cand)
    try:
        rc, out = _main(RT, ["--repo", c])
        lines_ = [l for l in out.splitlines() if l.startswith(("REGRESSION", "RULING EFFECT", "RATCHET"))]
        check(f"RJ {label} -> exit {want}", rc == want and "MODE: RULING" in out and all(any(n in l for l in lines_) for n in needles)
              and not any(n in l for n in absent for l in lines_) and ("RATCHET: FAIL — a ruling PR must not" in out) == (want == 1), " | ".join(lines_)[-500:])
    finally:
        shutil.rmtree(c); shutil.rmtree(t)
# KE09 (B-THE47-01) the whole way of a kept file, through the ratchet: it cannot change by itself, and a Human Gate ruling can let it change.
_now, _new = FILES[_TBL], "the next edition\n"
def _kept(*texts, exact=True, keep=True):
    """The root file is excluded under HG-K, which keeps it in the forms of these texts."""
    f_ = [hashlib.sha256(x.encode()).hexdigest() + " 100644" for x in texts]
    def f(c):
        _rulings(c, lambda d: {**d, "HG-K": {"covers": [_ART], "sha256": "a" * 64, "change_sha256": "b" * 64, **({"keep_paths": {_ART: [_TBL]}} if keep else {}),
                                             **({"keep_exact": {_ART: {_TBL: f_}}} if exact else {})}})
        jedit(_EXC, lambda d: [x for x in d if x["identity"] != _ART] + [{"identity": _ART, "ruling_id": "HG-K", "ruling_sha256": "a" * 64, "change_sha256": "b" * 64}])(c)
    return f
for _l, _m0, _mu, _want, _needles in (
        ("a PR that changes the kept file is refused", _kept(_now), write(_TBL, _new), 1, ("MODE: NORMAL", "REGRESSION", "now fail, e.g. " + _ART)),
        ("a PR that makes it executable is refused", _kept(_now), lambda c: os.chmod(os.path.join(c, _TBL), 0o755), 1, ("MODE: NORMAL", "now fail, e.g. " + _ART)),
        ("a PR that changes the file and the ruling together is refused", _kept(_now), seq(_kept(_now, _new), write(_TBL, _new)), 1, ("MODE: MIXED",)),
        ("a ruling that no longer accepts the file as it stands is refused", _kept(_now), _kept(_new), 1, ("MODE: RULING", "form no longer accepted", "now fail, e.g. " + _ART)),
        ("a ruling adds the next form, and the report shows it", _kept(_now), _kept(_now, _new), 0, ("MODE: RULING", "form accepted: " + hashlib.sha256(_new.encode()).hexdigest())),
        ("then the file changes to that form", _kept(_now, _new), write(_TBL, _new), 0, ("MODE: NORMAL", "RATCHET: PASS")),
        ("...and to no other", _kept(_now, _new), write(_TBL, _new + "#"), 1, ("MODE: NORMAL", "now fail, e.g. " + _ART)),
        ("a ruling that gives the protection up says so", _kept(_now), _kept(_now, exact=False), 0, ("MODE: RULING", "PROTECTION REMOVED: " + _TBL + " of " + _ART + " is kept in any form")),
        ("...and so does one that no longer keeps the file at all", _kept(_now), _kept(_now, exact=False, keep=False), 0, ("MODE: RULING", "PROTECTION REMOVED: " + _TBL + " of " + _ART + " is no longer kept"))):
    t, RT, _ = _trusted(break_first=_m0)
    c = _cand(t, _mu)
    try:
        rc, out = _main(RT, ["--repo", c])
        check(f"KE09 {_l} -> exit {_want}", rc == _want and all(n in out for n in _needles), out[-700:])
    finally:
        shutil.rmtree(c); shutil.rmtree(t)

_bad = _names(_SC, "b" * 64)                                    # main's own body is no longer the authorized one
_known = {_SC: _st("F3", "pkg/core.py=" + _usha(CORE, "scale"))}
_rj("01 a ruling that makes a satisfied unit fail (#76, first commit)", _bad, 1, "satisfied at baseline now fail, e.g. " + _SC, "total defects rose from 0 to 1", "defects 0 → 1")
_rj("02 the same with a baseline that records the new defect as known (#76, second commit)", seq(_bad, _bl_edit(lambda f: {**f, **_known})), 1,
    "satisfied at baseline now fail, e.g. " + _SC, "the new baseline forgives more than the old one: 1 requirement(s) satisfied", "baseline 0 → 1")
_rj("03 that baseline alone", _bl_edit(lambda f: {**f, **_known}), 1, "the new baseline forgives more than the old one: 1 requirement(s) satisfied", absent=("now fail, e.g. " + _SC + " [F3]; total",))
_drift = edit("pkg/core.py", OLD_SCALE, _NEW_SCALE)
_rj("04 a ruling that names the version main has lowers the count", _names(_SC, _usha(CORE.replace(OLD_SCALE, _NEW_SCALE), "scale")), 0, "defects 1 → 0", "no requirement regressed or churned", main=_drift)
_rj("05 the same with the baseline written after it", seq(_names(_SC, _usha(CORE.replace(OLD_SCALE, _NEW_SCALE), "scale")), _bl_edit(lambda f: {})), 0, "defects 1 → 0", "baseline 1 → 0", main=_drift)
_rj("06 a ruling without effect", lambda c: _rulings(c, lambda d: {**d, "HG-N": {"covers": []}}), 0, "defects 0 → 0")
_rj("07 one defect settled and another made: the total stays and it still fails", seq(_names(_SC, _usha(CORE.replace(OLD_SCALE, _NEW_SCALE), "scale")),
    lambda c: _rulings(c, lambda d: {**d, "HG-W": {"versions": {"pkg/core.py::add": "b" * 64}}})), 1, "now fail, e.g. pkg/core.py::add", "defects 1 → 1", main=_drift)
_e = {"identity": _ART, "ruling_id": "HG-X", "ruling_sha256": "a" * 64, "change_sha256": "c" * 64}
_rj("08 a missing artifact is excluded by a ruling that does not exist: the defect only changes its class", write(_EXC, json.dumps([_e])), 1, "changed within their tier", main=rm(_TBL), absent=("total defects rose",))
_rj("09 an exclusion under its ruling takes a defect out", seq(write(_EXC, json.dumps([_e])), lambda c: _rulings(c, lambda d: {**d, **_good_r})), 0, "defects 1 → 0", main=rm(_TBL))
_rj("10 an exclusion that no ruling covers turns a satisfied requirement into a defect", write(_EXC, json.dumps([_e])), 1, "now fail, e.g. " + _ART)
_rj("11 a baseline whose total is lower than its list", jedit(_BASE, lambda d: {**d, "total": 0}), 1, "states 0 defects and lists 1", main=rm(_TBL))
_rj("12 a baseline that changes the evidence of a known defect", _bl_edit(lambda f: {_ART: _st("F4", "other")}), 1, "forgives more than the old one: 1 failing requirement(s) changed within", main=rm(_TBL))
_rj("13 a baseline that puts a known defect in a worse tier", _bl_edit(lambda f: {_SC: _st("F2")}), 1, "forgives more than the old one: 1 failing requirement(s) moved to a worse tier", main=_drift)
_rj("14 the baseline removed", rm(_BASE), 1, "GATE_BASELINE.json is missing")
for _l, _m, _n in (("15 the rulings removed", rm(_RUL), "RULINGS.json is missing"), ("16 the rulings behind a link", lambda c: (os.remove(os.path.join(c, _RUL)), os.symlink("EXCLUSIONS.json", os.path.join(c, _RUL))), "RULINGS.json is missing or not a regular file"),
                   ("17 the exclusions removed", rm(_EXC), "EXCLUSIONS.json is missing"), ("18 a ruling written twice", write(_RUL, '{"HG-A": {}, "HG-A": {}}'), "written twice"),
                   ("19 a ruling with an empty field", write(_RUL, '{"HG-A": {"keep_paths": null}}'), "keep_paths must map"), ("20 the exclusions are no list", write(_EXC, "{}"), "exclusions must be a list")):
    _rj(_l, _m, 1, "could not be judged", _n)
_rj("21 the package index removed", rm(_PKX), 1, "PACKAGES.json is removed", trusted=_pk_trusted)
def _pk_main():
    t, RT, rc = _pk_trusted(); _pk_place(t, "Pkg_B", _PKB); return t, RT, rc
_rj("22 an index under which a placed package is no longer exact", jedit(_PKX, lambda d: {**d, "packages": [dict(p, members=p["members"] + [{"path": "extra", "sha256": "e" * 64, "size": 1, "executable": False}])
    if p["name"] == "Pkg_B" else p for p in d["packages"]]}), 1, "package folder: ", trusted=_pk_main)
_rj("23 a package that main itself holds incomplete is not this PR's fault", jedit(_PKX, lambda d: {**d, "ruling": "x"}), 0, "no requirement regressed", trusted=lambda: (lambda x: (os.remove(os.path.join(x[0], G.PACKAGE_ROOT, "Pkg_B/other.txt")), build(x[0], {G.PACKAGE_ROOT + "Pkg_B/stray.txt": "s\n"}), x)[2])(_pk_main()))
_only = seq(write("Makefile", "check:\n\tpython3 main.py && python3 -m pytest tests/test_core.py\n"), write(".github/workflows/run.yml", "jobs:\n  a:\n    steps:\n      - run: sh tools/run.sh\n"))
_rj("24 a workflow removed that alone ran a required script", rm(".github/workflows/run.yml"), 1, "now fail, e.g. tools/run.sh::<script> [F7]", main=_only)
_mark = os.path.join(tempfile.mkdtemp(), "ran")
_rj("25 new gate code is never run, and the result says that it was not judged", write("kit/migration/migration_gate.py", f"open({_mark!r}, 'w').write('x')\nraise SystemExit(0)\n"), 0, "NOT EVALUATED: 1 changed code file(s)")
_rj("26 new gate code does not carry a regressing ruling through", seq(_bad, write("kit/migration/migration_gate.py", f"open({_mark!r}, 'w').write('x')\n")), 1, "now fail, e.g. " + _SC, "NOT EVALUATED: 1 changed")
check("RJ 25, 26 the candidate's gate code left no mark", not os.path.exists(_mark))
_drop = jedit(_REQ, lambda d: {"required": [x for x in d["required"] if x["identity"] != _SC]})
_rj("27 a new required set is said to be not judged", _drop, 0, "NOT EVALUATED: the required set changes")
_rj("28 a required set without the unit does not hide the unit's regression", seq(_bad, _drop), 1, "now fail, e.g. " + _SC, "NOT EVALUATED: the required set changes")
_rj("29 an ordinary ruling claims nothing about code or the required set", lambda c: _rulings(c, lambda d: {**d, "HG-N": {}}), 0, "defects 0 → 0", absent=("NOT EVALUATED",))

# ---------------------------------------------------------------- PR-42: files of one name in several packages (in_packages)
_N = {k: '{"n": %d}\n' % k for k in range(1, 6)}
_V1, _V2 = "x = 1\n", "x = 2\n"
_IPK = {"Pkg_1": {"N.json": _N[1], "v.py": _V1}, "Pkg_2": {"Top/N.json": _N[2], "Top/v.py": _V2},
        "Pkg_3": {"a/N.json": _N[1], "b/t.txt": "t\n"},           # a/N.json: two top folders, so not N.json's own place
        "Pkg_4": {"N.json": _N[3], "u.txt": "u\n"}, "Pkg_5": {"N.json": _N[4], "w.txt": "w\n"}, "Pkg_6": {"N.json": _N[5], "z.txt": "z\n"}}
_IN, _IV, _IO, _IX = "N.json::<artifact>", "v.py::<module>", "Four/N.json::<artifact>", "Five/N.json::<artifact>"
_mod = lambda b: G.enumerate_defs(b.encode())["<module>"][0]
_PLN = {"Pkg_1/N.json": "version " + sha(_N[1]), "Pkg_2/Top/N.json": "version " + sha(_N[2]), "Pkg_4/N.json": "requirement " + _IO,
        "Pkg_5/N.json": "excluded " + _IX, "Pkg_6/N.json": "unregistered " + sha(_N[5])}
_PLV = {"Pkg_1/v.py": "version " + _mod(_V1), "Pkg_2/Top/v.py": "version " + _mod(_V2)}
_IPR = {_IN: _PLN, _IV: _PLV}
_IEX = {"identity": _IX, "ruling_id": "HG-X", "ruling_sha256": "a" * 64, "change_sha256": "b" * 64}


def _ip_index():
    return {"schema": G.PACKAGES_SCHEMA, "root": G.PACKAGE_ROOT, "packages": [
        {"name": n, "location": f"o.zip!{n}.zip", "zip_sha256": "a" * 64, "members": [
            {"path": p, "sha256": sha(b), "size": len(b), "executable": False} for p, b in f.items()]} for n, f in _IPK.items()]}


def _ip_req(edit_=None):
    def one(ident, loc, body="", cand=None):
        q, art = ident.split("::")[1], ident.endswith("<artifact>")
        return {"owner": "fixture", "superseded_sha256": [], "executable": False, "identity": ident, "path": ident.split("::")[0], "qualname": q,
                "kind": "artifact" if art else "module", "artifact": art, "body_sha256": body, "central_location": f"o.zip!{loc}",
                **({"ambiguous_candidates": cand} if cand else {})}
    q = [one(_IN, "Pkg_1.zip!N.json", cand=[sha(_N[1]), sha(_N[2])]), one(_IV, "Pkg_2.zip!Top/v.py", cand=[_mod(_V1), _mod(_V2)]),
         one("t.txt::<artifact>", "Pkg_3.zip!b/t.txt", sha("t\n")), one("a/N.json::<artifact>", "Pkg_3.zip!a/N.json", sha(_N[1])), one(_IO, "Pkg_4.zip!N.json", sha(_N[3])),
         one(_IX, "Pkg_5.zip!N.json", sha(_N[4])), one("z.txt::<artifact>", "Pkg_6.zip!z.txt", sha("z\n"))]
    if edit_:
        edit_({x["identity"]: x for x in q})
    return q


def _ip(given=None, mutate=None, more=None, edit_=None, index=True, excl=(), rulings=None):
    root = tempfile.mkdtemp()
    try:
        for n, f in _IPK.items():
            build(root, {f"{G.PACKAGE_ROOT}{n}/{p}": b for p, b in f.items()})
        if mutate:
            mutate(root)
        rl = {"HG-X": {"sha256": "a" * 64, "covers": [_IX], "change_sha256": "b" * 64}, **(more or {})}
        if rulings is None:
            rl["HG-I"] = {"in_packages": _IPR if given is None else given[0]}
        rep = G.gate(_ip_req(edit_), [_IEX, *excl], rl, root, _ip_index() if index else None)
        _ip.rep = rep
        return {f["identity"]: (G.CLASSES.index(f["class"]) + 1, f["evidence"]) for f in rep["failures"]}
    except ValueError as e:
        return str(e)
    finally:
        shutil.rmtree(root)


_at = lambda p, b: lambda r: build(r, {p: b})
_out = lambda p: lambda r: os.remove(os.path.join(r, p))
_K = G.PACKAGE_ROOT
_c = _ip(rulings=0)
check("IP01 without the ruling both are defects (F3), and no gap is reported", {k: v[0] for k, v in _c.items()} == {_IN: 3, _IV: 3} and "unregistered" not in _ip.rep, str(_c))
_c = _ip()
check("IP02 with it both are satisfied, and the unregistered file is reported as open", _c == {} and _ip.rep["unregistered"] == [_K + "Pkg_6/N.json"], str(_c))
check("IP02 ...and the ratchet prints it", f"REGISTER GAP (open): not recorded in the register: {_K}Pkg_6/N.json" in _RT.package_lines(_ip.rep)
      and not any("REGISTER GAP" in x for x in _RT.package_lines({**_ip.rep, "unregistered": []})))
def _gaps_shown():                                              # a RULING PR that names a gap says so, and does not fail for it
    keep = _RT.G.gate, _RT.HERE
    _RT.G.gate, _RT.HERE = lambda *a, **k: {**_ip.rep}, _here
    root = tempfile.mkdtemp()
    try:
        for n in ("EXCLUSIONS.json", "RULINGS.json"):
            build(root, {"kit/migration/" + n: "{}"})
        return _RT.judge_ruling(root, [])
    finally:
        _RT.G.gate, _RT.HERE = keep
        shutil.rmtree(root)


_ip()
_c = _gaps_shown()
check("IP02 ...and a ruling PR shows it", f"REGISTER GAP (open): not recorded in the register: {_K}Pkg_6/N.json" in _c[1], str(_c))
check("IP03 the ruling reaches only what it names", set(_ip(({_IN: _PLN},))) == {_IV} and set(_ip(({_IV: _PLV},))) == {_IN})
for _l, _m, _i, _want in (
        ("a version is altered", _at(_K + "Pkg_1/N.json", "9"), _IN, [f"{_K}Pkg_1/N.json=" + sha("9")]),
        ("a version is gone", _out(_K + "Pkg_2/Top/N.json"), _IN, [f"{_K}Pkg_2/Top/N.json=ABSENT"]),
        ("two versions have changed places", seq(_at(_K + "Pkg_1/N.json", _N[2]), _at(_K + "Pkg_2/Top/N.json", _N[1])), _IN,
         [f"{_K}Pkg_1/N.json=" + sha(_N[2]), f"{_K}Pkg_2/Top/N.json=" + sha(_N[1])]),
        ("the other requirement's file is altered", _at(_K + "Pkg_4/N.json", "9"), _IN, [f"{_K}Pkg_4/N.json=" + sha("9")]),
        ("the excluded requirement's file is altered", _at(_K + "Pkg_5/N.json", "9"), _IN, [f"{_K}Pkg_5/N.json=" + sha("9")]),
        ("the unregistered file is altered", _at(_K + "Pkg_6/N.json", "9"), _IN, [f"{_K}Pkg_6/N.json=" + sha("9")]),
        ("the unregistered file is gone", _out(_K + "Pkg_6/N.json"), _IN, [f"{_K}Pkg_6/N.json=ABSENT"]),
        ("the unregistered file is one that a requirement has", _at(_K + "Pkg_6/N.json", _N[3]), _IN, [f"{_K}Pkg_6/N.json=" + sha(_N[3])]),
        ("the unregistered file is a version of this very identity", _at(_K + "Pkg_6/N.json", _N[1]), _IN, [f"{_K}Pkg_6/N.json=" + sha(_N[1])]),
        ("module code is altered", _at(_K + "Pkg_2/Top/v.py", "x = 9\n"), _IV, [f"{_K}Pkg_2/Top/v.py=" + _mod("x = 9\n")]),
        ("module code no longer parses", _at(_K + "Pkg_1/v.py", "x = (\n"), _IV, [f"{_K}Pkg_1/v.py=ABSENT"]),
        ("a right copy stands outside the packages, in layer1", _at("layer1/N.json", _N[1]), _IN, ["layer1/N.json=outside the packages"]),
        ("a wrong copy stands outside the packages, in kit/layer1", _at("kit/layer1/v.py", "x = 7\n"), _IV, ["kit/layer1/v.py=outside the packages"]),
        ("a copy stands at the root", _at("N.json", _N[2]), _IN, ["N.json=outside the packages"])):
    _c = _ip(mutate=_m)
    if "Pkg_4" in str(_want):
        _c = {k: v for k, v in _c.items() if k != _IO} if isinstance(_c, dict) else _c     # that requirement fails too, as before
    check(f"IP04 {_l}: this one is a defect", _c == {_i: (3, sorted(_want))}, str(_c))
_c = _ip(mutate=lambda r: (os.rename(os.path.join(r, _K + "Pkg_2/Top/N.json"), os.path.join(r, "z")), os.symlink("../../../../../z", os.path.join(r, _K + "Pkg_2/Top/N.json"))))
check("IP05 a link to the right bytes does not count", isinstance(_c, dict) and set(_c) == {_IN}, str(_c))
for _bad in (None, [], {}, "", "x", 0, 1, True, [_IN], {_IN: None}, {_IN: []}, {_IN: "version"}, {_IN: {**_PLN, "Pkg_1/N.json": None}}, {_IN: {**_PLN, "Pkg_1/N.json": ["version"]}}):
    _c = _ip((_bad,))
    check(f"IP06 malformed in_packages {json.dumps(_bad)[:60]} is refused", isinstance(_c, str) and "must map identities to objects" in _c, str(_c))
_word = lambda d, p="Pkg_1/N.json": ({_IN: {**_PLN, p: d}},)
for _l, _want, _k in (
        ("an unknown identity", "not a requirement with several versions", {"given": ({"nope::<artifact>": _PLN},)}),
        ("a requirement with one version", "not a requirement with several versions", {"given": ({_IO: {}},)}),
        ("a requirement with one candidate", "not a requirement with several versions", {"edit_": lambda q: q[_IN].update(ambiguous_candidates=[sha(_N[1])])}),
        ("a function", "neither a file nor module-level code", {"edit_": lambda q: q[_IV].update(qualname="f", kind="def")}),
        ("an executable", "must be executable", {"edit_": lambda q: q[_IN].update(executable=True)}),
        ("the same identity in two rulings", "already decided", {"more": {"HG-J": {"in_packages": {_IN: _PLN}}}}),
        ("an identity with a version ruling", "already decided", {"more": {"HG-J": {"versions": {_IN: sha(_N[1])}}}}),
        ("an identity with a placement", "already decided", {"more": {"HG-J": {"placements": {_IN: "n.json"}}}}),
        ("an identity that is excluded", "already decided", {"excl": [{**_IEX, "identity": _IN}]}),
        ("no package index", "needs the package index", {"index": False}),
        ("a place without a disposition", "a place without a disposition", {"given": ({_IN: {p: d for p, d in _PLN.items() if p != "Pkg_6/N.json"}},)}),
        ("a place that is in no package", "a disposition without a place: Pkg_9/N.json", {"given": ({_IN: {**_PLN, "Pkg_9/N.json": "unregistered " + sha("x")}},)}),
        ("a place that is not its own", "a disposition without a place: Pkg_3/a/N.json", {"given": ({_IN: {**_PLN, "Pkg_3/a/N.json": "version " + sha(_N[1])}},)}),
        ("a version called another requirement's file", "does not record", {"given": _word("requirement " + _IO)}),
        ("a version called a copy", "has no place", {"given": _word("copy " + _IO)}),
        ("this identity called the owner of a version", "does not record", {"given": _word("requirement " + _IN)}),
        ("a version called unregistered", "has no place", {"given": _word("unregistered " + sha(_N[1]))}),
        *((f"the disposition {_d[:44]!r}", "not a disposition", {"given": _word(_d, _p)}) for _d, _p in (
            ("version " + "0" * 64, "Pkg_1/N.json"), ("version", "Pkg_1/N.json"), ("", "Pkg_6/N.json"), ("unknown", "Pkg_6/N.json"), ("Unregistered", "Pkg_6/N.json"),
            ("unregistered " + _IO, "Pkg_6/N.json"), ("unregistered", "Pkg_6/N.json"), ("unregistered " + "A" * 64, "Pkg_6/N.json"), ("copy " + sha(_N[1]), "Pkg_6/N.json"), ("requirement nope::<artifact>", "Pkg_4/N.json"), ("copy nope::<artifact>", "Pkg_6/N.json"), ("copy " + _IN, "Pkg_6/N.json"), ("copy", "Pkg_6/N.json"),
            ("requirement " + _IX, "Pkg_5/N.json"), ("excluded " + _IO, "Pkg_4/N.json"), ("excluded nope", "Pkg_5/N.json"), ("requirement", "Pkg_4/N.json")))):
    _c = _ip(**_k)
    check(f"IP07 refused: {_l}", isinstance(_c, str) and _want in _c, str(_c))
_rec, _not = "the register records", "the register does not record"
for _l, _d, _p, _want in (
        ("another requirement's file is given to the wrong one", "requirement t.txt::<artifact>", "Pkg_4/N.json", f"{_not} t.txt::<artifact>"),
        ("an unrecorded file is given to a requirement", "requirement " + _IO, "Pkg_6/N.json", f"{_not} {_IO}"),
        ("another requirement's file is called unregistered", "unregistered " + sha(_N[3]), "Pkg_4/N.json", f"{_rec} {_IO}"),
        ("another requirement's file is called a copy", "copy t.txt::<artifact>", "Pkg_4/N.json", f"{_rec} {_IO}"),
        ("another requirement's file is called a copy of itself", "copy " + _IO, "Pkg_4/N.json", f"{_rec} {_IO}"),
        ("another requirement's file is called a version", "version " + sha(_N[1]), "Pkg_4/N.json", f"{_rec} {_IO}"),
        ("an excluded requirement's file is called unregistered", "unregistered " + sha(_N[4]), "Pkg_5/N.json", f"{_rec} {_IX}"),
        ("an unrecorded file is called excluded", "excluded " + _IX, "Pkg_6/N.json", f"{_not} {_IX}")):
    _c = _ip(_word(_d, _p))
    check(f"IP08 refused: {_l}", isinstance(_c, str) and _want in _c, str(_c))
_c = _ip(_word("version " + sha(_N[1]), "Pkg_6/N.json"))
check("IP08 an unregistered file is called a version: a defect", _c.get(_IN) == (3, [f"{_K}Pkg_6/N.json=" + sha(_N[5])]), str(_c))
# B-PR42-R1-01, ownership ambiguity: two requirements have the same bytes. The recorded place decides, not the bytes.
_TW = "loose/N.json::<artifact>"
_twin = lambda q: q["a/N.json::<artifact>"].update(identity=_TW, path="loose/N.json", central_location="loose/N.json", body_sha256=sha(_N[3]))
_c = _ip(edit_=_twin)
check("IP13 a twin with the same bytes changes nothing for the right owner", isinstance(_c, dict) and _IN not in _c, str(_c))
_c = _ip(_word("requirement " + _TW, "Pkg_4/N.json"), edit_=_twin)
check("IP13 ...and the twin is refused as the owner", isinstance(_c, str) and f"{_not} {_TW}" in _c, str(_c))
_c = _ip(_word("copy " + _TW, "Pkg_4/N.json"), edit_=_twin)
check("IP13 ...and the place cannot be called a copy of the twin", isinstance(_c, str) and f"{_rec} {_IO}" in _c, str(_c))
# B-PR42-R1-01, provenance continuity: a place that the register does not record, with bytes that it records elsewhere.
_cp6 = _word("copy " + _IO, "Pkg_6/N.json")
_c = _ip(_cp6, mutate=_at(_K + "Pkg_6/N.json", _N[3]))
check("IP14 an explicit mapping to the recorded place satisfies, and stays open", _IN not in _c and _ip.rep["unregistered"] == [f"{_K}Pkg_6/N.json (the bytes of {_IO})"], str(_c))
_c = _ip(_cp6)
check("IP14 ...but not with other bytes", _c.get(_IN) == (3, [f"{_K}Pkg_6/N.json=" + sha(_N[5])]), str(_c))
_c = _ip(_word("unregistered " + sha(_N[3]), "Pkg_6/N.json"), mutate=_at(_K + "Pkg_6/N.json", _N[3]))
check("IP14 ...and such bytes cannot be called unregistered: their requirement must be named", isinstance(_c, dict) and _IN in _c, str(_c))
_c = _ip(_word("copy " + _IV, "Pkg_6/N.json"), edit_=lambda q: q[_IV].update(ambiguous_candidates=[sha(_N[5]), _mod(_V2)]))
check("IP09 a file is not given to module code that happens to have its hash", isinstance(_c, dict) and _IN in _c, str(_c))
_c = _ip(edit_=lambda q: q["z.txt::<artifact>"].update(identity="v2.py::<module>", artifact=False, qualname="<module>", kind="module", central_location="o.zip!Pkg_6.zip!N.json"))
check("IP09 module code recorded at a file's place does not own the file", isinstance(_c, dict) and _IN not in _c, str(_c))
_two = "Six/N.json::<artifact>"
_req2 = lambda q: q["z.txt::<artifact>"].update(identity=_two, path="Six/N.json", central_location="o.zip!Pkg_6.zip!N.json", body_sha256="", ambiguous_candidates=[sha(_N[5]), "f" * 64])
_c = _ip(_word("requirement " + _two, "Pkg_6/N.json"), edit_=_req2)
check("IP10 a requirement with several versions owns each of them", isinstance(_c, dict) and _IN not in _c, str(_c))
_c = _ip(_word("requirement " + _two, "Pkg_6/N.json"), edit_=_req2, more={"HG-J": {"versions": {_two: "f" * 64}}})
check("IP10 ...and only the ruled one after a version ruling", isinstance(_c, dict) and _IN in _c, str(_c))
_cp = _cli({"in_packages": None})
check("IP11 the gate itself stops (exit 2) on a null in_packages", _cp.returncode == 2 and "in_packages" in _cp.stderr, _cp.stderr[-120:])
# What the shipped rulings say about package ownership, against the register's own record of where each version was found.
_loc = {p["name"]: p["location"] for p in G.strict_json(os.path.join(_here, "PACKAGES.json"))["packages"]}
_seen = {a["identity"]: a["candidates"] for a in G.strict_json(os.path.join(_here, "REGISTER_REPORT_488bbf9.json"))["ambiguous"]}
_says = lambda i, p, d: _loc[p.split("/")[0]] + "!" + p.split("/", 1)[1] in _seen[i][d.split(" ")[1]]["locations"]
_own = [(i, p, d) for r in _rl.values() for i, v in r.get("in_packages", {}).items() for p, d in v.items() if d.startswith("version ")]
check("IP12 each version stands where the register found it", all(_says(*x) for x in _own), str([x for x in _own if not _says(*x)][:2]))
_any = next((i, v) for i, c in _seen.items() for v, k in c.items() if any(l.rsplit("!", 1)[0] in _loc.values() for l in k["locations"]))
_n, _m = next((n, l.rsplit("!", 1)[1]) for l in _seen[_any[0]][_any[1]]["locations"] for n, z in _loc.items() if l.rsplit("!", 1)[0] == z)
check("IP12 ...and that test tells a right place from a wrong one", _says(_any[0], f"{_n}/{_m}", "version " + _any[1]) and not _says(_any[0], f"{_n}/x{_m}", "version " + _any[1]))

n, bad = len(results), results.count(False)
print(f"{n - bad}/{n} self-tests passed")
sys.exit(1 if bad else 0)
