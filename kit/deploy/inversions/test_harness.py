#!/usr/bin/env python3
"""Self-test of run_inversions.py: the harness itself must fail when it should (PR-09 acceptance tests F1-F4).

    python3 -I -B kit/deploy/inversions/test_harness.py [REPO]

  F1  a break the self-tests do not catch (a docstring-only change) -> harness FAIL, reported SURVIVED
  F2  a break that matches nothing (a stale list) -> harness FAIL before anything runs
  F3  a failing control -> harness FAIL before any break runs
  F4  a break that matches more than once (ambiguous) -> harness FAIL before anything runs
Each case uses its own small break list; F3 runs on a throwaway Git copy whose settings self-test always fails. The
repository is never written.
"""
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.join(HERE, "run_inversions.py")
REPO = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
G = ["-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false"]

# One real, caught settings break, so every list has a V and an S entry (taken from the shipped list).
ns = {}
exec(open(os.path.join(HERE, "mutations.py"), encoding="utf-8").read(), ns)
REAL_S = ns["S"][0]
DOC = '"""Validate this deployment\'s boundary and authority record. Read only.'


def harness(repo, entries, work):
    mf = os.path.join(work, "m.py")
    with open(mf, "w", encoding="utf-8") as fh:
        fh.write(f"V = {entries['V']!r}\nS = {entries['S']!r}\n")
    cp = subprocess.run([sys.executable, "-I", "-B", HARNESS, repo, "--mutations", mf], capture_output=True,
                        text=True, timeout=1800)
    return cp.returncode, cp.stdout


def broken_control_repo(work):
    """A throwaway Git copy of the work tree whose settings self-test prints a summary and always fails."""
    root = os.path.join(work, "repo")
    shutil.copytree(REPO, root, symlinks=True, copy_function=os.link,
                    ignore=lambda d, names: [n for n in names if n in (".git", "__pycache__")])
    t = os.path.join(root, "kit", "deploy", "test_settings.py")
    os.unlink(t)
    with open(t, "w", encoding="utf-8") as fh:
        fh.write('print("0/1 settings self-tests passed")\nraise SystemExit(1)\n')
    for a in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", *G, "-C", root, *a], check=True, capture_output=True)
    return root


CASES = [
    # name, entries, use the broken-control repo, required text, text that must NOT appear
    ("F1 a break the self-tests do not catch fails the run",
     {"V": [("docstring only", DOC, DOC.replace("Read only.", "Read only (mutated)."))], "S": [REAL_S]}, False,
     "SURVIVED  kit/deploy/validate_deployment.py: docstring only", None),
    ("F2 a stale break (matches nothing) fails before anything runs",
     {"V": [("stale", "this text is not in the validator", "x")], "S": [REAL_S]}, False,
     "matches kit/deploy/validate_deployment.py 0 times", "CONTROL"),
    ("F3 a failing control stops the run before any break",
     {"V": [ns["V"][0]], "S": [REAL_S]}, True, "a control failed", "CAUGHT"),
    ("F4 an ambiguous break (matches more than once) fails before anything runs",
     {"V": [("ambiguous", "        return None\n", "        pass\n")], "S": [REAL_S]}, False,
     "times (must be exactly 1)", "CONTROL"),
]


def main():
    passed = 0
    for name, entries, broken, want, refuse in CASES:
        work = tempfile.mkdtemp(prefix="zharness.")
        try:
            repo = broken_control_repo(work) if broken else REPO
            code, out = harness(repo, entries, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        ok = code == 1 and want in out and (refuse is None or refuse not in out) and "INVERSIONS: FAIL" in out
        passed += ok
        print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f": exit {code}\n      " +
                                                     out.replace("\n", "\n      ")[:1500]))
    print(f"{passed}/{len(CASES)} harness self-tests passed")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
