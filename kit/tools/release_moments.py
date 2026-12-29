#!/usr/bin/env python3
"""Step 3c of verify_slim.py: the v41 and v42 release tests, each at the moment in Central's history that it describes.

    python3 -I -B kit/tools/release_moments.py <assembled layer> <result.json>     # started by verify_slim.py

These 67 tests state facts such as "still a candidate" or "version 41.0". They were true at four commits and are false on Zero's
main, which has moved on. Each one runs unmodified in a throwaway copy of the complete old tree at its own commit. A pass shows
that the release was in that state at that moment. It says nothing about how Zero behaves today.

The Git references of each copy are set by this step (disclosed substitution). MOMENTS.json holds them with their sources.

24 of the 67 cannot catch a wrong record: 20 compare a fixed value with itself and 4 check only a length. They are run, but they
count as evidence of nothing. test_release_claims.py proves each of those 24 claims separately (EVIDENCE.json is the matrix).

Nothing is skipped and there is no other context to fall back to: anything missing, extra, altered or misassigned fails."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

spec = importlib.util.spec_from_file_location("slim_for_moments", Path(__file__).resolve().parents[1] / "verify_slim.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)

SOURCE = S.KIT / "release_moments"
FILES = ("OBJECTS.txt", "release_history.pack", "MOMENTS.json", "MAIN_BEFORE_V41_PROMOTION.json", "EVIDENCE.json", "test_release_claims.py")
# The assignment is fixed here, not only in the file: a test moved to another moment is refused even if it would pass there.
MOMENTS_SHA256 = "014ec69f77c26725781dc845d9ce084381ac5ab2a86ba28f16a599675a7ec5f7"
RECORD_SHA256 = "de47217ca5b107b1a3925b821eb26771b0201c7cb5d428fd053db1618933f61e"
EVIDENCE_SHA256 = "8ef3915ccddddeb9291eda6dc5057cd2802bb15d0fd820383127475e3f3b3fe9"
TESTS, CLAIMS = 67, 24
R8H = "62bd3c9f54d46034181c9d94a443757a857423c1"           # its change list against the candidate commit is compared
FROZEN = "packages/"                                       # old files Zero still has are taken from its frozen packages only

READS = 'READS = {"rev-parse", "show", "cat-file", "merge-base", "status"}'
CHECK = "words[1] not in READS"
if S.GUARD.count(READS) != 1 or S.GUARD.count(CHECK) != 1:
    raise SystemExit("FAIL  release moments: the guard of verify_slim.py is not the one this step extends")
# These tests also read the branch name and a list of changed names. Exactly those two forms are added, and only here.
GUARD = S.GUARD.replace(CHECK, '(words[1] not in READS and words[1:] != ["branch", "--show-current"] '
                               'and not (words[1:3] == ["diff", "--name-only"] and len(words) == 5 and all(len(w) == 40 for w in words[3:])))')


# Notes every file of the old tree whose code Python runs in the process, and writes the list at the end, also when a test fails.
GUARD += r"""
ran, old_tree = set(), os.path.realpath(os.environ["ZERVAN_OLD_TREE"]) + os.sep
def note(event, args):
    if event == "exec" and hasattr(args[0], "co_filename"):
        p = args[0].co_filename
        p = p if p[:1] == "<" else os.path.realpath(p)            # "<...>": Python itself or text, not a file
        if p.startswith(old_tree): ran.add(p[len(old_tree):])
sys.addaudithook(note)
"""
GUARD_END = r"""
with open(os.path.join(scratch, "ran.json"), "w") as f: f.write("[" + ", ".join('"' + p + '"' for p in sorted(ran)) + "]")
""" + S.GUARD_END


def fail(msg: str) -> None:
    S.fail(f"release moments: {msg}")


def load(source: Path) -> tuple[dict, dict]:
    for name in FILES:
        if not (source / name).is_file() or (source / name).is_symlink():
            fail(f"missing {name}")
    if S.sha256(source / "MAIN_BEFORE_V41_PROMOTION.json") != RECORD_SHA256:
        fail("MAIN_BEFORE_V41_PROMOTION.json is not the pinned record")
    found = []
    for name, want in (("MOMENTS.json", MOMENTS_SHA256), ("EVIDENCE.json", EVIDENCE_SHA256)):
        if S.sha256(source / name) != want:
            fail(f"{name} is not the pinned assignment")
        found.append(json.loads((source / name).read_text(encoding="utf-8")))
    return found[0], found[1]


def assigned(moments: dict, qualified: dict[str, list[str]]) -> dict[str, list[str]]:
    """The tests of this step per test folder: each assigned once, and each one qualified."""
    found: dict[str, list[str]] = {}
    for m in moments["moments"]:
        for start, ids in m["tests"].items():
            found.setdefault(start, []).extend(ids)
    every = [(s, i) for s, ids in found.items() for i in ids]
    if len(every) != TESTS or len(set(every)) != TESTS:
        fail(f"{len(set(every))} tests assigned, expected {TESTS}, each once")
    for start, i in every:
        if i not in qualified.get(start, []):
            fail(f"{i} is not a qualified test")
    return found


class Store:
    """The Git objects of all moments: the shipped pack, and the old files that Zero still holds in its frozen packages."""

    def __init__(self, folder: Path, assembled: Path, moments: dict, source: Path) -> None:
        self.folder, self.tree, self.moments = folder, folder / "store", moments
        self.tree.mkdir()
        self.git("init", "-q", "-b", "main")
        if self.git("unpack-objects", "-q", data=(source / "release_history.pack").read_bytes()):   # Git recomputes every ID
            fail("the pack holds more than its objects")
        rows = [l.split(" ", 3) for l in (source / "OBJECTS.txt").read_text(encoding="utf-8").splitlines()]
        if any(len(r) != 4 for r in rows) or [r[0] for r in rows] != sorted({r[0] for r in rows}):
            fail("OBJECTS.txt is not one sorted line per object")
        have = self.list()
        packed = [" ".join(r[:3]) for r in rows if r[3] == "pack"]
        if have != packed:
            fail(f"the pack differs from OBJECTS.txt, e.g. {sorted(set(have) ^ set(packed))[:1]}")
        kept = [r for r in rows if r[3] != "pack"]
        for r in kept:
            p = assembled / r[3]
            if not r[3].startswith(FROZEN) or ".." in r[3].split("/") or not p.is_file() or p.is_symlink():
                fail(f"no frozen file for {r[0]}: {r[3]}")
        ids = self.git("hash-object", "-w", "--no-filters", "--stdin-paths",
                       data="".join(f"{assembled / r[3]}\n" for r in kept).encode()).splitlines()
        wrong = [r for r, i in zip(kept, ids) if r[0] != i]
        if wrong or len(ids) != len(kept):
            fail(f"{wrong[0][3] if wrong else 'a frozen file'} is not the file that the history names")
        if self.list() != [" ".join(r[:3]) for r in rows]:
            fail("the objects differ from OBJECTS.txt")
        # The four moments, not OBJECTS.txt, decide what belongs.
        needed = set(moments["commits"])
        for m in moments["moments"]:
            if self.git("rev-parse", "--verify", m["commit"] + "^{tree}") != m["tree"]:
                fail(f"{m['name']}: its commit does not have the recorded tree")
            needed |= self.under(m["commit"], True)
        needed |= self.under(R8H, False)
        surplus = sorted({r[0] for r in rows} ^ needed)
        if surplus:
            fail(f"{len(rows)} objects, but the moments need exactly {len(needed)}, e.g. {surplus[0]}")
        # The parents of a commit are listed when they are here; where none is, history ends (Git calls this shallow).
        commits = set(moments["commits"])
        ends = [c for c in sorted(commits) if not set(self.git("cat-file", "commit", c).split("\n\n")[0].split()) & (commits - {c})]
        (self.tree / ".git" / "shallow").write_text("".join(c + "\n" for c in ends))

    def list(self) -> list[str]:
        return self.git("cat-file", "--batch-all-objects", "--batch-check=%(objectname) %(objecttype) %(objectsize)").splitlines()

    def under(self, commit: str, files: bool) -> set[str]:
        lines = self.git("ls-tree", "-r", "-t", commit).splitlines()
        found = {l.split()[2] for l in lines if files or l.split()[1] == "tree"}
        return found | {self.git("rev-parse", "--verify", commit + "^{tree}")}

    env = S.History.env

    def git(self, *args: str, data: bytes = b"") -> str:
        cp = subprocess.run(["git", "-c", "user.name=slim-zero", "-c", "user.email=slim-zero@local", *args], cwd=self.tree,
                            env=self.env(self.folder), input=data, capture_output=True, timeout=300)
        if cp.returncode != 0:
            fail(f"git {args[0]}: {cp.stderr.decode(errors='replace').strip()[:200]}")
        return cp.stdout.decode(errors="replace").strip()


class Moment(S.History):
    """A throwaway copy of the complete old tree at one moment, with the references of that moment."""

    def __init__(self, folder: Path, store: Store, moment: dict, source: Path) -> None:
        self.folder, self.tree, self.runs, self.moment = folder, folder / "zervan", 0, moment
        folder.mkdir()
        self.tree.mkdir()
        shutil.copytree(store.tree / ".git", self.tree / ".git")
        for ref, commit in moment["references"].items():
            self.git("update-ref", ref, commit)
        self.git("symbolic-ref", "HEAD", "refs/heads/" + moment["branch"])
        if self.git("rev-parse", "HEAD") != moment["commit"]:
            fail(f"{moment['name']}: its branch is not at its commit")
        self.git("read-tree", "HEAD")
        self.git("checkout-index", "-a", "-q")
        if self.git("status", "--porcelain", "--ignored"):
            fail(f"{moment['name']}: the copy is not the recorded tree")
        self.claims = folder / "claims"
        self.claims.mkdir()
        for name in ("test_release_claims.py", "MAIN_BEFORE_V41_PROMOTION.json"):
            shutil.copy2(source / name, self.claims / name)

    git = Store.git

    def env(self, scratch: Path) -> dict:
        return {**super().env(scratch), "ZERVAN_OLD_TREE": str(self.tree)}

    def python(self, code: str, *args: str):
        saved, S.GUARD, S.GUARD_END = (S.GUARD, S.GUARD_END), GUARD, GUARD_END
        try:
            return super().python(code, *args)
        finally:
            S.GUARD, S.GUARD_END = saved

    def state(self) -> dict[str, str]:
        return {p.relative_to(self.folder).as_posix(): S.identity(p) for r in (self.tree, self.claims) for p in S.walk(r)}

    def run(self, name: str, start: str | None) -> str:
        """One test in a process of its own. start None: a claim test, from its own folder beside the old tree."""
        listed = self.folder / "listed.json"
        listed.write_text(json.dumps({start or "": [name]}))
        cp, scratch = self.python(S.RUNNER, str(self.tree if start else self.claims), start or "", str(listed), "{scratch}/result.json", "")
        if cp.returncode != 0 or not (scratch / "result.json").is_file():
            return f"exit {cp.returncode}: {cp.stderr.strip()[-300:]}"
        found = json.loads((scratch / "result.json").read_text())
        return found[name] if list(found) == [name] else "not found"


def same_as_today(m: Moment, assembled: Path, name: str, start: str | None) -> set[str]:
    """Every file of the old tree whose code ran in the last process is the file that Zero ships today, byte for byte: the test,
    its checker and whatever they load. Python reported the files as it ran them, so nothing depends on how a path is written."""
    ran = set(json.loads((m.folder / f"scratch-{m.runs}" / "ran.json").read_text()))
    if start and f"{start}/{name.split('.')[0]}.py" not in ran:
        fail(f"{m.moment['name']}: {name} ran without its own file")
    for rel in sorted(ran):
        now, then = assembled / rel, m.tree / rel
        if not now.is_file() or now.is_symlink() or now.read_bytes() != then.read_bytes():
            fail(f"{m.moment['name']}: {rel} is not the file that Zero ships")
    return ran


def check(assembled: Path, qualified: dict[str, list[str]], source: Path = SOURCE, only: set[str] | None = None) -> str:
    """Step 3c. only: a self-test may run some of the tests; the message then says how many."""
    moments, evidence = load(source)
    assigned(moments, qualified)
    done, proven, ran = 0, 0, set()
    with tempfile.TemporaryDirectory() as td:
        td = Path(td).resolve()
        store, rules = Store(td, assembled, moments, source), S.governing()
        for n, moment in enumerate(moments["moments"]):
            m = Moment(td / f"moment-{n}", store, moment, source)
            state = m.state()
            claims = [c["evidence_test"] for c in evidence["claims"] if c["moment"] == moment["name"]]
            for name, start in [*((i, s) for s, ids in moment["tests"].items() for i in ids), *((c, None) for c in claims)]:
                if only is not None and name not in only:
                    continue
                result = m.run(name, start)
                if result != "ok":
                    fail(f"{moment['name']}: {name} {result}")
                ran |= {(n, f) for f in same_as_today(m, assembled, name, start)}
                changed = S.changes(state, m.state()) + S.changes(rules, S.governing())
                if changed:
                    fail(f"{moment['name']}: {name} left {len(changed)} change(s), e.g. {changed[0]}")
                done, proven = done + bool(start), proven + (not start)
    if only is None and (done, proven) != (TESTS, CLAIMS):
        fail(f"{done} tests and {proven} claim tests ran, expected {TESTS} and {CLAIMS}")
    return f"{done}/{done if only is not None else TESTS} at {len(moments['moments'])} moments; {proven} separate claim tests; {len(ran)} old code files ran, all as Zero ships them"


def main() -> int:
    t0 = time.monotonic()
    qualified = json.loads((S.KIT / "QUALIFIED_TESTS.json").read_text(encoding="utf-8"))
    detail = check(Path(sys.argv[1]).resolve(), qualified)
    Path(sys.argv[2]).write_text(json.dumps(assigned(load(SOURCE)[0], qualified)))
    print(f"{detail}; {time.monotonic() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
