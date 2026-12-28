#!/usr/bin/env python3
"""Self-test of the bound-history step of verify_slim.py. Runs in temporary folders; the repository is not touched.

    python3 -I -B kit/tools/test_slim_history.py

The step must fail, never skip or fall back, when the history is missing, altered, incomplete, larger than listed or not the one
the contracts name; when a test, a validator or a control does not do what it must; and when anything is changed or attempted
outside a process's own scratch folder."""
import contextlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("slim_under_test", Path(__file__).resolve().parents[1] / "verify_slim.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
results = []
ONE = "test_v40_candidate_control_plane.ControlPlaneAcceptanceFixtures.test_fixture_01_valid_activation_enters_active_and_writes_event_one"


def check(name, good):
    results.append(bool(good))
    print(("PASS  " if good else "FAIL  ") + name)


def outcome(f, *a):
    """What f returns, or the message it fails or crashes with."""
    text = io.StringIO()
    try:
        with contextlib.redirect_stdout(text):
            return f(*a)
    except SystemExit:
        return text.getvalue().strip()
    except Exception as e:                                  # a crash is reported by the check it belongs to
        return f"CRASH {e!r}"


def fails(got, words):
    if not (isinstance(got, str) and got.startswith("FAIL  bound history: ") and words in got):
        print(f"      got: {got!r}"[:300])
        return False
    return True


with tempfile.TemporaryDirectory() as td:
    td = Path(td).resolve()
    layer = td / "layer"                                   # only what these tests read; verify_slim.py uses the whole layer
    for part in (S.LAYER, S.KIT_LAYER):
        for name in ("candidate/v40", "call", "canonical", "ZERVAN_5_6_CANONICAL_DEFINITIONS.md", "tests/test_v40_candidate_control_plane.py"):
            if (part / name).is_dir():
                shutil.copytree(part / name, layer / name, dirs_exist_ok=True)
            elif (part / name).is_file():
                (layer / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(part / name, layer / name)
    (layer / "Makefile").write_text("")
    number = iter(range(1000))

    def place(files):
        """A copy of the layer with some files replaced."""
        new = td / f"layer-{next(number)}"
        shutil.copytree(layer, new)
        for name, text in files.items():
            (new / name).write_text(text)
        return new

    def source(change):
        new = td / f"source-{next(number)}"
        shutil.copytree(S.HISTORY, new)
        change(new)
        return new

    def step(change=None, tree=layer, ids=(ONE,)):
        return outcome(S.check_history, tree, list(ids), source(change) if change else S.HISTORY)

    PACK, LIST = "v39_bound_history.pack", "OBJECTS.txt"
    lines = (S.HISTORY / LIST).read_text().splitlines()
    ids = [l.split()[0] for l in lines]
    commits = [l.split()[0] for l in lines if " commit " in l]

    def repack(d, keep, extra=()):
        with tempfile.TemporaryDirectory() as g:
            git = lambda *a, data=b"": subprocess.run(["git", *a], cwd=g, input=data, capture_output=True, check=True).stdout
            git("init", "-q")
            git("unpack-objects", "-q", data=(S.HISTORY / PACK).read_bytes())
            new = [git("hash-object", "-w", "--stdin", data=e).decode().strip() for e in extra]
            (d / PACK).write_bytes(git("pack-objects", "-q", "--stdout", data="".join(i + "\n" for i in [*keep, *new]).encode()))

    def altered(d):
        b = bytearray((d / PACK).read_bytes())
        b[len(b) // 2] ^= 1
        (d / PACK).write_bytes(b)

    def linked(d):
        (d / PACK).rename(d / "real")
        (d / PACK).symlink_to(d / "real")

    def without_commit(d):                                 # pack and list agree with each other, not with the contracts
        repack(d, [i for i in ids if i != commits[0]])
        (d / LIST).write_text("".join(l + "\n" for l in lines if not l.startswith(commits[0])))

    def listed_too(kind, content):                         # B-PR27-R1-01: one object more, in the pack and in the list
        def change(d):
            with tempfile.TemporaryDirectory() as g:
                git = lambda *a, data=b"": subprocess.run(["git", *a], cwd=g, input=data, capture_output=True, check=True).stdout
                git("init", "-q")
                git("unpack-objects", "-q", data=(S.HISTORY / PACK).read_bytes())
                new = git("hash-object", "-w", "-t", kind, "--stdin", "--literally", data=content).decode().strip()
                (d / PACK).write_bytes(git("pack-objects", "-q", "--stdout", data="".join(i + "\n" for i in [*ids, new]).encode()))
                (d / LIST).write_text("\n".join(sorted([*lines, f"{new} {kind} {len(content)}"])) + "\n")
        return change

    def without_file(d):                                   # pack and list agree, but a file the contracts name is gone
        gone = next(l for l in lines if " blob " in l)
        repack(d, [i for i in ids if i != gone.split()[0]])
        (d / LIST).write_text("".join(l + "\n" for l in lines if l != gone))

    check("HC1 the shipped history passes with a real test", step() == "1/1")
    for n, name, change, words in (
            (2, "a missing pack", lambda d: (d / PACK).unlink(), "missing v39_bound_history.pack"),
            (3, "a missing list", lambda d: (d / LIST).unlink(), "missing OBJECTS.txt"),
            (4, "a linked pack", linked, "missing v39_bound_history.pack"),
            (5, "one altered bit", altered, "git unpack-objects"),
            (6, "a pack cut short", lambda d: (d / PACK).write_bytes((d / PACK).read_bytes()[:-100]), "git unpack-objects"),
            (7, "bytes after the pack", lambda d: (d / PACK).write_bytes((d / PACK).read_bytes() + b"more"), "more than its objects"),
            (8, "one object fewer", lambda d: repack(d, ids[1:]), "differ from OBJECTS.txt"),
            (9, "one object more", lambda d: repack(d, ids, (b"extra",)), "differ from OBJECTS.txt"),
            (10, "a list that names an object the pack lacks", lambda d: (d / LIST).write_text("\n".join([*lines, "f" * 40 + " blob 1"]) + "\n"), "differ from OBJECTS.txt"),
            (11, "a pack and list without a commit the contracts name", without_commit, "not the three that the contracts name"),
            (41, "a 17th object that the list names too", listed_too("blob", b"extra"), "17 objects, but the contracts need exactly 16"),
            (42, "a 17th object that is an empty folder record, listed too", listed_too("tree", b""), "17 objects, but the contracts need exactly 16"),
            (43, "a file the contracts name missing from pack and list", without_file, "15 objects, but the contracts need exactly 16")):
        check(f"HC{n} fails on {name}", fails(step(change), words))

    active = S.CONTRACTS + "/wave1_reporting_production.operational_contract.json"
    plane = "candidate/v40/runtime/control_plane.py"
    text, code = (layer / active).read_text(), (layer / plane).read_text()
    bound = S.bound_commits(layer)[0]
    check("HC12 fails when the contract names another commit",
          fails(step(tree=place({active: text.replace(f'"commit": "{bound}"', f'"commit": "{"0" * 40}"')})), "not the three that the contracts name"))
    check("HC13 fails when the untouched contract cannot activate",
          fails(step(tree=place({active: text.replace('"authority_state": "NONE"', '"authority_state": "FULL"')})), "did not refuse to activate on Zero's own main"))
    check("HC14 fails when the control plane activates on Zero's own main",
          fails(step(tree=place({plane: code.replace("failures = validate_contract(self.contract)", "failures = []")})), "did not refuse to activate on Zero's own main"))
    validator = "candidate/v40/tools/validate_operational_contract.py"
    moved = (layer / validator).read_text().replace('["git", "rev-parse", "origin/main"]', '["git", "rev-parse", "main"]')
    check("HC15 fails when activation is refused on the bound commit", fails(step(tree=place({validator: moved})), "does not activate on the commit it is bound to"))
    for n, v in ((16, S.VALIDATORS[0]), (17, S.VALIDATORS[1])):
        check(f"HC{n} fails when {Path(v).name} fails", fails(step(tree=place({v: (layer / v).read_text().replace("def main() -> int:\n", "def main() -> int:\n    return 1\n")})), f"{v} exit 1"))

    HEAD = "import os, socket, subprocess, sys, tempfile, unittest\nfrom pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n"
    FILE = "tests/test_probe.py"

    def probe(body):
        return step(tree=place({FILE: HEAD + "class T(unittest.TestCase):\n    def test_a(self):\n        " + body.replace("\n", "\n        ") + "\n"}), ids=("test_probe.T.test_a",))

    check("HC18 a test may write in its own scratch folder and read with Git",
          probe("with tempfile.TemporaryDirectory() as d: (Path(d) / 'x').write_text('x')\nsubprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, check=True, capture_output=True)") == "1/1")
    for n, name, body in (
            (19, "a failing test", "self.fail()"),
            (20, "a skipped test", "self.skipTest('x')")):
        check(f"HC{n} fails on {name}", fails(probe(body), "test_probe.T.test_a " + ("FAIL" if n == 19 else "SKIP")))
    check("HC21 fails on a test that does not exist", fails(step(ids=("test_probe.T.test_a",)), "not found"))
    hide = "try: {}\nexcept Exception: pass"
    victim = td / "victim"
    victim.write_text("x")
    for n, name, body in (
            (22, "writing into its context", "(ROOT / 'leak').write_text('x')"),
            (23, "writing outside it", f"open({str(victim)!r}, 'w')"),
            (24, "removing a file outside it", f"os.remove({str(victim)!r})"),
            (25, "replacing a file outside it", f"Path(os.environ['TMPDIR'], 'n').write_text('n'); os.replace(os.environ['TMPDIR'] + '/n', {str(victim)!r})"),
            (26, "writing through a link in its scratch folder", f"os.symlink({str(victim)!r}, os.environ['TMPDIR'] + '/l'); open(os.environ['TMPDIR'] + '/l', 'w')"),
            (27, "a Git command that writes", "subprocess.run(['git', 'update-ref', 'refs/heads/main', 'origin/main'], cwd=ROOT)"),
            (40, "a reading Git command that writes its result to a file", "subprocess.run(['git', 'show', '--output=leak', 'main'], cwd=ROOT)"),
            (28, "Git settings passed on the way", "subprocess.run(['git', 'status'], cwd=ROOT, env={'GIT_DIR': '/x'})"),
            (29, "another program", "subprocess.run([sys.executable, '-c', ''])"),
            (30, "a shell", "os.system('true')"),
            (31, "the network", "socket.create_connection(('127.0.0.1', 9), 1)")):
        check(f"HC{n} refuses {name}, even when the test hides the refusal", fails(probe(hide.format(body)), "refused"))
    check("HC32 nothing outside was touched", victim.is_file() and victim.read_text() == "x")

    guard, S.GUARD = S.GUARD, "import os, sys\nrefused = []\n"      # without the guard, the comparison after each test must still notice
    try:
        for n, name, body in (
                (33, "a new file", "(ROOT / 'leak').write_text('x')"),
                (34, "a changed file", "(ROOT / 'Makefile').write_text('x')"),
                (35, "a moved reference", "subprocess.run(['git', 'update-ref', 'refs/remotes/origin/main', 'main'], cwd=ROOT, check=True)"),
                (36, "a changed Git setting", "subprocess.run(['git', 'config', 'user.name', 'x'], cwd=ROOT, check=True)")):
            check(f"HC{n} notices {name} left by a test, and names the test", fails(probe(body), "test_probe.T.test_a left"))
    finally:
        S.GUARD = guard

    q = {"tests": json.loads((S.KIT / "QUALIFIED_TESTS.json").read_text())["tests"]}
    mine = S.history_ids(q)
    check("HC37 thirty-three qualified tests need the history, each once", len(mine) == len(set(mine)) == 33)
    check("HC38 fails when one of them is no longer qualified",
          fails(outcome(S.history_ids, {"tests": [i for i in q["tests"] if not i.endswith("rejects_canonical_hash_drift")]}), "is not a qualified test"))
    saved = {k: os.environ.get(k) for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    try:
        os.environ.update(GIT_DIR=str(td / "other.git"), GIT_WORK_TREE=str(td), GIT_INDEX_FILE=str(td / "index"))
        check("HC39 Git settings inherited from outside do not redirect the context",
              step() == "1/1" and not (td / "other.git").exists() and not (td / "index").exists())
    finally:
        for k, v in saved.items():
            os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
