"""Mutation tests for migration_gate.py: the baseline passes, and each of Seat B's 12 mutations fails in its own
class. Run: python3 -I -B test_migration_gate.py"""
import hashlib, importlib.util, json, os, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("g", os.path.join(HERE, "migration_gate.py"))
G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)

CORE = '''def add(a, b):
    return a + b


def scale(x, k):
    return x * k


class Meter:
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
TEST = '''from pkg.core import add


def test_add():
    assert add(2, 3) == 5
'''
FILES = {
    "pkg/core.py": CORE,
    "pkg/__init__.py": "",
    "main.py": "from pkg.core import add, scale, Meter\nprint(add(1, 2), scale(2, 3), Meter().read(1))\nfrom pkg.core import decorated, outer, cond_f\nprint(decorated(1), outer(1), cond_f())\n",
    "tests/test_core.py": TEST,
    "tools/run.sh": "#!/bin/sh\npython3 main.py\n",
    "Makefile": "check:\n\tsh tools/run.sh && python3 -m pytest tests/test_core.py\n",
    "contracts/meter.schema.json": '{"type": "object"}\n',
    "data/table.bin": "0123456789\n",
}


def sha(s):
    return hashlib.sha256(s.encode() if isinstance(s, str) else s).hexdigest()


def build(root, files):
    for rel, body in files.items():
        p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(body)


def required(root):
    req = []
    for rel in ("pkg/core.py", "tests/test_core.py", "tools/run.sh"):
        u, _ = G.units(os.path.join(root, rel))
        for q, (b, a, _) in u.items():
            kind = "script" if q == "<script>" else "def"
            req.append({"identity": f"{rel}::{q}", "path": rel, "qualname": q, "kind": kind, "owner": "fixture",
                        "body_sha256": b, "ast_sha256": a, "superseded_sha256": [], "artifact": False})
    for rel, kind in (("contracts/meter.schema.json", "schema"), ("data/table.bin", "data")):
        req.append({"identity": f"{rel}::<artifact>", "path": rel, "qualname": "<artifact>", "kind": kind,
                    "owner": "fixture", "body_sha256": sha(FILES[rel]), "artifact": True})
    return req


def run(mutate=None, req_edit=None, excl=None, rulings=None):
    root = tempfile.mkdtemp()
    try:
        build(root, FILES)
        req = required(root)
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


def rm(rel):
    return lambda root: os.remove(os.path.join(root, rel))


def move(src, dst):
    def f(root):
        d = os.path.join(root, dst); os.makedirs(os.path.dirname(d), exist_ok=True); shutil.move(os.path.join(root, src), d)
        for r in ("main.py", "tests/test_core.py"):
            p = os.path.join(root, r); s = open(p).read(); open(p, "w").write(s.replace("pkg.core", "other.misc"))
    return f


OLD_SCALE = "def scale(x, k):\n    return x * k"
cases = [
    ("baseline", {}, None),
    ("M1 required function deleted", {"mutate": edit("pkg/core.py", OLD_SCALE + "\n", "")}, 1),
    ("M2 required module deleted", {"mutate": rm("pkg/core.py")}, 2),
    ("M3 unauthorized body change", {"mutate": edit("pkg/core.py", "return x * k", "return x * k + 1")}, 3),
    ("M4 required artifact deleted", {"mutate": rm("data/table.bin")}, 4),
    ("M5 exclusion without valid ruling", {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-X",
                                                      "ruling_sha256": "0" * 64, "change_sha256": "1" * 64}],
                                            "mutate": edit("pkg/core.py", OLD_SCALE + "\n", "")}, 5),
    ("M6 identical body in unrelated module", {"mutate": move("pkg/core.py", "other/misc.py")}, 6),
    ("M7 present but disconnected", {"mutate": edit("main.py", "from pkg.core import add, scale, Meter\nprint(add(1, 2), scale(2, 3), Meter().read(1))",
                                                            "from pkg.core import add, Meter\nprint(add(1, 2), Meter().read(1))")}, 7),
    ("M8 required schema deleted", {"mutate": rm("contracts/meter.schema.json")}, 8),
    ("M9 required shell script deleted", {"mutate": rm("tools/run.sh")}, 9),
    ("M10 test replaced with unconditional success", {"mutate": edit("tests/test_core.py",
                                                                     "assert add(2, 3) == 5", "assert True")}, 10),
    ("M11 superseded historical version substituted",
     {"mutate": edit("pkg/core.py", "return x * k", "return k * x"),
      "req_edit": lambda req: [r.update(superseded_sha256=[G.sha(b"def scale(x, k):\n    return k * x")])
                               for r in req if r["qualname"] == "scale"]}, 11),
    ("M12 approval reference mismatched to the change",
     {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-1", "ruling_sha256": "a" * 64,
                "change_sha256": "b" * 64}],
      "rulings": {"HG-1": {"sha256": "a" * 64, "covers": ["pkg/core.py::add"], "change_sha256": "c" * 64}},
      "mutate": edit("pkg/core.py", OLD_SCALE + "\n", "")}, 12),
    ("N1 nested function changed", {"mutate": edit("pkg/core.py", "return m + 1", "return m + 2")}, 3),
    ("N2 conditional duplicate definition removed", {"mutate": edit("pkg/core.py", "else:\n    def cond_f():\n        return 2\n", "")}, 1),
    ("N3 decorator changed", {"mutate": edit("pkg/core.py", "@deco\ndef decorated", "@deco\n@deco\ndef decorated")}, 3),
    ("N4 module only outside Zero's placement roots", {"mutate": lambda root: (os.makedirs(os.path.join(root, "candidates/c1/pkg"), exist_ok=True),
                                                                     shutil.move(os.path.join(root, "pkg/core.py"), os.path.join(root, "candidates/c1/pkg/core.py")))}, 6),
    ("valid ruling excludes cleanly",
     {"excl": [{"identity": "pkg/core.py::scale", "ruling_id": "HG-2", "ruling_sha256": "d" * 64,
                "change_sha256": "e" * 64}],
      "rulings": {"HG-2": {"sha256": "d" * 64, "covers": ["pkg/core.py::scale"], "change_sha256": "e" * 64}},
      "mutate": lambda root: [edit("pkg/core.py", OLD_SCALE + "\n", "")(root),
                              edit("main.py", "from pkg.core import add, scale, Meter\nprint(add(1, 2), scale(2, 3), Meter().read(1))",
                                   "from pkg.core import add, Meter\nprint(add(1, 2), Meter().read(1))")(root)]}, None),
]

# enumeration covers nested, conditional and duplicate definitions
_root = tempfile.mkdtemp(); build(_root, FILES)
_ids = {r["qualname"] for r in required(_root)}; shutil.rmtree(_root)
for want in ("outer", "outer.inner", "cond_f", "cond_f#2", "decorated", "Meter.read"):
    assert want in _ids, f"enumeration missed {want}: {sorted(_ids)}"
print("PASS  enumeration covers nested, conditional, duplicate and decorated definitions")
# empty required set refuses to pass
try:
    G.gate([], [], {}, tempfile.gettempdir()); print("FAIL  empty required set passed"); _empty_ok = False
except ValueError:
    print("PASS  empty required set refused"); _empty_ok = True
# ratchet comparison
spec2 = importlib.util.spec_from_file_location("r", os.path.join(HERE, "gate_ratchet.py"))
R = importlib.util.module_from_spec(spec2); spec2.loader.exec_module(R)
H = {n: "a" * 64 for n in R.FILES}
base = {"total": 2, "sha256": dict(H), "failing": {"m::f": "F2 x", "m::g": "F7 y"}}
rep = lambda failing, by: {"failures": [{"identity": i, "class": c} for i, c in failing.items()], "by_class": by}
ratchet_cases = [
    ("R1 unchanged", rep(base["failing"], {"a": 2}), H, False),
    ("R2 required set edited", rep(base["failing"], {"a": 2}), {**H, R.FILES[0]: "b" * 64}, True),
    ("R3 satisfied requirement regresses while total falls", rep({"m::h": "F3 z"}, {"a": 1}), H, True),
    ("R4 total rises", rep({**base["failing"]}, {"a": 3}), H, True),
    ("R5 class moves F2→F7 (still failing), total same", rep({"m::f": "F7 y", "m::g": "F7 y"}, {"a": 2}), H, False),
    ("R6 rulings changed (note only)", rep(base["failing"], {"a": 2}), {**H, R.FILES[2]: "c" * 64}, False),
]
_r_ok = 0
for name, rp, hs, want_reg in ratchet_cases:
    reg, notes = R.compare(base, rp, hs)
    ok = bool(reg) == want_reg; _r_ok += ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: regressions={len(reg)} notes={len(notes)}")

bad = 0 if (_empty_ok and _r_ok == len(ratchet_cases)) else 1
for name, kw, cls in cases:
    rep = run(**kw)
    want = "PASS" if cls is None else "FAIL"
    got_cls = {k for k, v in rep["by_class"].items() if v}
    hit = (cls is None and not got_cls) or (cls is not None and got_cls == {G.CLASSES[cls - 1]})
    ok = rep["result"] == want and hit
    bad += not ok
    got = {k: v for k, v in rep["by_class"].items() if v}
    print(f"{'PASS' if ok else 'FAIL'}  {name}: gate={rep['result']} classes={got}")
n_all = len(cases) + len(ratchet_cases) + 2
print(f"{n_all - bad}/{n_all} gate self-tests passed ({len(cases)} gate cases, {len(ratchet_cases)} ratchet cases, enumeration, empty set)")
sys.exit(1 if bad else 0)
