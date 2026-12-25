#!/usr/bin/env python3
"""Inversion (mutation) testing of kit/deploy: proves the self-tests catch real defects, not only that the code passes.

    python3 -I -B kit/deploy/inversions/run_inversions.py [REPO] [--mutations FILE] [--base-mutations FILE | --base-ref REF]

--base-ref REF (PR-11): the base list is read from REPO's Git history at REF. A REF that does not resolve, or whose tree
cannot be read, stops the run (exit 2); a REF that resolves but has no break list is the list's first introduction.
Break lists are read as data (ast, never executed), as the trusted gate reads them (HG-2026-12-24-G2).

Run by .github/workflows/deploy-inversions.yml on every push and pull request (Human Gate decision 2026-12-24,
option A: the break-tests Seat B ran by hand now run on GitHub). It needs ML-DSA-65 (requirements.txt), because the
deployment self-test runs with --require-lifecycle.

Order, and what fails the run (exit 1):
  1. The list must keep at least MIN_BREAKS entries per target. With --base-mutations (the list on the base the change
     is judged against), every base entry must still be present by name and, while its text still matches its target
     exactly once, with identical content: a break can be re-pointed only after the code it targeted changed, and
     each re-pointing is printed for review (PR-09 review finding A1). A change cannot shrink or weaken the list that
     judges it without also editing this file or the workflow, which shows in its diff (Human Gate decision
     2026-12-24; a governing pin in the trusted gate follows in the next rulings PR).
  2. Every break must match its target file exactly once: no match (the list went stale) or more than one match
     (ambiguous) fails before anything runs.
  3. Controls: both self-tests must pass on an unmodified copy of the tree, and print their summary line.
  4. Each break runs in its own full copy of the tree (real copies, not links, so nothing a test does in its copy
     reaches the repository). A break is CAUGHT only when its self-test exits non-zero AND still prints its summary
     line (it ran and reported a failure). A pass, a crash or a timeout is a SURVIVOR.
  5. The repository must be unchanged after the run: every file under it except .git, tracked, untracked or ignored,
     by path, mode and content (Sourcery finding on PR #51: git status misses ignored files and edits to files that
     were already untracked).
Exit 0 only when every break is caught, 1 otherwise, 2 if the run could not start.
"""
import ast
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
MIN_BREAKS = {"V": 41, "S": 34}    # the list's size when this floor was set; raise it as breaks are added
TIMEOUT = int(os.environ.get("ZINV_TIMEOUT", "900"))   # seconds per self-test run; a timeout is a survivor
TARGETS = (("V", "kit/deploy/validate_deployment.py", "kit/deploy/test_deployment.py", ("--require-lifecycle",),
            re.compile(r"^\d+/\d+ deployment self-tests passed", re.M)),
           ("S", "kit/deploy/check_repository_settings.py", "kit/deploy/test_settings.py", (),
            re.compile(r"^\d+/\d+ settings self-tests passed", re.M)))


def repo_state(repo):
    """Every path under REPO except .git (tracked, untracked and ignored alike): its mode, and its content (a file's
    bytes, a link's target). Directories count too, so an added empty directory is a change."""
    h = hashlib.sha256()
    for root, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs if not (root == repo and d == ".git"))
        for name in sorted(dirs) + sorted(files):
            p = os.path.join(root, name)
            rel = os.path.relpath(p, repo)
            st = os.lstat(p)
            h.update(rel.encode() + b"\0" + oct(st.st_mode).encode() + b"\0")
            if os.path.islink(p):
                h.update(os.readlink(p).encode())
            elif os.path.isfile(p):
                with open(p, "rb") as fh:
                    h.update(hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


def copy_tree(repo, dest):
    """A full, real copy of the work tree without .git (the self-tests build their own Git fixtures)."""
    shutil.copytree(repo, dest, symlinks=True, ignore=lambda d, names: [n for n in names if n in (".git", "__pycache__")])
    return dest


def run_test(tree, test, args):
    try:
        cp = subprocess.run([sys.executable, "-I", "-B", os.path.join(tree, test), *args], capture_output=True,
                            text=True, cwd=tree, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, "", f"(timed out after {TIMEOUT} s)"
    lines = [l for l in cp.stdout.splitlines() if l.strip()]
    return cp.returncode, cp.stdout, (lines[-1] if lines else "(no output)")


BREAKS_REL = "kit/deploy/inversions/mutations.py"


def parse_breaks(text, label):
    """A break list read as data, never executed: an optional docstring and V/S list assignments (= or +=) of
    3-string entries; unique names; text must encode as UTF-8. Anything else is ValueError."""
    tree = ast.parse(text, filename=label)
    out = {"V": [], "S": []}
    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) \
                and isinstance(node.value.value, str):
            continue
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in out:
            key, value, reset = node.targets[0].id, node.value, True
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add) and isinstance(node.target, ast.Name) \
                and node.target.id in out:
            key, value, reset = node.target.id, node.value, False
        else:
            raise ValueError(f"{label} line {getattr(node, 'lineno', '?')}: only a docstring and V/S list assignments")
        if not isinstance(value, ast.List):
            raise ValueError(f"{label} line {node.lineno}: {key} must be assigned a list literal")
        items = ast.literal_eval(value)
        if not all(isinstance(e, (list, tuple)) and len(e) == 3 and all(isinstance(x, str) for x in e) for e in items):
            raise ValueError(f"{label} line {node.lineno}: every {key} entry must be three strings")
        for e in items:
            for x in e:
                x.encode("utf-8")
        out[key] = ([] if reset else out[key]) + [tuple(e) for e in items]
    for key, entries in out.items():
        if len({e[0] for e in entries}) != len(entries):
            raise ValueError(f"{label}: duplicate {key} break names")
    return out


def load(path):
    with open(path, encoding="utf-8") as fh:
        return parse_breaks(fh.read(), path)


def load_ref(repo, ref):
    """(list or None, message). None means REF resolves but holds no break list (first introduction)."""
    if subprocess.run(["git", "-C", repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}"],
                      capture_output=True).returncode != 0:
        raise ValueError(f"base ref {ref!r} cannot be resolved")
    ls = subprocess.run(["git", "-C", repo, "ls-tree", ref, "--", BREAKS_REL], capture_output=True)
    if ls.returncode != 0:
        raise ValueError(f"the tree of base ref {ref!r} cannot be read")
    if not ls.stdout.strip():
        return None, f"no break list on {ref} (first introduction)"
    show = subprocess.run(["git", "-C", repo, "show", f"{ref}:{BREAKS_REL}"], capture_output=True)
    if show.returncode != 0:
        raise ValueError(f"the break list at base ref {ref!r} cannot be read")
    return parse_breaks(show.stdout.decode("utf-8"), f"{ref}:{BREAKS_REL}"), f"base list taken from {ref}"


def main(argv):
    args = list(argv[1:])
    opts = {"--mutations": os.path.join(HERE, "mutations.py"), "--base-mutations": None, "--base-ref": None}
    for opt in opts:
        if opt in args:
            i = args.index(opt)
            if i + 1 >= len(args):
                print(f"INVERSIONS: could not start: {opt} needs a file")
                return 2
            opts[opt] = args[i + 1]
            del args[i:i + 2]
    if len(args) > 1 or any(a.startswith("--") for a in args):
        print(f"INVERSIONS: could not start: unexpected arguments {args}")
        return 2
    repo = os.path.abspath(args[0] if args else os.path.dirname(os.path.dirname(os.path.dirname(HERE))))
    if opts["--base-mutations"] and opts["--base-ref"]:
        print("INVERSIONS: could not start: give --base-mutations or --base-ref, not both")
        return 2
    try:
        ns = load(opts["--mutations"])
        base = load(opts["--base-mutations"]) if opts["--base-mutations"] else None
        if opts["--base-ref"]:
            base, msg = load_ref(repo, opts["--base-ref"])
            print(f"BASE    {msg}")
        before = repo_state(repo)
    except Exception as e:
        print(f"INVERSIONS: could not start: {type(e).__name__}: {e}")
        return 2

    guard = [f"{k}: {len(ns[k])} breaks, fewer than the floor of {MIN_BREAKS[k]}" for k in ("V", "S")
             if len(ns[k]) < MIN_BREAKS[k]]
    repointed = []
    if base is not None:
        bodies = {k: open(os.path.join(repo, t), encoding="utf-8").read() for k, t, *_ in TARGETS}
        for k in ("V", "S"):
            have = {n: (o, w) for n, o, w in ns[k]}
            for n, o, w in base[k]:
                if n not in have:
                    guard.append(f"{k} '{n}': in the base list but not in this one")
                elif have[n] != (o, w):
                    if bodies[k].count(o) == 1:
                        guard.append(f"{k} '{n}': content changed although its base text still matches the code")
                    else:
                        repointed.append(f"{k} '{n}'")
    if guard:
        print("\n".join("SHRUNK  " + g for g in guard))
        print(f"INVERSIONS: FAIL — the break list was cut ({len(guard)} problem(s)); nothing was run")
        return 1
    print(f"GUARD   list holds {len(ns['V'])} V and {len(ns['S'])} S breaks (floor {MIN_BREAKS['V']} and "
          f"{MIN_BREAKS['S']}); " + ("every base entry present, content unchanged unless stale"
                                     if base is not None else "no base list given"))
    for r in repointed:
        print(f"REPOINT {r}: its base text no longer matches the code, so it was re-pointed (review this)")

    bad = []
    for key, target, _, _, _ in TARGETS:
        body = open(os.path.join(repo, target), encoding="utf-8").read()
        for name, old, _new in ns[key]:
            n = body.count(old)
            if n != 1:
                bad.append(f"{key} '{name}': matches {target} {n} times " +
                           ("(stale: must be exactly 1)" if n == 0 else "(ambiguous: must be exactly 1)"))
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
                with open(f, "w", encoding="utf-8") as fh:
                    fh.write(base.replace(old, new, 1))
                code, out, last = run_test(tree, test, targs)
                ok = code not in (0, None) and bool(summary.search(out))
                caught += ok
                print(("CAUGHT    " if ok else "SURVIVED  ") + f"{target}: {name} | exit {code} | {last}")
                shutil.rmtree(tree, ignore_errors=True)
            totals[key] = (caught, len(ns[key]))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    after = repo_state(repo)
    unchanged = after == before
    if not unchanged:
        print("FAIL  the repository changed during the run (a file's content or mode, or a file added or removed)")
    v, s = totals["V"], totals["S"]
    ok = unchanged and v[0] == v[1] and s[0] == s[1]
    print(f"INVERSIONS: {'PASS' if ok else 'FAIL'} — validator {v[0]}/{v[1]} caught; settings {s[0]}/{s[1]} caught "
          f"(controls PASS first; repository {'unchanged' if unchanged else 'CHANGED'})")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
