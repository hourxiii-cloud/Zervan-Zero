#!/usr/bin/env python3
"""Self-test of the release-moments step (kit/tools/release_moments.py). Runs in temporary folders; the repository is not touched.

    python3 -I -B kit/tools/test_release_moments.py

1. The step must fail, never skip or fall back, when its history, assignment, references or copies are not exactly right.
2. EVIDENCE.json is carried out: each of the 24 claim tests must fail when its record is damaged and when the old checker's answer
   is damaged, and each of the other 43 original tests must fail on its own damage. Each passes first, on the untouched moment.
   Only a failed assertion counts. An error, a crash or a refusal does not."""
import contextlib
import copy
import importlib.util
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("moments_under_test", Path(__file__).resolve().parent / "release_moments.py")
R = importlib.util.module_from_spec(spec)
spec.loader.exec_module(R)
S = R.S
results = []


def check(name, good):
    results.append(bool(good))
    print(("PASS  " if good else "FAIL  ") + name)


def outcome(f, *a, **k):
    text = io.StringIO()
    try:
        with contextlib.redirect_stdout(text):
            return f(*a, **k)
    except SystemExit:
        return text.getvalue().strip()
    except Exception as e:
        return f"CRASH {e!r}"


def fails(got, words):
    if not (isinstance(got, str) and got.startswith("FAIL  release moments: ") and words in got):
        print(f"      got: {got!r}"[:300])
        return False
    return True


def damaged(m, d):
    """Carry out one damage from EVIDENCE.json in a throwaway copy, and return how to undo it."""
    if "reference" in d:
        old = m.git("rev-parse", d["reference"])
        m.git("update-ref", d["reference"], d["to"])
        return lambda: m.git("update-ref", d["reference"], old)
    if "add" in d:
        p = m.tree / d["add"]
        assert not p.exists()
        p.write_text(d["text"])
        return p.unlink
    p = m.claims / d["record"] if "record" in d else m.tree / d["file"]
    old = p.read_bytes()
    new = old.decode().replace(d["old"], d["new"]).encode()
    if new == old:
        raise SystemExit(f"FAIL  the damage changes nothing: {d}")
    p.write_bytes(new)
    return lambda: p.write_bytes(old)


with tempfile.TemporaryDirectory() as td:
    td = Path(td).resolve()
    layer = td / "layer"
    shutil.copytree(S.LAYER, layer)
    shutil.copytree(S.KIT_LAYER, layer, dirs_exist_ok=True)
    qualified = json.loads((S.KIT / "QUALIFIED_TESTS.json").read_text())
    MOMENTS, EVIDENCE = R.load(R.SOURCE)
    number = iter(range(10000))
    ONE = "test_v42_regression.CandidateV42RegressionTests.test_promoted_identity"

    def step(change=None, tree=layer, only=(ONE,), pinned=False, q=qualified):
        """The step on a changed copy of its files. pinned: the changed MOMENTS.json is pinned too, so later checks must see it."""
        source = R.SOURCE
        if change:
            source = td / f"source-{next(number)}"
            shutil.copytree(R.SOURCE, source)
            change(source)
        saved = R.MOMENTS_SHA256
        if pinned:
            R.MOMENTS_SHA256 = S.sha256(source / "MOMENTS.json")
        try:
            return outcome(R.check, tree, q, source, set(only))
        finally:
            R.MOMENTS_SHA256 = saved

    def edit(change):
        def write(d):
            data = copy.deepcopy(MOMENTS)
            change(data["moments"], data)
            (d / "MOMENTS.json").write_text(json.dumps(data))
        return write

    PACK, LIST = "release_history.pack", "OBJECTS.txt"
    lines = (R.SOURCE / LIST).read_text().splitlines()
    packed = [l.split()[0] for l in lines if l.endswith(" pack")]
    frozen = next(l for l in lines if not l.endswith(" pack"))

    def repack(d, keep, extra=()):
        with tempfile.TemporaryDirectory() as g:
            git = lambda *a, data=b"": subprocess.run(["git", *a], cwd=g, input=data, capture_output=True, check=True).stdout
            git("init", "-q")
            git("unpack-objects", "-q", data=(R.SOURCE / PACK).read_bytes())
            new = [git("hash-object", "-w", "--stdin", data=e).decode().strip() for e in extra]
            (d / PACK).write_bytes(git("pack-objects", "-q", "--stdout", data="".join(i + "\n" for i in [*keep, *new]).encode()))
            return new

    def altered(d):
        b = bytearray((d / PACK).read_bytes())
        b[len(b) // 2] ^= 1
        (d / PACK).write_bytes(b)

    def listed_too(d):
        new = repack(d, packed, (b"extra",))
        (d / LIST).write_text("\n".join(sorted([*lines, f"{new[0]} blob 5 pack"])) + "\n")

    def gone_from_both(d):
        gone = next(l for l in lines if " blob " in l and l.endswith(" pack")).split()[0]
        repack(d, [i for i in packed if i != gone])
        (d / LIST).write_text("".join(l + "\n" for l in lines if not l.startswith(gone)))

    def swapped(d):                                        # another frozen file under the same object ID
        other = next(l for l in reversed(lines) if not l.endswith(" pack"))
        (d / LIST).write_text("".join((l.rsplit(" ", 1)[0] + " " + other.split(" ", 3)[3] if l == frozen else l) + "\n" for l in lines))

    def live(d):                                           # an old file taken from a file that Zero may change
        (d / LIST).write_text("".join((" ".join(l.split(" ")[:3]) + " VERSION" if l == frozen else l) + "\n" for l in lines))

    check("RM1 the shipped history passes with a real test", str(step()).startswith("1/1 "))
    for n, name, change, words in (
            (2, "a missing pack", lambda d: (d / PACK).unlink(), "missing release_history.pack"),
            (3, "a missing captured record", lambda d: (d / "MAIN_BEFORE_V41_PROMOTION.json").unlink(), "missing MAIN_BEFORE_V41_PROMOTION.json"),
            (4, "one altered bit", altered, "git unpack-objects"),
            (5, "a pack cut short", lambda d: (d / PACK).write_bytes((d / PACK).read_bytes()[:-100]), "git unpack-objects"),
            (6, "bytes after the pack", lambda d: (d / PACK).write_bytes((d / PACK).read_bytes() + b"more"), "more than its objects"),
            (7, "one object fewer", lambda d: repack(d, packed[1:]), "differs from OBJECTS.txt"),
            (8, "one object more", lambda d: repack(d, packed, (b"extra",)), "differs from OBJECTS.txt"),
            (9, "one object more that the list names too", listed_too, "916 objects, but the moments need exactly 915"),
            (10, "a file missing from pack and list", gone_from_both, "914 objects, but the moments need exactly 915"),
            (11, "a different frozen file for an old one", swapped, "is not the file that the history names"),
            (12, "an old file taken from a file outside the frozen packages", live, "no frozen file for"),
            (13, "a changed assignment", edit(lambda m, d: m[0].update(name="x")), "MOMENTS.json is not the pinned assignment"),
            (14, "a changed evidence matrix", lambda d: (d / "EVIDENCE.json").write_text("{}"), "EVIDENCE.json is not the pinned assignment")):
        check(f"RM{n} fails on {name}", fails(step(change), words))

    check("RM36 fails on a changed captured record", fails(step(lambda d: (d / "MAIN_BEFORE_V41_PROMOTION.json").write_text(
        (R.SOURCE / "MAIN_BEFORE_V41_PROMOTION.json").read_text().replace("21:00:59Z", "21:00:58Z"))), "is not the pinned record"))

    # A test may also pass at a moment that is not its own. The pinned assignment refuses that before anything runs.
    T, V = "tests", "test_canonical_version_authority_transition.CanonicalVersionAuthorityTransitionTests.test_version_unchanged"

    def moved(m, d):
        m[1]["tests"][T].remove(V)
        m[2]["tests"][T].append(V)
    if V not in MOMENTS["moments"][1]["tests"][T]:
        raise SystemExit("FAIL  the self-test names a test that is not assigned")
    check("RM15 the moved test really passes at the other moment", str(step(edit(moved), only=(V,), pinned=True)).startswith("1/1 "))
    check("RM16 and is still refused there", fails(step(edit(moved), only=(V,)), "not the pinned assignment"))
    A, B = MOMENTS["moments"][0]["commit"], MOMENTS["moments"][1]["commit"]
    for n, name, change, words in (
            (17, "a test assigned twice", lambda m, d: m[2]["tests"][T].append(V), "tests assigned, expected 67"),
            (18, "a test assigned nowhere", lambda m, d: m[1]["tests"][T].remove(V), "66 tests assigned, expected 67"),
            (19, "a moment with another tree", lambda m, d: m[3].update(tree=m[0]["tree"]), "does not have the recorded tree"),
            (20, "a moment at another commit", lambda m, d: m[3].update(commit=B, tree=m[1]["tree"]), "objects, but the moments need exactly"),
            (21, "a branch that is not at its commit", lambda m, d: m[3]["references"].update({"refs/heads/main": A}), "its branch is not at its commit"),
            (22, "one commit more", lambda m, d: d["commits"].append("0" * 40), "objects, but the moments need exactly")):
        check(f"RM{n} fails on {name}", fails(step(edit(change), pinned=True), words))
    check("RM23 fails when a test is no longer qualified",
          fails(step(q={**qualified, "candidate/v42/tests": [i for i in qualified["candidate/v42/tests"] if i != ONE]}), "is not a qualified test"))
    check("RM25 fails on a wrong count", fails(outcome(lambda: (setattr(R, "TESTS", 68), R.check(layer, qualified, R.SOURCE, {ONE}))[1]), "expected 68"))
    R.TESTS = 67

    # Every damage in EVIDENCE.json, at the moment of its test.
    names = {i for m in MOMENTS["moments"] for ids in m["tests"].values() for i in ids}
    weak, strong = [c["original_test"] for c in EVIDENCE["claims"]], [f["test"] for f in EVIDENCE["faults"]]
    check("RM26 the matrix covers each of the 67 exactly once: 24 claims and 43 others",
          (len(weak), len(strong)) == (24, 43) and sorted(weak + strong) == sorted(names))
    store = R.Store(td, layer, MOMENTS, R.SOURCE)
    rules = S.governing()
    seen = {}
    caught = {"record": 0, "checker": 0, "original": 0}
    for n, moment in enumerate(MOMENTS["moments"]):
        m = R.Moment(td / f"moment-{n}", store, moment, R.SOURCE)
        def state():                                       # without Git's own log of the references that this self-test moves
            return {k: v for k, v in m.state().items() if "/.git/logs" not in k}
        clean = state()
        jobs = [(c["evidence_test"], None, k, c[f"damaged_{k}"]) for c in EVIDENCE["claims"] if c["moment"] == moment["name"] for k in ("record", "checker")]
        jobs += [(f["test"], f["folder"], "original", f["damage"]) for f in EVIDENCE["faults"] if f["moment"] == moment["name"]]
        for name, start, kind, d in jobs:
            first = m.run(name, start)
            seen.setdefault(name, set()).update(json.loads((m.folder / f"scratch-{m.runs}" / "ran.json").read_text()))
            undo = damaged(m, d)
            then = m.run(name, start)
            undo()
            if (first, then) == ("ok", "FAIL"):
                caught[kind] += 1
            else:
                print(f"      {name}: untouched {first}, damaged {then}: {json.dumps(d)[:200]}")
        if clean != state():
            raise SystemExit("FAIL  the self-test did not restore its copy")
        probe = "claims/test_probe.py"
        if n == 0:
            for k, (name, body) in enumerate((("a Git command that writes", "['git', 'branch', 'x']"), ("a branch list", "['git', 'branch', '--list']"),
                                             ("a comparison that writes a file", "['git', 'diff', '--name-only', '--output=x', 'HEAD']"),
                                             ("a comparison with a working file", "['git', 'diff', '--name-only', 'HEAD']"),
                                             ("another program", "['true']"))):
                (m.folder / probe).write_text("import subprocess, unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n"
                                              f"        try: subprocess.run({body}, cwd='../zervan')\n        except Exception: pass\n")
                got = m.run("test_probe.T.test_a", None)
                check(f"RM{27 + k} refuses {name}, even when the test hides the refusal", "refused" in got)
                (m.folder / probe).unlink()
    check(f"RM32 each of the 24 claim tests catches a damaged record ({caught['record']}/24)", caught["record"] == 24)
    check(f"RM33 each of the 24 claim tests catches a damaged checker ({caught['checker']}/24)", caught["checker"] == 24)
    check(f"RM34 each of the other 43 original tests catches its own damage ({caught['original']}/43)", caught["original"] == 43)
    # B-PR31-R1-01: Zero's copy of each file that ran is changed, one at a time, and the step must refuse it by name. What ran is
    # listed by Python, for every test. The search below does not use that list: it reads which files the tests and checkers name.
    pairs = {f: name for name, files in sorted(seen.items(), reverse=True) for f in files}
    refused = 0
    for rel, name in sorted(pairs.items()):
        p, old = layer / rel, (layer / rel).read_bytes()
        p.write_bytes(old + b"\n")
        got = step(only=(name,))
        p.write_bytes(old)
        refused += fails(got, f"{rel} is not the file that Zero ships")
    check(f"RM24 fails when Zero's copy of any file that ran differs from the original ({refused}/{len(pairs)})", refused == len(pairs) > 24)
    tests = {f"{start}/{i.split('.')[0]}.py" for m in MOMENTS["moments"] for start, ids in m["tests"].items() for i in ids}
    checkers = {f"tools/{n}" for t in tests for n in re.findall(r"[\w/]*?(validate_\w+\.py)", (layer / t).read_text())}
    check(f"RM37 all {len(tests)} test files and the {len(checkers)} checkers they name are among them", len(tests) == 12 and tests | checkers <= set(pairs))
    check("RM38 the native v41 checker is among them", "tools/validate_native_v41_entry.py" in pairs)
    check("RM35 the real repository's Git settings and references are unchanged", rules == S.governing())

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
