#!/usr/bin/env python3
"""Inversion (mutation) testing of kit/deploy: proves the self-tests catch real defects, not only that the code passes.

    python3 -I -B kit/deploy/inversions/run_inversions.py [REPO] [--mutations FILE]

Run by .github/workflows/deploy-inversions.yml on every push and pull request (Human Gate decision 2026-12-24,
option A: the break-tests Seat B ran by hand now run on GitHub). It needs ML-DSA-65 (requirements.txt), because the
deployment self-test runs with --require-lifecycle.

Order, and what fails the run (exit 1):
  1. Every break in the list must match its target file exactly once: no match (the list went stale) or more than one
     match (ambiguous) fails before anything runs.
  2. Controls: both self-tests must pass on an unmodified copy of the tree. A failing control stops the run.
  3. Each break runs in its own copy of the tree (files hard-linked; the mutated file is unlinked first, so the
     repository is never written). A break is CAUGHT only when its self-test exits non-zero AND still prints its
     summary line (it ran and reported a failure). A crash, or a pass, is a SURVIVOR.
  4. The repository's tracked files must be byte-identical after the run.
Exit 0 only when every break is caught, 1 otherwise, 2 if the run could not start.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TARGETS = (("V", "kit/deploy/validate_deployment.py", "kit/deploy/test_deployment.py", ("--require-lifecycle",),
            re.compile(r"^\d+/\d+ deployment self-tests passed", re.M)),
           ("S", "kit/deploy/check_repository_settings.py", "kit/deploy/test_settings.py", (),
            re.compile(r"^\d+/\d+ settings self-tests passed", re.M)))


def tracked_digest(repo):
    out = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True, check=True).stdout
    h = hashlib.sha256()
    for rel in sorted(p for p in out.decode().split("\0") if p):
        p = os.path.join(repo, rel)
        h.update(rel.encode() + b"\0")
        if os.path.isfile(p) and not os.path.islink(p):
            with open(p, "rb") as fh:
                h.update(hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


def copy_tree(repo, dest):
    """A hard-linked copy of the work tree without .git (the self-tests build their own Git fixtures)."""
    shutil.copytree(repo, dest, symlinks=True, copy_function=os.link,
                    ignore=lambda d, names: [n for n in names if n in (".git", "__pycache__")])
    return dest


def run_test(tree, test, args):
    cp = subprocess.run([sys.executable, "-I", "-B", os.path.join(tree, test), *args], capture_output=True, text=True,
                        cwd=tree, timeout=1200)
    lines = [l for l in cp.stdout.splitlines() if l.strip()]
    return cp.returncode, cp.stdout, (lines[-1] if lines else "(no output)")


def main(argv):
    args = list(argv[1:])
    mfile = os.path.join(HERE, "mutations.py")
    if "--mutations" in args:
        i = args.index("--mutations")
        mfile = args[i + 1]
        del args[i:i + 2]
    repo = os.path.abspath(args[0] if args else os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
    try:
        ns = {}
        exec(compile(open(mfile, encoding="utf-8").read(), mfile, "exec"), ns)
        before = tracked_digest(repo)
    except Exception as e:
        print(f"INVERSIONS: could not start: {type(e).__name__}: {e}")
        return 2

    bad = []
    for key, target, _, _, _ in TARGETS:
        body = open(os.path.join(repo, target), encoding="utf-8").read()
        for name, old, _new in ns.get(key, []):
            n = body.count(old)
            if n != 1:
                bad.append(f"{key} '{name}': matches {target} {n} times (must be exactly 1)")
    if not all(ns.get(k) for k, *_ in TARGETS):
        bad.append("the break list must hold at least one V and one S entry")
    if bad:
        print("\n".join("STALE   " + b for b in bad))
        print(f"INVERSIONS: FAIL — {len(bad)} break(s) do not match exactly once; nothing was run")
        return 1

    work = tempfile.mkdtemp(prefix="zinv.")
    try:
        for key, target, test, targs, summary in TARGETS:
            code, out, last = run_test(copy_tree(repo, os.path.join(work, "control_" + key)), test, targs)
            print(f"CONTROL {test}: exit {code} | {last}")
            if code != 0 or not summary.search(out):
                print("INVERSIONS: FAIL — a control failed, so no break can be judged")
                return 1
        totals = {}
        for key, target, test, targs, summary in TARGETS:
            base = open(os.path.join(repo, target), encoding="utf-8").read()
            caught = 0
            for i, (name, old, new) in enumerate(ns[key]):
                tree = copy_tree(repo, os.path.join(work, f"{key}{i}"))
                f = os.path.join(tree, target)
                os.unlink(f)                                   # break the hard link: the repository is never written
                with open(f, "w", encoding="utf-8") as fh:
                    fh.write(base.replace(old, new, 1))
                code, out, last = run_test(tree, test, targs)
                ok = code != 0 and bool(summary.search(out))
                caught += ok
                print(("CAUGHT    " if ok else "SURVIVED  ") + f"{target}: {name} | exit {code} | {last}")
                shutil.rmtree(tree, ignore_errors=True)
            totals[key] = (caught, len(ns[key]))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    after = tracked_digest(repo)
    unchanged = after == before
    if not unchanged:
        print("FAIL  the repository's tracked files changed during the run")
    v, s = totals["V"], totals["S"]
    ok = unchanged and v[0] == v[1] and s[0] == s[1]
    print(f"INVERSIONS: {'PASS' if ok else 'FAIL'} — validator {v[0]}/{v[1]} caught; settings {s[0]}/{s[1]} caught "
          f"(controls PASS first; repository {'unchanged' if unchanged else 'CHANGED'})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
