#!/usr/bin/env python3
"""Self-test of run_inversions.py: the harness itself must fail when it should (PR-09 acceptance tests F1-F4).

    python3 -I -B kit/deploy/inversions/test_harness.py [REPO]

  F1  a validator break the self-tests do not catch (a docstring-only change) -> FAIL, reported SURVIVED
  F2  a break that matches nothing (a stale list) -> FAIL before anything runs, reported stale
  F3  a failing control -> FAIL before any break runs
  F4  a break that matches more than once -> FAIL before anything runs, reported ambiguous
  F5  a settings break the self-tests do not catch -> FAIL (both targets' totals count)
  F6  a break that crashes the self-test (no summary line) -> SURVIVED, FAIL (a crash is not a catch)
  F7  a control that exits 0 without its summary line -> FAIL before any break runs
  F8  a self-test that changes a tracked file of the repository -> FAIL (repository changed)
  F9  a list below the floor -> FAIL before anything runs
  F10 a list that drops an entry of the base list -> FAIL before anything runs
  F11 --mutations with no file -> exit 2, not a traceback
  F12 an unexpected or misspelt argument -> exit 2 (never silently ignored)
  F13 a break that makes the self-test hang past the timeout -> SURVIVED, FAIL
  F14 a real 1+1 list -> PASS, exit 0, repository unchanged (a harness that always fails would pass F1-F13)
  F15 a self-test that changes a tracked file's mode -> FAIL (repository changed)
  F16 a self-test that leaves an untracked file in the repository -> FAIL (repository changed)
  F17 a base break kept by name but with different content, while its base text still matches -> FAIL
  F18 a base break whose text no longer matches the code, re-pointed under the same name -> PASS, printed REPOINT
(F14-F18: PR-09 second review, findings A1, A2.)
  F19 a self-test that writes a file Git ignores -> FAIL (repository changed)
  F20 a self-test that edits a file that was already untracked -> FAIL (repository changed)
(F19-F20: Sourcery finding on PR #51.)
  F21 a self-test that rewrites one byte of a tracked file in place (same size) -> FAIL (repository changed)
  F22 a break list holding code -> exit 2, and the code never runs (lists are read as data)
  F23 --base-ref that does not resolve -> exit 2
  F24 --base-ref to a commit without a break list -> first introduction, PASS
  F25 --base-ref whose list holds entries this list lacks -> FAIL before anything runs
  F26 --base-mutations and --base-ref together -> exit 2
  F27 --base-ref to a commit whose tree object is missing -> exit 2 (a read error is never "no list")
  F28 --base-ref to a commit that lists the break list but whose file content is missing -> exit 2
  P13    behavioural: a copy of this self-test, beside a break list holding code, refuses the list and the code
         never runs (PR-11 qualification H11: a source scan for the word "exec" missed an aliased exec)
  P1-P12 the harness's list reader (parse_breaks) and the trusted gate's (read_breaks) give the same answer on
         each rule: duplicates, reset on "=", "+=" appends, lone surrogates, anything that is not a list of
         three-string entries, and the real break list (PR-11 qualification: H4-H6 survived without these)
(F21-F26: PR-11.)
Cases that need a list below the floor or a doctored self-test run on a throwaway Git copy whose harness floor is
set to 1 (F3, F7, F8 also doctor a self-test there). The repository is never written.
(F1-F4: PR-09 acceptance tests; F5-F11: added after the PR-09 independent review.)
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "run_inversions.py")
REPO = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
G = ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false"]

# One real, caught settings break, so every list has a V and an S entry (taken from the shipped list). The list is
# read as data by the harness's own reader, never executed (PR-11 Seat B finding B-PR11-01: it used to be exec'd here,
# so code in a candidate's list ran inside this self-test's own process and could rewrite its verdict).
def _harness_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("zh_run_inversions_lists", HARNESS)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


with open(os.path.join(HERE, "mutations.py"), encoding="utf-8") as _fh:
    ns = _harness_module().parse_breaks(_fh.read(), "mutations.py")
REAL_S = ns["S"][0]
REAL_V = ns["V"][0]
S_SURVIVOR = ("settings docstring only", '"""Check, live, the repository settings ', '"""Check, live, the repository settings  (mutated)')
S_CRASH = ("import crash", "ACTIONS_APP_ID = 15368", "ACTIONS_APP_ID = 1 // 0")
S_HANG = ("hang", "ACTIONS_APP_ID = 15368", "import time; time.sleep(300); ACTIONS_APP_ID = 15368")
DOC = '"""Validate this deployment\'s boundary and authority record. Read only.'


def harness(repo, entries, work, base=None, extra=(), env=None):
    mf = os.path.join(work, "m.py")
    if isinstance(entries, str):
        with open(mf, "w", encoding="utf-8") as fh:
            fh.write(entries)
    elif entries is not None:
        with open(mf, "w", encoding="utf-8") as fh:
            fh.write(f"V = {entries['V']!r}\nS = {entries['S']!r}\n")
    if "@EMPTY_COMMIT" in extra:                 # a commit whose tree is empty: resolves, holds no break list
        empty_tree = subprocess.run(["git", "-C", repo, "hash-object", "-t", "tree", "-w", "--stdin"], input=b"",
                                    capture_output=True, check=True).stdout.decode().strip()
        commit = subprocess.run(["git", *G, "-C", repo, "commit-tree", empty_tree, "-m", "empty"], capture_output=True,
                                check=True).stdout.decode().strip()
        extra = tuple(commit if x == "@EMPTY_COMMIT" else x for x in extra)
    if "@BROKEN_TREE_COMMIT" in extra:           # a commit that resolves but whose (loose) tree object is gone
        blob = subprocess.run(["git", "-C", repo, "hash-object", "-w", "--stdin"], input=b"x\n", capture_output=True,
                              check=True).stdout.decode().strip()
        tree = subprocess.run(["git", "-C", repo, "mktree"], input=f"100644 blob {blob}\tonly.txt\n".encode(),
                              capture_output=True, check=True).stdout.decode().strip()
        commit = subprocess.run(["git", *G, "-C", repo, "commit-tree", tree, "-m", "broken"], capture_output=True,
                                check=True).stdout.decode().strip()
        os.remove(os.path.join(repo, ".git", "objects", tree[:2], tree[2:]))
        extra = tuple(commit if x == "@BROKEN_TREE_COMMIT" else x for x in extra)
    if "@BROKEN_BLOB_COMMIT" in extra:           # the tree lists the break list, but its (loose) blob is gone
        def mk(entries):
            return subprocess.run(["git", "-C", repo, "mktree"], input="".join(entries).encode(), capture_output=True,
                                  check=True).stdout.decode().strip()
        blob = subprocess.run(["git", "-C", repo, "hash-object", "-w", "--stdin"],
                              input=f"V = []\nS = []\n# {os.getpid()}\n".encode(), capture_output=True,
                              check=True).stdout.decode().strip()
        t = mk([f"100644 blob {blob}\tmutations.py\n"])
        for name in ("inversions", "deploy", "kit"):
            t = mk([f"040000 tree {t}\t{name}\n"])
        commit = subprocess.run(["git", *G, "-C", repo, "commit-tree", t, "-m", "broken blob"], capture_output=True,
                                check=True).stdout.decode().strip()
        os.remove(os.path.join(repo, ".git", "objects", blob[:2], blob[2:]))
        extra = tuple(commit if x == "@BROKEN_BLOB_COMMIT" else x for x in extra)
    args = [repo, "--mutations", mf] if entries is not None else [repo]
    if base is not None:
        bf = os.path.join(work, "base.py")
        with open(bf, "w", encoding="utf-8") as fh:
            fh.write(f"V = {base['V']!r}\nS = {base['S']!r}\n")
        args += ["--base-mutations", bf]
    harness_path = os.path.join(repo, "kit", "deploy", "inversions", "run_inversions.py")
    cp = subprocess.run([sys.executable, "-I", "-B", harness_path, *args, *extra], capture_output=True,
                        text=True, timeout=1800, env=dict(os.environ, **(env or {})))
    return cp.returncode, cp.stdout


SETTINGS_FAILS = 'print("0/1 settings self-tests passed")\nraise SystemExit(1)\n'
SETTINGS_SILENT = 'raise SystemExit(0)\n'
SETTINGS_CHMOD = ('import os\nos.chmod(os.path.join(os.environ.get("ZINV_TARGET", "."), "kit", "deploy", "README.md"), '
                  '0o777)\nprint("1/1 settings self-tests passed")\n')
SETTINGS_PLANT = ('import os\nopen(os.path.join(os.environ.get("ZINV_TARGET", "."), "kit", "PLANT.txt"), "w").write("x")'
                  '\nprint("1/1 settings self-tests passed")\n')
SETTINGS_IGNORED = ('import os\nd = os.path.join(os.environ.get("ZINV_TARGET", "."), "kit", "deploy", "__pycache__")\n'
                    'os.makedirs(d, exist_ok=True)\nopen(os.path.join(d, "planted.pyc"), "wb").write(b"x")\n'
                    'print("1/1 settings self-tests passed")\n')
SETTINGS_EDIT_UNTRACKED = ('import os\nopen(os.path.join(os.environ.get("ZINV_TARGET", "."), "kit", "UNTRACKED_BEFORE.txt"), "a")'
                           '.write("x")\nprint("1/1 settings self-tests passed")\n')
SETTINGS_SAMESIZE = ('import os\np = os.path.join(os.environ.get("ZINV_TARGET", "."), "kit", "deploy", "README.md")\n'
                     'fh = open(p, "r+b"); fh.seek(5); b = fh.read(1); fh.seek(5); fh.write(b"X" if b != b"X" else b"Y")'
                     '; fh.close()\nprint("1/1 settings self-tests passed")\n')
MARKER = os.path.join(tempfile.gettempdir(), f"zharness_marker_{os.getpid()}")
CODE_LIST = f"import os\nopen({MARKER!r}, 'w').write('ran')\nV = []\nS = []\n"
SETTINGS_WRITES = ('import os\nopen(os.path.join(os.environ.get("ZINV_TARGET", "."), "kit", "deploy", "README.md"), "a")'
                   '.write("x")\nprint("1/1 settings self-tests passed")\n')


def throwaway(work, settings_test=None):
    """A throwaway Git copy of the work tree with the harness floor set to 1 (so small lists can run), and
    optionally a doctored settings self-test."""
    root = os.path.join(work, "repo")
    shutil.copytree(REPO, root, symlinks=True, ignore=lambda d, names: [n for n in names if n in (".git", "__pycache__")])
    h = os.path.join(root, "kit", "deploy", "inversions", "run_inversions.py")
    body = open(h, encoding="utf-8").read()
    floor = re.search(r'^MIN_BREAKS = \{[^}]*\}', body, re.M).group(0)
    open(h, "w", encoding="utf-8").write(body.replace(floor, 'MIN_BREAKS = {"V": 1, "S": 1}'))
    if settings_test is not None:
        text = settings_test.replace('os.environ.get("ZINV_TARGET", ".")', repr(root))
        open(os.path.join(root, "kit", "deploy", "test_settings.py"), "w", encoding="utf-8").write(text)
    for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", *G, "-C", root, *a], check=True, capture_output=True)
    with open(os.path.join(root, "kit", "UNTRACKED_BEFORE.txt"), "w", encoding="utf-8") as fh:
        fh.write("untracked before the run\n")         # for F20; untracked, so it is in no copy's Git history
    return root


ONE = {"V": [REAL_V], "S": [REAL_S]}
CASES = [
    # name, entries, throwaway settings self-test (None: the real one; "plain": none doctored), base list, extra args,
    # exit code, required text, text that must NOT appear
    ("F1 a validator break the self-tests do not catch fails the run",
     {"V": [("docstring only", DOC, DOC.replace("Read only.", "Read only (mutated)."))], "S": [REAL_S]}, "plain", None,
     (), 1, "SURVIVED  kit/deploy/validate_deployment.py: docstring only", None),
    ("F2 a stale break (matches nothing) fails before anything runs",
     {"V": [("stale", "this text is not in the validator", "x")], "S": [REAL_S]}, "plain", None, (), 1,
     "0 times (stale", "CONTROL"),
    ("F3 a failing control stops the run before any break",
     ONE, SETTINGS_FAILS, None, (), 1, "CONTROL kit/deploy/test_settings.py: exit 1", "CAUGHT"),
    ("F4 an ambiguous break (matches more than once) fails before anything runs",
     {"V": [("ambiguous", "        return None\n", "        pass\n")], "S": [REAL_S]}, "plain", None, (), 1,
     "times (ambiguous", "CONTROL"),
    ("F5 a settings break the self-tests do not catch fails the run",
     {"V": [REAL_V], "S": [S_SURVIVOR]}, "plain", None, (), 1,
     "SURVIVED  kit/deploy/check_repository_settings.py: settings docstring only", None),
    ("F6 a break that crashes the self-test is a survivor, not a catch",
     {"V": [REAL_V], "S": [S_CRASH]}, "plain", None, (), 1,
     "SURVIVED  kit/deploy/check_repository_settings.py: import crash", None),
    ("F7 a control that exits 0 without its summary line stops the run",
     ONE, SETTINGS_SILENT, None, (), 1, "CONTROL kit/deploy/test_settings.py: exit 0 | (no output)", "CAUGHT"),
    ("F8 a self-test that changes a tracked file of the repository fails the run",
     ONE, SETTINGS_WRITES, None, (), 1, "the repository changed during the run", None),
    ("F9 a list below the floor fails before anything runs",
     ONE, None, None, (), 1, "fewer than the floor", "CONTROL"),
    ("F10 a list that drops an entry of the base list fails before anything runs",
     ONE, "plain", {"V": [REAL_V, ns["V"][1]], "S": [REAL_S]}, (), 1, "in the base list but not in this one", "CONTROL"),
    ("F11 --mutations without a file exits 2 with a message",
     None, "plain", None, ("--mutations",), 2, "--mutations needs a file", "Traceback"),
    ("F12 an unexpected argument exits 2 with a message",
     ONE, "plain", None, ("--mutatoins", "x.py"), 2, "unexpected arguments", "Traceback"),
    ("F13 a break that makes the self-test hang is a survivor (timeout), not a catch",
     {"V": [REAL_V], "S": [S_HANG]}, "plain", None, (), 1, "SURVIVED  kit/deploy/check_repository_settings.py: hang", None,
     {"ZINV_TIMEOUT": "60"}),
    ("F14 a real 1+1 list passes on an unchanged repository",
     ONE, "plain", None, (), 0, "repository unchanged", "SURVIVED"),
    ("F15 a self-test that changes a tracked file's mode fails the run",
     ONE, SETTINGS_CHMOD, None, (), 1, "the repository changed during the run", None),
    ("F16 a self-test that leaves an untracked file fails the run",
     ONE, SETTINGS_PLANT, None, (), 1, "the repository changed during the run", None),
    ("F17 a base break kept by name with different content, still matching the code, fails before anything runs",
     {"V": [(REAL_V[0], ns["V"][1][1], ns["V"][1][2])], "S": [REAL_S]}, "plain", ONE, (), 1,
     "content changed although its base text still matches", "CONTROL"),
    ("F19 a self-test that writes a file Git ignores fails the run",
     ONE, SETTINGS_IGNORED, None, (), 1, "the repository changed during the run", None),
    ("F20 a self-test that edits a file that was already untracked fails the run",
     ONE, SETTINGS_EDIT_UNTRACKED, None, (), 1, "the repository changed during the run", None),
    ("F21 a self-test that rewrites one byte of a tracked file in place fails the run",
     ONE, SETTINGS_SAMESIZE, None, (), 1, "the repository changed during the run", None),
    ("F22 a break list holding code is refused, and the code never runs",
     CODE_LIST, "plain", None, (), 2, "only a docstring and V/S list assignments", "CONTROL"),
    ("F23 a base ref that does not resolve stops the run",
     ONE, "plain", None, ("--base-ref", "no-such-ref"), 2, "cannot be resolved", "CONTROL"),
    ("F24 a base ref without a break list is its first introduction and the run passes",
     ONE, "plain", None, ("--base-ref", "@EMPTY_COMMIT"), 0, "(first introduction)", "SURVIVED"),
    ("F25 a base ref whose list holds entries this list lacks fails before anything runs",
     ONE, "plain", None, ("--base-ref", "HEAD"), 1, "in the base list but not in this one", "CONTROL"),
    ("F26 --base-mutations and --base-ref together stop the run",
     ONE, "plain", ONE, ("--base-ref", "HEAD"), 2, "not both", "CONTROL"),
    ("F27 a base ref whose tree cannot be read stops the run",
     ONE, "plain", None, ("--base-ref", "@BROKEN_TREE_COMMIT"), 2, "the tree of base ref", "CONTROL"),
    ("F28 a base ref whose break list cannot be read stops the run",
     ONE, "plain", None, ("--base-ref", "@BROKEN_BLOB_COMMIT"), 2, "the break list at base ref", "CONTROL"),
    ("F18 a stale base break re-pointed under the same name is allowed and printed",
     ONE, "plain", {"V": [(REAL_V[0], "text the validator no longer has", "x")], "S": [REAL_S]}, (), 0,
     f"REPOINT V '{REAL_V[0]}'", "SURVIVED"),
]


A, B_, C_ = '("a", "x", "y")', '("b", "x", "y")', '("c", "x", "y")'
PARSE_CASES = [                  # (name, text, expected {"V": [names], "S": [names]} or None = refused)
    ("P1 a duplicate V name is refused", f"V = [{A}, {A}]\nS = []\n", None),
    ("P2 a duplicate S name across = and += is refused", f"V = []\nS = [{A}]\nS += [{A}]\n", None),
    ("P3 a plain assignment resets the list", f"V = [{A}]\nV = [{B_}]\nS = []\n", {"V": ["b"], "S": []}),
    ("P4 += appends", f"V = [{A}]\nV += [{B_}, {C_}]\nS = [{A}]\n", {"V": ["a", "b", "c"], "S": ["a"]}),
    ("P5 a lone surrogate is refused", 'V = [("a", "\\ud800", "y")]\nS = []\n', None),
    ("P6 an import is refused", f"import os\nV = [{A}]\nS = []\n", None),
    ("P7 a value that is not a list literal is refused", f"V = [{A}] + []\nS = []\n", None),
    ("P8 a two-string entry is refused", 'V = [("a", "x")]\nS = []\n', None),
    ("P9 a string anywhere but first is refused", f"V = [{A}]\n'late'\nS = []\n", None),
    ("P10 any other name is refused", f"V = [{A}]\nS = []\nW = []\n", None),
    ("P11 a leading docstring is allowed", f'"""doc"""\nV = [{A}]\nS = []\n', {"V": ["a"], "S": []}),
]


def parse_checks():
    """P1-P12 run in-process: the harness's parse_breaks and the trusted gate's read_breaks, from the tree under test."""
    import importlib.util
    mods = []
    for rel, name in (("kit/deploy/inversions/run_inversions.py", "zh_run_inversions"),
                      ("kit/migration/gate_ratchet.py", "zh_gate_ratchet")):
        spec = importlib.util.spec_from_file_location(name, os.path.join(REPO, rel))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mods.append(mod)
    run_mod, gate_mod = mods

    def both(text):
        res = []
        for reader in ("harness", "gate"):
            try:
                if reader == "harness":
                    got = run_mod.parse_breaks(text, "case")
                else:
                    d = tempfile.mkdtemp(prefix="zparse.")
                    try:
                        p = os.path.join(d, "mutations.py")
                        with open(p, "w", encoding="utf-8", errors="surrogatepass") as fh:
                            fh.write(text)
                        got = gate_mod.read_breaks(p)
                    finally:
                        shutil.rmtree(d, ignore_errors=True)
                res.append({k: [e[0] for e in v] for k, v in got.items()})
            except (ValueError, SyntaxError):
                res.append(None)
        return res

    results = []
    for name, text, want in PARSE_CASES:
        h, g = both(text)
        results.append((name, h == want and g == want, f"harness {h}, gate {g}, expected {want}"))
    with open(os.path.join(REPO, "kit/deploy/inversions/mutations.py"), encoding="utf-8") as fh:
        real = fh.read()
    h_full = run_mod.parse_breaks(real, "real")
    g_full = gate_mod.read_breaks(os.path.join(REPO, "kit/deploy/inversions/mutations.py"))
    results.append(self_load_check())
    results.append(("P12 both readers give the identical list for the real break list",
                    h_full == g_full and len(h_full["V"]) > 0 and len(h_full["S"]) > 0,
                    f"harness {len(h_full['V'])}/{len(h_full['S'])}, gate {len(g_full['V'])}/{len(g_full['S'])}"))
    return results


def self_load_check():
    """P13. Run this very file (its bytes, copied) beside its harness and a break list holding code. However the list
    is loaded, executing it writes the marker and exits 0; reading it as data refuses it (exit 1, no marker)."""
    d = tempfile.mkdtemp(prefix="zself.")
    try:
        marker = os.path.join(d, "ran")
        shutil.copyfile(os.path.abspath(__file__), os.path.join(d, "test_harness.py"))
        shutil.copyfile(HARNESS, os.path.join(d, "run_inversions.py"))
        with open(os.path.join(d, "mutations.py"), "w", encoding="utf-8") as fh:
            fh.write(f"open({marker!r}, 'w').write('ran')\nraise SystemExit(0)\nV = []\nS = []\n")
        cp = subprocess.run([sys.executable, "-I", "-B", os.path.join(d, "test_harness.py"), d], capture_output=True,
                            text=True, timeout=120)
        ran = os.path.exists(marker)
        ok = not ran and cp.returncode != 0 and "only a docstring and V/S list assignments" in cp.stderr
        return ("P13 a break list holding code is refused when this self-test loads it, and the code never runs", ok,
                f"exit {cp.returncode}, code ran: {ran}, stderr: {cp.stderr.strip()[-200:]}")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def main():
    passed = 0
    parse_results = parse_checks()
    for name, ok, detail in parse_results:
        passed += ok
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else ": " + detail))
    for case in CASES:
        name, entries, settings_test, base, extra, want_code, want, refuse = case[:8]
        env = case[8] if len(case) > 8 else None
        work = tempfile.mkdtemp(prefix="zharness.")
        try:
            repo = REPO if settings_test is None else throwaway(work, None if settings_test == "plain" else settings_test)
            code, out = harness(repo, entries, work, base, extra, env)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        ok = code == want_code and want in out and (refuse is None or refuse not in out) and \
            {0: "INVERSIONS: PASS" in out, 1: "INVERSIONS: FAIL" in out, 2: True}[want_code]
        passed += ok
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f": exit {code}\n      " +
                                                     out.replace("\n", "\n      ")[:1500]))
    marker_ok = not os.path.exists(MARKER)
    if not marker_ok:
        os.remove(MARKER)
    print(("PASS  " if marker_ok else "FAIL  ") + "F22 the code in the break list never ran (no marker file)")
    passed += marker_ok
    total = len(CASES) + 1 + len(parse_results)
    print(f"{passed}/{total} harness self-tests passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
