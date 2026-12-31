#!/usr/bin/env python3
"""Slim Zero verification kit.

Run from the Zervan-Zero repository root:

    python3 -I -B kit/verify_slim.py            # layer 1 + kit + core + manifest pins
    python3 -I -B kit/verify_slim.py --stress N # also run the AC-09 concurrency test N times (default off)
    python3 -I -B kit/verify_slim.py --r8-zip <Zero R1 archive>  # also check the archive against the R8 manifest

What it does (each step prints PASS or FAIL; the first FAIL stops with exit 1):
  1. Integrity: every file under layer1/ and kit/ matches kit/SLIM_SHA256SUMS.txt, and no file is present
     that the list does not name (no silent additions).
  2. Assembly: layer1/ and kit/layer1/ are copied together into a temporary directory. They never share a
     path. Nothing in the repository is written.
     No two paths may differ only in letter case (kit/tools/check_names.py), in the repository or in the assembled copy.
     The 52 Central files put back on 2026-12-29 and 2026-12-31 are compared with Central's, and those that can be used are used
     (kit/tools/test_restored_files.py). Two scripts among them are never run or imported.
     What each of them is used for, and what is open, is checked against kit/wiring/WIRING.tsv (kit/wiring/test_wiring.py).
  2b. Pinned evidence: every SHA-256 file pin in the JSON records resolves to the pinned bytes, or is
     listed with its reason in kit/PINNED_EVIDENCE_RECORD.json (kit/tools/check_pinned_evidence.py).
  3. A synthetic single-commit Git context is created for the copy (disclosed substitution: the layer ships
     without Git history; several gates use `git ls-files`; tests that need history run in 3b and 3c instead).
  3b. Bound history: the v40 control plane's contract is bound to a v39 commit. The tests in HISTORY_TESTS run in a second,
     separate copy that holds the 16 Git objects of kit/bound_history/ and names that commit `origin/main` (disclosed
     substitution). They qualify the control plane against its historical contract. They do not show that it activates on
     Zero's own main branch: it must refuse that, and this step checks that it does.
  3c. Release moments: 67 tests that describe the v41 and v42 releases run in complete copies of the old tree at the four
     commits they describe (kit/tools/release_moments.py, kit/release_moments/; disclosed substitution). They qualify the
     history of those releases, not how Zero behaves today.
  4. Read-only gates, `make check`, and the active release-authority validator.
  5. Layer 1 harnesses.
  6. Qualified regression: every test in kit/QUALIFIED_TESTS.json passes.
  7. Core: the Zero core package's own verifier passes, and every core file equals, byte for byte, the
     member of the R8-pinned Zero R1 archive listed in kit/CORE_R8_PIN.txt. With `--r8-zip <archive>`, the
     archive itself is also checked against the frozen R8 manifest and the core tree (kit/tools/verify_zero.py).
  8. No bytecode written or changed: compiled Python files are compared before and after the run, so a package
     that ships its own is accepted and its files stay checked. Repository unchanged after the run. Both comparisons
     cover each entry's type, permissions and content, and never follow symbolic links.
     Compiled files count as files everywhere here: one that is not in SLIM_SHA256SUMS.txt fails step 1. So does
     anything that is not a regular file or a folder, such as a symbolic link.
Every path this verifier trusts by name (its own location, layer1/, kit/, core/, the candidates, each checksum list and
every file named in one) must be a real file or folder, reached through real folders only. It is checked with lstat before
anything is listed or read: a link is refused without touching what it points to.
The PQC R8 and Genesis Transport R3 candidates are qualified by their own run_qualification.py
(see .github/workflows/); they are frozen units and are checked here only for SHA256SUMS integrity.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(__file__).resolve().parent
REPO = KIT.parent
LAYER = REPO / "layer1"
KIT_LAYER = KIT / "layer1"
CORE = REPO / "core" / "ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01"
CANDIDATES = [REPO / "candidates" / "pqc-r8", REPO / "candidates" / "genesis-transport-r3"]

GATES = [
    ("version-reference inventory (read-only)", ["tools/regenerate_version_references.py", "--check"]),
    ("R1-B version identity", ["tools/validate_version_identity.py"]),
    ("middleware admission", ["tools/validate_middleware_admission.py"]),
    ("flow-math admission", ["tools/validate_flow_math_admission.py"]),
    ("AC-06 authority transition", ["tools/validate_authority_transition.py"]),
    ("R6-M fresh reader", ["tools/validate_fresh_reader.py"]),
    ("active release authority", ["scripts/validate_active_release_authority.py"]),
]

HARNESSES = [
    ("observer functional suites", ["tests/observers/functional/run_observer_functional_tests.py"]),
    ("observer capability validator", ["tools/observers/validate_observer_capabilities.py"]),
    ("observer operation validator", ["tools/observers/validate_observer_operation.py", "--self-test"]),
    ("observer completeness validator", ["tools/observers/completeness/validate_observer_restoration.py"]),
    ("beagle gate0 contract check", ["verification/run_beagle_gate0_middleware_telemetry.py"]),
    ("middleware revision2 validator", ["verification/middleware_revision2/validate.py"]),
    ("middleware revision2 frozen validator", ["freeze/middleware/revision2/verification/middleware_revision2/validate.py"]),
    ("duck middleware 100k stress", ["verification/validate_chat_middleware_duck_100000.py"]),
]

# Qualified tests that need the bound history (3b). They run there and nowhere else, each once and in a process of its own.
HISTORY = KIT / "bound_history"
CONTRACTS = "candidate/v40/contracts"
VALIDATORS = ("candidate/v40/tools/validate_operational_contract.py", "candidate/v40/tools/validate_control_plane.py")
HISTORY_TESTS = (
    "test_v40_control_plane_audit_units.ControlPlaneAuditUnits.",
    "test_v40_candidate_control_plane.ControlPlaneAcceptanceFixtures.",       # a final dot: the whole class
    *("test_v40_candidate_continuity.StructuredThirdsMarkerFixtures.test_" + n for n in (
        "fixture_17_structured_repeating_one_third_terminates_and_requires_scar",
        "fixture_18_structured_repeating_two_thirds_terminates_and_requires_scar",
        "fixture_19_normal_numeric_one_third_does_not_trigger",
        "fixture_20_free_form_prose_does_not_trigger",
        "fixture_22_unknown_thirds_condition_terminates_without_fabrication")),
    *("test_v40_candidate_controls.OperationalContractTests.test_" + n for n in (
        "active_contract_is_bound_to_current_canonical_head",
        "contract_rejects_canonical_hash_drift",
        "historical_contract_is_not_reclassified_as_active",
        "historical_wave0_contract_remains_immutable_and_bound")),
)

# Where each qualified test folder takes its code from: one folder per scope, and nowhere else inside the tree. "" is Zero's
# assembled root, without the package copies and stages inside it; a stage's own folder means its tests judge the stage's own
# packages. A Python file of the tree outside its scope is stopped before it runs. A scope without an entry fails.
SCOPES = {
    "": "",
    "candidate/v42/tests": "",
    "packages/Zervan_Qualified_Math_Canon_Candidate/candidate/tests": "",
    "stage/azimuth_osprey/tests": "stage/azimuth_osprey",
    "tests": "",
}

RUNNER = r'''
import functools, importlib, inspect, io, json, os, stat, sys, unittest
root, start, qfile, out, base = sys.argv[1:6]      # base: the one folder this scope's code comes from (SCOPES)
root = os.path.realpath(root); home = os.path.join(root, start) if start else root
base = os.path.join(root, base) if base else root
os.chdir(root); sys.path[:0] = [home] if home == base else [home, base]
want = set(json.load(open(qfile))[start])
def inside(folder, p): return p == folder or p.startswith(folder + os.sep)
def allowed(p):
    if not inside(root, p) or (home != root and inside(home, p)): return True   # at the top level, home is the whole tree
    return inside(base, p) and not (base == root and any(inside(os.path.join(root, d), p) for d in ("packages", "stage")))
stopped = []
STARTS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty"}
def watch(event, args):                            # audit hook: Python reports every code object before it runs it
    if event == "exec" and hasattr(args[0], "co_filename") and args[0].co_filename[:1] != "<":
        p = os.path.realpath(args[0].co_filename)
        if not allowed(p):
            stopped.append(p)
            raise ImportError(f"outside this test folder's import source: {p}")
    elif event in STARTS and base != root:         # what another process runs cannot be seen from here
        stopped.append(event)
        raise ImportError(f"a stage's tests may not start a process: {event}")
sys.addaudithook(watch)
def regular(p):
    try: return stat.S_ISREG(os.lstat(p).st_mode)
    except OSError: return False
def sources(folder, name):
    stem = os.path.join(folder, *name.split("."))
    return [p for p in (stem + ".py", os.path.join(stem, "__init__.py")) if regular(p)]
def own(name):                                     # the test module is loaded from its own file in this scope's folder
    m = sys.modules.get(name)
    return m is not None and [os.path.realpath(getattr(m, "__file__", None) or "")] == sources(home, name)
def provenance():                                  # every loaded module that this scope provides came from this scope
    away = stopped + [f for f in (getattr(m, "__file__", None) for m in list(sys.modules.values()))
                      if isinstance(f, str) and not allowed(os.path.realpath(f))]
    if away:
        sys.exit(f"import source: {away[0]} is outside {start or 'the root'} and {base}")
    for name, m in list(sys.modules.items()):
        found = list(dict.fromkeys(sources(home, name) + sources(base, name)))
        if found and name != "__main__" and [os.path.realpath(getattr(m, "__file__", None) or "")] != found:
            sys.exit(f"import source: {name} is {getattr(m, '__file__', None)}, expected {found}")
functions = sorted(i for i in want if i.count(".") == 1)   # module.test_name: a plain test function, not a TestCase method
suite = unittest.TestSuite()
for name in sorted({i.rsplit(".", 2)[0] for i in want if i.count(".") > 1}):   # only listed files are ever loaded
    if sources(home, name):
        suite.addTest(unittest.TestLoader().loadTestsFromModule(importlib.import_module(name)))
class F(unittest.FunctionTestCase):
    def __init__(s, name, f): super().__init__(f); s.name = name
    def id(s): return s.name
def plain(f):
    def call():
        if inspect.iscoroutinefunction(f) or inspect.isgeneratorfunction(f) or f() is not None:
            raise AssertionError("a plain test function must run to its end and return nothing")
    return call
def unrun(r): return inspect.iscoroutine(r) or inspect.isgenerator(r) or inspect.isasyncgen(r)
def finishes(f, asynchronous, only_none):          # calls f and refuses a result that shows its body did not run to the end
    def judge(r):
        if unrun(r) or (only_none and r is not None):
            raise AssertionError(f"{f.__qualname__} must run to its end" + (" and return nothing" if only_none else ""))
        return r
    if asynchronous and inspect.iscoroutinefunction(f):
        @functools.wraps(f)
        async def call(*a, **k): return judge(await f(*a, **k))
    else:
        @functools.wraps(f)
        def call(*a, **k): return judge(f(*a, **k))
    return call
def runnable(t):                                   # False: a fixture of this test would never run
    c = type(t); m = sys.modules[c.__module__]; asynchronous = isinstance(t, unittest.IsolatedAsyncioTestCase)
    shared = [getattr(c, "setUpClass"), getattr(c, "tearDownClass"), getattr(m, "setUpModule", None), getattr(m, "tearDownModule", None)]
    if any(inspect.iscoroutinefunction(f) or inspect.isgeneratorfunction(f) or inspect.isasyncgenfunction(f) for f in shared):
        return False
    if not asynchronous and (hasattr(c, "asyncSetUp") or hasattr(c, "asyncTearDown")):
        return False
    for name in ("setUp", "tearDown"):
        setattr(t, name, finishes(getattr(t, name), False, False))
    setattr(t, t._testMethodName, finishes(getattr(t, t._testMethodName), asynchronous, True))
    if not asynchronous:
        add = t.addCleanup
        t.addCleanup = lambda f, *a, **k: add(finishes(f, False, False) if hasattr(f, "__qualname__") else f, *a, **k)
    return True
for i in functions:
    m, n = i.split(".")
    if not sources(home, m):                       # not in this scope: nothing is imported, and it stays "not found"
        continue
    f = getattr(importlib.import_module(m), n, None)
    if n.startswith("test") and inspect.isfunction(f) and f.__module__ == m and own(m):
        suite.addTest(F(i, plain(f)))
provenance()
def flat(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from flat(t)
        else:
            yield t
picked = unittest.TestSuite([t for t in flat(suite) if t.id() in want and (isinstance(t, F) or own(type(t).__module__) and runnable(t))])
class R(unittest.TextTestResult):
    def __init__(s, *a, **k):
        super().__init__(*a, **k); s.st = {}
    def addSuccess(s, t): super().addSuccess(t); s.st.setdefault(t.id(), "ok")
    def addFailure(s, t, e): super().addFailure(t, e); s.st[t.id()] = "FAIL"
    def addError(s, t, e): super().addError(t, e); s.st[t.id()] = "ERROR"
    def addSkip(s, t, r): super().addSkip(t, r); s.st[t.id()] = "SKIP"
    def addSubTest(s, t, sub, e):
        super().addSubTest(t, sub, e)
        if e is not None: s.st[t.id()] = "FAIL"
r = unittest.TextTestRunner(stream=io.StringIO(), resultclass=R, verbosity=0).run(picked)
provenance()                                       # again: a test may import while it runs
json.dump(r.st, open(out, "w"))
'''

# Runs before anything else in a process of the bound-history step. Python reports each of these actions before it happens:
# writing outside the process's own scratch folder, starting anything but a Git command that only reads, and using the network
# are refused. A refusal that a test hides still fails the step (GUARD_END).
GUARD = r'''
import os, sys
scratch = os.path.realpath(os.environ["TMPDIR"]); refused = []
PATHS = {"os.mkdir": ((0, 2),), "os.rmdir": ((0, 1),), "os.remove": ((0, 1),), "os.rename": ((0, 2), (1, 3)), "os.link": ((0, 2), (1, 3)),
         "os.symlink": ((1, 2),), "os.chmod": ((0, 2),), "os.chown": ((0, 3),), "os.truncate": ((0, None),), "os.utime": ((0, 3),),
         "os.setxattr": ((0, None),), "os.removexattr": ((0, None),), "os.mkfifo": ((0, None),), "os.mknod": ((0, None),)}
READS = {"rev-parse", "show", "cat-file", "merge-base", "status"}
def full(p, fd=None):
    if isinstance(p, int): p = os.readlink(f"/proc/self/fd/{p}")
    p = os.fsdecode(p)
    if fd is not None and fd >= 0 and not os.path.isabs(p): p = os.path.join(os.readlink(f"/proc/self/fd/{fd}"), p)
    p = os.path.abspath(p)
    return os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p)) if not os.path.islink(p) else os.path.realpath(p)
def refuse(what):
    refused.append(what)
    raise PermissionError(f"refused in the bound-history step: {what}")
def within(p): return p.startswith(scratch + os.sep)
def guard(event, args):
    if event == "open":
        p, _, flags = args
        if not isinstance(p, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND):
            p = full(p)
            if p != os.devnull and not within(p): refuse(f"write {p}")
    elif event in PATHS:
        for i, fd in PATHS[event]:
            p = full(args[i], None if fd is None else args[fd])
            if not within(p): refuse(f"{event} {p}")
    elif event == "subprocess.Popen":
        words = list(args[1]) if isinstance(args[1], (list, tuple)) else [args[1]]
        if args[0] != "git" or words[0] != "git" or len(words) < 2 or words[1] not in READS or any(str(w).startswith("--o") for w in words) or args[3] is not None:
            refuse(f"process {words}")
    elif event in ("os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty", "ctypes.dlopen") or event.startswith("socket."):
        refuse(event)
sys.addaudithook(guard)
'''
GUARD_END = r'''
if refused: sys.exit("refused: " + refused[0])
'''

# Activates the untouched contract and prints what happened: ACTIVE, or the stop class and the reason.
CONTROL = r'''
import json, tempfile
from pathlib import Path
root = os.getcwd(); sys.path.insert(0, root)
from candidate.v40.runtime.control_plane import AuditInterrupted, RuntimeControlPlane
contract = json.loads(Path(root, "candidate/v40/contracts/wave1_reporting_production.operational_contract.json").read_text(encoding="utf-8"))
with tempfile.TemporaryDirectory() as ledger:
    plane = RuntimeControlPlane(contract, Path(ledger), action_handlers={a: (lambda: None) for a in contract["route"]["permitted_actions"]})
    try: plane.activate()
    except AuditInterrupted as e: print(plane.state, plane.stop_class, e)
    else: print(plane.state)
'''
VALIDATE = r'''
import runpy
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''

STRESS = r'''
import sys, os, unittest, io
root, n = sys.argv[1], int(sys.argv[2])
os.chdir(root); sys.path.insert(0, root)
mod = __import__("tests.test_ac09_atomic_canonical_state_mutation", fromlist=["x"])
name = "test_independent_writers_serialize_one_canonical_chain"
cls = [c for c in vars(mod).values() if isinstance(c, type) and issubclass(c, unittest.TestCase) and hasattr(c, name)][0]
bad = 0
for i in range(n):
    r = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(cls(name))
    bad += len(r.failures) + len(r.errors)
print(n, bad)
sys.exit(1 if bad else 0)
'''


def sha256(p: Path) -> str:
    """Hash a file. The open itself refuses a link, so one swapped in after the lstat check is not read either."""
    with open(os.open(p, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)), "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def fail(msg: str) -> None:
    print(f"FAIL  {msg}")
    raise SystemExit(1)


def ok(step: str, detail: str = "") -> None:
    print(f"PASS  {step}" + (f" — {detail}" if detail else ""))


def env() -> dict:
    e = os.environ.copy()
    e["PYTHONDONTWRITEBYTECODE"] = "1"
    e.pop("PYTHONPATH", None)
    e["GIT_CONFIG_GLOBAL"] = os.devnull
    return e


def run(cmd, cwd, timeout=1800):
    return subprocess.run(cmd, cwd=cwd, env=env(), text=True, capture_output=True, timeout=timeout)


def require(p: Path, kind: str = "file") -> None:
    """Fail unless p is a real file (or folder) reached from REPO through real folders only. Never follows a link."""
    if not p.is_relative_to(REPO):
        fail(f"outside the repository: {p}")
    parts = p.relative_to(REPO).parts
    here = REPO
    for i, part in enumerate(parts):
        here = here / part
        want = "file" if kind == "file" and i == len(parts) - 1 else "folder"
        try:
            mode = here.lstat().st_mode
        except (FileNotFoundError, NotADirectoryError):
            fail(f"missing {want}: {'/'.join(parts[:i + 1])}")
        if part == ".." or not (stat.S_ISREG(mode) if want == "file" else stat.S_ISDIR(mode)):
            fail(f"not a real {want}: {'/'.join(parts[:i + 1])}")


def require_own_location(script: str) -> None:
    """Fail when kit/ or this script is a link: REPO would then be the link's target, not the repository named."""
    named = Path(os.path.abspath(script))
    if stat.S_ISLNK(named.parent.lstat().st_mode) or stat.S_ISLNK(named.lstat().st_mode):
        fail(f"the verifier is reached through a link: {named}")


def require_roots() -> None:
    """Every folder this verifier starts from, proven real before anything at all is read."""
    for folder in (LAYER, KIT, CORE, *CANDIDATES):
        require(folder, "folder")


def walk(root: Path) -> list[Path]:
    """root and everything under it. The only place a folder is listed: root is proven real first, and rglob does not
    enter linked folders."""
    if root.is_relative_to(REPO):
        require(root, "folder")
    else:  # the assembled copy, in a temporary folder of its own
        for p in (root.parent, root):
            if not os.path.lexists(p) or not stat.S_ISDIR(p.lstat().st_mode):
                fail(f"not a real folder: {p.name}")
    return [root, *root.rglob("*")]


def tree_files(base: Path) -> list[str]:
    """Everything under base that is not a real folder, links and special files included."""
    return sorted(p.relative_to(REPO).as_posix() for p in walk(base) if not stat.S_ISDIR(p.lstat().st_mode))


def identity(p: Path) -> str:
    """Type, permissions and content of one entry. A symbolic link is described itself, never what it points to."""
    st = p.lstat()
    kind = {stat.S_IFREG: "file", stat.S_IFDIR: "folder", stat.S_IFLNK: "link"}.get(stat.S_IFMT(st.st_mode), "special")
    content = ""
    if kind == "link":
        content = os.readlink(p)
    elif kind == "file":
        try:
            content = sha256(p)
        except PermissionError:
            content = "unreadable"
    return f"{kind} {stat.S_IFMT(st.st_mode):o} {stat.S_IMODE(st.st_mode):04o} {content}"


def bytecode(root: Path) -> dict[str, str]:
    """Identity of root, of every compiled Python file under it, and of every __pycache__ folder and all it holds."""
    return {p.relative_to(root).as_posix(): identity(p) for p in walk(root)
            if p == root or p.suffix in (".pyc", ".pyo") or "__pycache__" in p.relative_to(root).parts}


def changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    return [f"{'written' if k not in before else 'removed' if k not in after else 'changed'}: {k}"
            for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)]


def check_sums(listfile: Path, root: Path, scope: list[Path]) -> int:
    require(listfile)
    have = [f for s in scope for f in tree_files(s)]
    want = {}
    for line in listfile.read_text(encoding="utf-8").splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            want[rel] = h
    have = [f for f in have if (REPO / f) != listfile]
    extra = sorted(set(have) - set(want))
    missing = sorted(set(want) - set(have))
    if extra:
        fail(f"{len(extra)} file(s) present but not listed, e.g. {extra[0]}")
    if missing:
        fail(f"{len(missing)} listed file(s) missing, e.g. {missing[0]}")
    for rel, h in want.items():
        require(root / rel)
        if sha256(root / rel) != h:
            fail(f"hash mismatch: {rel}")
    return len(want)


def check_candidate(c: Path) -> int:
    require(c / "SHA256SUMS.txt")
    m = 0
    for line in (c / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            require(c / rel)
            if sha256(c / rel) != h:
                fail(f"{c.name}: hash mismatch {rel}")
            m += 1
    return m


def history_ids(qualified: dict[str, list[str]]) -> list[str]:
    """The qualified tests that belong to the bound-history step. Every entry of HISTORY_TESTS must match at least one."""
    picked = []
    for name in HISTORY_TESTS:
        found = [i for i in qualified["tests"] if i == name or (name.endswith(".") and i.startswith(name))]
        if not found:
            fail(f"bound history: {name} is not a qualified test")
        picked += found
    return picked


def bound_commits(tree: Path) -> tuple[str, str, dict[str, list[str]]]:
    """The active binding, its candidate parent, and every v39 commit that the contracts name with the files they name in it:
    the active binding, the candidate parent (its specification) and the Wave 0 binding."""
    active, wave0 = (json.loads((tree / CONTRACTS / n).read_text(encoding="utf-8")) for n in (
        "wave1_reporting_production.operational_contract.json", "wave0_tranche1.operational_contract.json"))
    parent = [m[1] for m in (re.fullmatch(r"candidate parent binding remains ([0-9a-f]{40})", i) for i in active["invariants"]) if m]
    if len(parent) != 1:
        fail("bound history: the active contract does not name one candidate parent")
    spec = [m[1] for m in (re.fullmatch(r"reporting-production specification remains (\S+) at SHA-512 [0-9a-f]{128}", i)
                           for i in active["invariants"]) if m]
    if len(spec) != 1:
        fail("bound history: the active contract does not name one specification")
    named: dict[str, list[str]] = {parent[0]: spec}
    for c in (active, wave0):
        named.setdefault(c["canonical_binding"]["commit"], []).extend(a["path"] for a in c["canonical_binding"]["artifacts"])
    return active["canonical_binding"]["commit"], parent[0], named


def governing() -> dict[str, str]:
    """Identity of what governs the real repository: its Git settings, hooks and references, and .github/."""
    git = REPO / ".git"
    roots = [REPO / ".github", *(git / n for n in ("HEAD", "config", "packed-refs", "shallow", "info", "hooks", "refs"))]
    found = {}
    for r in roots:
        if os.path.lexists(r):
            for p in ([r, *r.rglob("*")] if stat.S_ISDIR(r.lstat().st_mode) else [r]):
                found[p.relative_to(REPO).as_posix()] = identity(p)
    return found


class History:
    """A throwaway copy of the assembled layer whose Git repository holds the bound v39 history."""

    def __init__(self, folder: Path, assembled: Path, source: Path = HISTORY) -> None:
        self.folder, self.tree, self.runs = folder, folder / "zervan", 0
        pack, listing = source / "v39_bound_history.pack", source / "OBJECTS.txt"
        for p in (pack, listing):
            if not p.is_file() or p.is_symlink():
                fail(f"bound history: missing {p.name}")
        self.tree.mkdir()
        self.git("init", "-q", "-b", "main")
        left = self.git("unpack-objects", "-q", data=pack.read_bytes())       # Git recomputes every ID from the content
        if left:
            fail("bound history: the pack holds more than its objects")
        have = self.git("cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype) %(objectsize)").splitlines()
        want = listing.read_text(encoding="utf-8").splitlines()
        if have != want:
            fail(f"bound history: the objects differ from OBJECTS.txt, e.g. {sorted(set(have) ^ set(want))[:1] or 'order or repetition'}")
        shutil.copytree(assembled, self.tree, dirs_exist_ok=True, symlinks=True,
                        ignore=lambda d, names: {"packages", "stage", ".git"} & set(names) if Path(d) == assembled else set())
        self.bound, self.parent, named = bound_commits(self.tree)
        commits = sorted(l.split()[0] for l in have if l.split()[1] == "commit")
        if commits != sorted(named):
            fail("bound history: its commits are not the three that the contracts name")
        # The contracts, not OBJECTS.txt, decide what belongs: those commits, the files they name in them, the folders on the way.
        needed = set(named)
        for commit, paths in named.items():
            needed.add(self.git("rev-parse", "--verify", commit + "^{tree}"))
            for path in paths:
                steps = path.split("/")
                needed |= {self.git("rev-parse", "--verify", f"{commit}:{'/'.join(steps[:n + 1])}") for n in range(len(steps))}
        surplus = sorted({l.split()[0] for l in have} ^ needed)
        if surplus:
            fail(f"bound history: {len(have)} objects, but the contracts need exactly {len(needed)}, e.g. {surplus[0]}")
        (self.tree / ".git" / "shallow").write_text("".join(c + "\n" for c in commits))   # their own parents are not shipped
        self.git("add", "-A")
        self.own = self.git("commit-tree", self.git("write-tree"), "-p", self.parent, "-m", "Zero, on the bound history")
        self.git("update-ref", "refs/heads/main", self.own)

    def env(self, scratch: Path) -> dict:
        e = {k: v for k, v in env().items() if not k.startswith("GIT_")}
        return {**e, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_OPTIONAL_LOCKS": "0",
                "GIT_CEILING_DIRECTORIES": str(self.folder), "HOME": str(scratch), "TMPDIR": str(scratch)}

    def git(self, *args: str, data: bytes = b"") -> str:
        cp = subprocess.run(["git", "-c", "user.name=slim-zero", "-c", "user.email=slim-zero@local", *args], cwd=self.tree,
                            env=self.env(self.folder), input=data, capture_output=True, timeout=300)
        if cp.returncode != 0:
            fail(f"bound history: git {args[0]}: {cp.stderr.decode(errors='replace').strip()[:200]}")
        return cp.stdout.decode(errors="replace").strip()

    def python(self, code: str, *args: str) -> tuple[subprocess.CompletedProcess, Path]:
        """Run guarded code in the copy, in a process and a scratch folder of its own."""
        self.runs += 1
        scratch = self.folder / f"scratch-{self.runs}"
        scratch.mkdir()
        script = self.folder / f"run-{self.runs}.py"
        script.write_text(GUARD + code + GUARD_END)
        return subprocess.run([sys.executable, "-I", "-B", str(script), *(a.replace("{scratch}", str(scratch)) for a in args)],
                              cwd=self.tree, env=self.env(scratch), text=True, capture_output=True, timeout=300), scratch

    def control(self) -> str:
        cp, _ = self.python(CONTROL)
        if cp.returncode != 0:
            fail(f"bound history: activation control exit {cp.returncode}: {cp.stderr.strip()[-300:]}")
        return cp.stdout.strip()

    def state(self) -> dict[str, str]:
        return {p.relative_to(self.tree).as_posix(): identity(p) for p in walk(self.tree)}

    def test(self, name: str) -> str:
        listed = self.folder / "listed.json"
        listed.write_text(json.dumps({"tests": [name]}))
        cp, scratch = self.python(RUNNER, str(self.tree), "tests", str(listed), "{scratch}/result.json", "")
        if cp.returncode != 0:
            fail(f"bound history: {name}: exit {cp.returncode}: {cp.stderr.strip()[-300:]}")
        found = json.loads((scratch / "result.json").read_text())
        return found[name] if list(found) == [name] else "not found"


def check_history(assembled: Path, ids: list[str], source: Path = HISTORY) -> str:
    """Step 3b. Fails, and never skips or falls back to another context, unless all of it holds."""
    with tempfile.TemporaryDirectory() as td:
        h = History(Path(td).resolve(), assembled, source)
        # On Zero's own main branch the untouched contract must be refused, for its binding and for no other reason.
        h.git("update-ref", "refs/remotes/origin/main", h.own)
        want = f"STOPPED CANONICAL_BINDING_FAILURE canonical commit mismatch: contract={h.bound}, origin/main={h.own}"
        if h.control() != want:
            fail("bound history: the control plane did not refuse to activate on Zero's own main")
        # On the bound commit it must activate: only then can a test that expects a refusal prove anything.
        h.git("update-ref", "refs/remotes/origin/main", h.bound)
        state, rules = h.state(), governing()

        def unchanged(after: str) -> None:
            changed = changes(state, h.state()) + changes(rules, governing())
            if changed:
                fail(f"bound history: {after} left {len(changed)} change(s), e.g. {changed[0]}")
        if h.control() != "ACTIVE":
            fail("bound history: the untouched contract does not activate on the commit it is bound to")
        unchanged("the activation control")
        for v in VALIDATORS:
            cp, _ = h.python(VALIDATE, v)
            if cp.returncode != 0 or not cp.stdout.startswith("PASS: "):
                fail(f"bound history: {v} exit {cp.returncode}: {cp.stderr.strip()[-300:]}")
            unchanged(v)
        for name in ids:
            result = h.test(name)
            if result != "ok":
                fail(f"bound history: {name} {result}")
            unchanged(name)
        return f"{len(ids)}/{len(ids)}"


def check_core() -> int:
    require(KIT / "CORE_R8_PIN.txt")
    pins = [l.split("  ", 1) for l in (KIT / "CORE_R8_PIN.txt").read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]
    core_have = set(tree_files(CORE.parent))
    if core_have != {rel for _, rel in pins}:
        fail(f"core file set differs from CORE_R8_PIN.txt: extra {sorted(core_have - {r for _, r in pins})[:3]}, "
             f"missing {sorted({r for _, r in pins} - core_have)[:3]}")
    for h, rel in pins:
        require(REPO / rel)
        if sha256(REPO / rel) != h:
            fail(f"core file differs from the R8-pinned archive member: {rel}")
    return len(pins)


def snapshot() -> dict[str, str]:
    """Identity of every file and folder of the repository's payload."""
    return {p.relative_to(REPO).as_posix(): identity(p) for s in (LAYER, KIT, CORE.parent)
            for p in walk(s)}


def main() -> int:
    stress = 0
    if "--stress" in sys.argv:
        i = sys.argv.index("--stress")
        stress = int(sys.argv[i + 1]) if len(sys.argv) > i + 1 else 1000

    require_own_location(__file__)
    require_roots()
    before = snapshot()
    n = check_sums(KIT / "SLIM_SHA256SUMS.txt", REPO, [LAYER, KIT])
    ok("slim integrity", f"{n} files under layer1/ and kit/ match SLIM_SHA256SUMS.txt; none unlisted")
    for c in CANDIDATES:
        m = check_candidate(c)
        ok(f"candidate {c.name} integrity", f"{m} files match its SHA256SUMS.txt")

    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "zervan"
        shutil.copytree(LAYER, work, symlinks=True)  # step 1 refused every link; none is ever followed
        clashes = []
        for p in sorted(walk(KIT_LAYER)):
            if p.is_file():
                rel = p.relative_to(KIT_LAYER)
                dst = work / rel
                if dst.exists():
                    clashes.append(rel.as_posix())
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(p, dst)
        if clashes:
            fail(f"layer1/ and kit/layer1/ share {len(clashes)} path(s), e.g. {clashes[0]}")
        ok("assembled layer1 + kit/layer1 in a temporary directory", "no shared paths")
        compiled = bytecode(work)

        cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "check_names.py"), str(REPO), str(work)], REPO, timeout=300)
        tail = [l.strip() for l in (cp.stdout + cp.stderr).splitlines() if l.strip()]
        if cp.returncode != 0:
            fail(f"names: {tail[-1] if tail else cp.returncode}")
        ok("no two names differ only in letter case", tail[-1])

        cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "test_restored_files.py"), str(work)], REPO, timeout=600)
        tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
        if cp.returncode != 0:
            print("\n".join(tail[-30:]))
            print(cp.stderr[-1200:], file=sys.stderr)
            fail(f"restored files exit {cp.returncode}")
        ok("restored files are Central's, and those that can be used are used", tail[-1])

        cp = run([sys.executable, "-I", "-B", str(KIT / "wiring" / "test_wiring.py"), str(work)], REPO, timeout=600)
        tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
        if cp.returncode != 0:
            print("\n".join(tail[-30:]))
            print(cp.stderr[-1200:], file=sys.stderr)
            fail(f"wiring exit {cp.returncode}")
        ok("the 55 restored files: each use and each open point is as recorded", tail[-1])

        qualified = json.loads((KIT / "QUALIFIED_TESTS.json").read_text(encoding="utf-8"))
        for start, ids in qualified.items():
            if len(set(ids)) != len(ids):
                fail(f"{start}: a qualified test is listed twice")
        t0, assembled = time.monotonic(), {p.relative_to(work).as_posix(): identity(p) for p in walk(work)}
        cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "test_slim_history.py")], REPO, timeout=300)
        tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
        if cp.returncode != 0:
            print("\n".join(tail[-15:]))
            print(cp.stderr[-1200:], file=sys.stderr)
            fail(f"bound-history self-test exit {cp.returncode}")
        ok("bound-history self-test", tail[-1] if tail else "exit 0")
        separate = history_ids(qualified)
        done = check_history(work, separate)
        changed = changes(assembled, {p.relative_to(work).as_posix(): identity(p) for p in walk(work)}) + changes(before, snapshot())
        if changed:
            fail(f"bound history: changed outside its own context: {changed[0]}")
        ok("qualified regression tests, bound history", f"{done}, each in its own process; refused on Zero's own main; "
           f"{time.monotonic() - t0:.0f} s for this step and its self-test")

        t0, result = time.monotonic(), Path(td) / "moments.json"
        for step, cmd in (("release-moments self-test", [str(KIT / "tools" / "test_release_moments.py")]),
                          ("qualified regression tests, release moments", [str(KIT / "tools" / "release_moments.py"), str(work), str(result)])):
            cp = run([sys.executable, "-I", "-B", *cmd], REPO, timeout=600)
            tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
            if cp.returncode != 0:
                print("\n".join(tail[-15:]))
                print(cp.stderr[-1200:], file=sys.stderr)
                fail(f"{step} exit {cp.returncode}")
            ok(step, tail[-1] if tail else "exit 0")
        changed = changes(assembled, {p.relative_to(work).as_posix(): identity(p) for p in walk(work)}) + changes(before, snapshot())
        if changed:
            fail(f"release moments: changed outside their own context: {changed[0]}")
        there = json.loads(result.read_text())
        if not set(there) <= set(qualified) or sum(map(len, there.values())) != 67 or set(there["tests"]) & set(separate):
            fail("release moments: the step did not report its 67 tests")
        ok("release moments left everything else unchanged", f"{time.monotonic() - t0:.0f} s for this step and its self-test")
        there["tests"] = [*there["tests"], *separate]
        qualified = {start: [i for i in ids if i not in set(there.get(start, []))] for start, ids in qualified.items()}

        cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "check_pinned_evidence.py"), str(work),
                  str(KIT / "PINNED_EVIDENCE_RECORD.json"), str(KIT / "historical_pins")], REPO)
        tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
        if cp.returncode != 0:
            print("\n".join(tail[-30:]))
            fail("pinned evidence: a pinned file is absent or changed and not in kit/PINNED_EVIDENCE_RECORD.json")
        ok("pinned evidence (registered source paths and preserved hash references)", tail[0][:110])

        g = lambda *a: run(["git", "-c", "user.name=slim-zero", "-c", "user.email=slim-zero@local", *a], work)
        for args in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "slim Zero synthetic context")):
            cp = g(*args)
            if cp.returncode != 0:
                fail(f"synthetic git {' '.join(args)}: {cp.stderr.strip()[:200]}")
        ok("synthetic single-commit Git context", "disclosed substitution; tests that need history ran separately, above")

        for name, cmd in GATES + HARNESSES:
            cp = run([sys.executable, "-I", "-B", *cmd], work, timeout=900)
            tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
            if cp.returncode != 0:
                print("\n".join(tail[-12:]))
                print(cp.stderr[-1200:], file=sys.stderr)
                fail(f"{name} exit {cp.returncode}")
            ok(name, tail[-1][:110] if tail else "exit 0")

        cp = run(["make", "check"], work, timeout=1800)
        if cp.returncode != 0:
            print(cp.stdout[-2000:]); print(cp.stderr[-2000:], file=sys.stderr)
            fail(f"make check exit {cp.returncode}")
        ok("make check", "exit 0")

        qfile = Path(td) / "qualified.json"         # without the tests that ran with their own history
        qfile.write_text(json.dumps(qualified))
        runner = Path(td) / "runner.py"
        runner.write_text(RUNNER)
        for start, ids in qualified.items():
            if start not in SCOPES:
                fail(f"no import source declared for test folder {start!r} (SCOPES)")
            out = Path(td) / "result.json"
            out.unlink(missing_ok=True)
            cp = run([sys.executable, "-I", "-B", str(runner), str(work), start, str(qfile), str(out), SCOPES[start]], work)
            if cp.returncode != 0 or not out.is_file():
                print(cp.stderr[-2000:], file=sys.stderr)
                fail(f"regression runner for {start} exit {cp.returncode}")
            st = json.loads(out.read_text())
            missing = [i for i in ids if i not in st]
            bad = {i: st[i] for i in ids if st.get(i) not in (None, "ok")}
            if missing:
                fail(f"{start}: {len(missing)} qualified tests not found, e.g. {missing[0]}")
            if bad:
                k = next(iter(bad))
                fail(f"{start}: {len(bad)} qualified tests not passing, e.g. {k} {bad[k]}")
            ok(f"qualified regression {start}", f"{len(ids)}/{len(ids)}")

        if stress:
            s = Path(td) / "stress.py"
            s.write_text(STRESS)
            cp = run([sys.executable, "-I", "-B", str(s), str(work), str(stress)], work, timeout=7200)
            if cp.returncode != 0:
                fail(f"AC-09 stress: {cp.stdout.strip()} (runs failed)")
            ok("AC-09 concurrency stress", f"runs, failures = {cp.stdout.strip()}")

        changed = changes(compiled, bytecode(work))
        if changed:
            fail(f"bytecode during run: {len(changed)} change(s), e.g. {changed[0]}")
        shipped = sum(v.startswith("file ") for v in compiled.values())
        ok("no bytecode written or changed during the run", f"{shipped} compiled file(s) shipped by packages, unchanged")

    n = check_core()  # before the core package's own verifier is run
    ok("core matches the R8-pinned Zero R1 archive", f"{n} files byte-for-byte (kit/CORE_R8_PIN.txt)")
    cp = run([sys.executable, "-I", "-B", "verify_zero.py"], CORE, timeout=900)
    tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
    if cp.returncode != 0:
        print("\n".join(tail[-15:]))
        fail(f"core verifier exit {cp.returncode}")
    ok("core package verifier", tail[-1][:110] if tail else "exit 0")

    if "--r8-zip" in sys.argv:
        z = sys.argv[sys.argv.index("--r8-zip") + 1]
        cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "verify_zero.py"), "extract", z, str(REPO / "core")], REPO)
        print(cp.stdout.strip())
        if cp.returncode != 0:
            fail(f"R8 archive extract check exit {cp.returncode}")
        ok("R8 archive extract check", z)

    cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "test_slim_bytecode.py")], REPO, timeout=300)
    tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
    if cp.returncode != 0:
        print("\n".join(tail[-15:]))
        fail(f"slim verifier bytecode self-test exit {cp.returncode}")
    ok("slim verifier bytecode self-test", tail[-1] if tail else "exit 0")

    cp = run([sys.executable, "-I", "-B", str(KIT / "tools" / "test_slim_runner.py")], REPO, timeout=300)
    tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
    if cp.returncode != 0:
        print("\n".join(tail[-15:]))
        fail(f"regression runner self-test exit {cp.returncode}")
    ok("regression runner self-test", tail[-1] if tail else "exit 0")

    # Portability rulings (Human Gate, 2026-12-23): deployment boundary and this deployment's authority record.
    cp = run([sys.executable, "-I", "-B", str(KIT / "deploy" / "test_deployment.py")], REPO, timeout=600)
    tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
    if cp.returncode != 0:
        print("\n".join(tail[-25:]))
        fail(f"deployment validator self-test exit {cp.returncode}")
    ok("deployment validator self-test", tail[-1] if tail else "exit 0")
    cp = run([sys.executable, "-I", "-B", str(KIT / "deploy" / "test_settings.py")], REPO, timeout=300)
    tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
    if cp.returncode != 0:
        print("\n".join(tail[-25:]))
        fail(f"repository settings checker self-test exit {cp.returncode}")
    ok("repository settings checker self-test (offline)", tail[-1] if tail else "exit 0")
    cp = run([sys.executable, "-I", "-B", str(KIT / "deploy" / "validate_deployment.py"), str(REPO)], REPO, timeout=300)
    tail = [l.rstrip() for l in cp.stdout.splitlines() if l.strip()]
    if cp.returncode != 0:
        print("\n".join(tail))
        fail(f"deployment boundary and authority exit {cp.returncode}")
    for l in tail[:-1]:
        print("      " + l)
    ok("deployment boundary and authority", tail[-1] if tail else "exit 0")

    changed = changes(before, snapshot())
    if changed:
        fail(f"repository changed during run: {len(changed)} change(s), e.g. {changed[0]}")
    ok("repository unchanged after run")
    print("SLIM ZERO: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
