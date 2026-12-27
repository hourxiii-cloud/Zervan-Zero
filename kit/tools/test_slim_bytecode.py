#!/usr/bin/env python3
"""Self-test of verify_slim.py's compiled-file and link handling. Runs in temporary folders; the repository is not touched.

    python3 -I -B kit/tools/test_slim_bytecode.py

A package may ship compiled Python files (zervan-core-main_5_6_bridge_patched does). They must be accepted when they are
unchanged and listed, and every other compiled file must still fail. Unchanged means same type, permissions and content."""
import contextlib
import importlib.util
import io
import os
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("slim_under_test", Path(__file__).resolve().parents[1] / "verify_slim.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
results = []
os.umask(0o022)


def check(name, good):
    results.append(bool(good))
    print(("PASS  " if good else "FAIL  ") + name)


def tree(files):
    root = Path(tempfile.mkdtemp(dir=TMP))
    for rel, data in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    return root


def run_step(mutate):
    root = tree({"pkg/a.py": b"x = 1\n", "pkg/__pycache__/a.cpython-313.pyc": b"shipped"})
    before = S.bytecode(root)
    mutate(root)
    return S.changes(before, S.bytecode(root))


def swap(p, make):
    """Replace a file with another kind of entry; the original stays beside the tree for a link to point at."""
    keep = p.parents[2].parent / (p.parents[2].name + "-original")
    p.rename(keep)
    make(p, keep)


def snap(mutate):
    """Changes that the repository snapshot reports."""
    root = tree({"layer1/a.txt": b"a", "kit/b.txt": b"b", "core/v/c.txt": b"c"})
    keep = S.REPO, S.LAYER, S.KIT, S.CORE
    S.REPO, S.LAYER, S.KIT, S.CORE = root, root / "layer1", root / "kit", root / "core" / "v"
    try:
        before = S.snapshot()
        mutate(root)
        return S.changes(before, S.snapshot())
    finally:
        S.REPO, S.LAYER, S.KIT, S.CORE = keep


def sums(files, listed, mutate=lambda root: None):
    """check_sums over a small repository: True when it accepts the tree."""
    root = tree({f"kit/{k}": v for k, v in files.items()})
    lst = root / "SUMS.txt"
    lst.write_text("".join(f"{S.hashlib.sha256(v).hexdigest()}  kit/{k}\n" for k, v in listed.items()))
    mutate(root)
    keep, S.REPO = S.REPO, root
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            S.check_sums(lst, root, [root / "kit"])
        return True
    except SystemExit:
        return False
    finally:
        S.REPO = keep


with tempfile.TemporaryDirectory() as TMP:
    check("BC1 a shipped compiled file that stays the same is accepted", run_step(lambda r: None) == [])
    check("BC2 a compiled file written during the run is caught",
          run_step(lambda r: (r / "pkg/__pycache__/b.cpython-313.pyc").write_bytes(b"n"))
          == ["written: pkg/__pycache__/b.cpython-313.pyc"])
    check("BC3 a shipped compiled file changed during the run is caught",
          run_step(lambda r: (r / "pkg/__pycache__/a.cpython-313.pyc").write_bytes(b"other"))
          == ["changed: pkg/__pycache__/a.cpython-313.pyc"])
    check("BC4 a shipped compiled file removed during the run is caught",
          run_step(lambda r: (r / "pkg/__pycache__/a.cpython-313.pyc").unlink())
          == ["removed: pkg/__pycache__/a.cpython-313.pyc"])
    check("BC5 a new, empty __pycache__ folder is caught", run_step(lambda r: (r / "other/__pycache__").mkdir(parents=True))
          == ["written: other/__pycache__"])
    check("BC6 a compiled file outside a __pycache__ folder is caught", run_step(lambda r: (r / "c.pyc").write_bytes(b"n"))
          == ["written: c.pyc"])
    src, pyc = {"a.py": b"x"}, {"__pycache__/a.cpython-313.pyc": b"shipped"}
    check("BC7 a compiled file listed in the sums file with the right hash is accepted", sums({**src, **pyc}, {**src, **pyc}))
    check("BC8 a compiled file that is not listed in the sums file is caught", not sums({**src, **pyc}, src))
    check("BC9 a listed compiled file with other bytes is caught",
          not sums({**src, "__pycache__/a.cpython-313.pyc": b"other"}, {**src, **pyc}))
    PYC = "pkg/__pycache__/a.cpython-313.pyc"
    changed = [f"changed: {PYC}"]
    check("BC10 a permission change is caught (Seat B, PR-21 R1)", run_step(lambda r: (r / PYC).chmod(0o755)) == changed)
    check("BC11 a set-user-ID bit is caught", run_step(lambda r: (r / PYC).chmod(0o4644)) == changed)
    check("BC12 a link to the same bytes in place of the file is caught (Seat B, PR-21 R1)",
          run_step(lambda r: swap(r / PYC, lambda p, k: p.symlink_to(k))) == changed)
    check("BC13 a folder in place of the file is caught", run_step(lambda r: swap(r / PYC, lambda p, k: p.mkdir())) == changed)
    check("BC14 a named pipe in place of the file is caught, without reading it",
          run_step(lambda r: swap(r / PYC, lambda p, k: os.mkfifo(p))) == changed)
    check("BC15 a permission change on the __pycache__ folder is caught",
          run_step(lambda r: (r / "pkg/__pycache__").chmod(0o700)) == ["changed: pkg/__pycache__"])
    check("BC16 a broken link written during the run is caught", run_step(lambda r: (r / "d.pyc").symlink_to("nowhere"))
          == ["written: d.pyc"])
    check("BC17 the repository snapshot accepts an unchanged tree", snap(lambda r: None) == [])
    check("BC18 the repository snapshot catches content, permission and type changes and a new folder",
          snap(lambda r: (r / "kit/b.txt").write_bytes(b"x")) == ["changed: kit/b.txt"]
          and snap(lambda r: (r / "kit/b.txt").chmod(0o755)) == ["changed: kit/b.txt"]
          and snap(lambda r: ((r / "kit/b.txt").rename(r / "b"), (r / "kit/b.txt").symlink_to(r / "b"))) == ["changed: kit/b.txt"]
          and snap(lambda r: (r / "layer1/new").mkdir()) == ["written: layer1/new"])
    both = {**src, **pyc}
    check("BC19 a listed file replaced by a link to the same bytes fails the sums check",
          not sums(both, both, lambda r: ((r / "kit/a.py").rename(r / "a"), (r / "kit/a.py").symlink_to(r / "a"))))
    check("BC20 an unlisted broken link fails the sums check", not sums(both, both, lambda r: (r / "kit/x").symlink_to("nowhere")))

    def relink(p):
        """Move a file or folder away and leave a link to it in its place: same names, same bytes."""
        keep = Path(tempfile.mkdtemp(dir=TMP)) / p.name
        p.rename(keep)
        p.symlink_to(keep)

    def verdict(call, mutate=lambda root: None):
        """True when one of the verifier's checks accepts a small repository after mutate."""
        files = {"layer1/d/a.txt": b"a", "kit/b.txt": b"b", "core/v/c.txt": b"c", "candidates/q/s/e.txt": b"e"}
        root = tree(files)
        line = lambda k, cut="": f"{S.hashlib.sha256(files[k]).hexdigest()}  {k[len(cut):]}\n"
        (root / "candidates/q/SHA256SUMS.txt").write_text(line("candidates/q/s/e.txt", "candidates/q/"))
        (root / "kit/CORE_R8_PIN.txt").write_text(line("core/v/c.txt"))
        (root / "kit/SUMS.txt").write_text(line("layer1/d/a.txt") + line("kit/b.txt")
                                           + f"{S.sha256(root / 'kit/CORE_R8_PIN.txt')}  kit/CORE_R8_PIN.txt\n")
        mutate(root)
        keep = S.REPO, S.LAYER, S.KIT, S.CORE
        S.REPO, S.LAYER, S.KIT, S.CORE = root, root / "layer1", root / "kit", root / "core" / "v"
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                call(root)
            return True
        except SystemExit:
            return False
        finally:
            S.REPO, S.LAYER, S.KIT, S.CORE = keep

    slim = lambda r: S.check_sums(r / "kit/SUMS.txt", r, [r / "layer1", r / "kit"])
    cand = lambda r: S.check_candidate(r / "candidates/q")
    core = lambda r: S.check_core()
    own = lambda r: S.require_own_location(str(r / "kit/b.txt"))
    check("BC21 sums, candidate, core and own-location checks accept an untouched repository",
          all(verdict(c) for c in (slim, cand, core, own)))
    check("BC22 a checksum list that is a link is refused (Seat B, PR-21 R2)", not verdict(slim, lambda r: relink(r / "kit/SUMS.txt")))
    check("BC23 a scope folder that is a link is refused (Seat B, PR-21 R2)",
          not verdict(slim, lambda r: relink(r / "layer1")) and not verdict(slim, lambda r: relink(r / "kit")))
    check("BC24 a link at any level of a candidate is refused", not any(
        verdict(cand, lambda r, x=x: relink(r / x)) for x in
        ("candidates", "candidates/q", "candidates/q/SHA256SUMS.txt", "candidates/q/s", "candidates/q/s/e.txt")))
    check("BC25 a link at any level of the core, or as its pin list, is refused", not any(
        verdict(core, lambda r, x=x: relink(r / x)) for x in ("core", "core/v", "core/v/c.txt", "kit/CORE_R8_PIN.txt")))
    check("BC26 the verifier refuses to run when kit/ or the script is a link",
          not verdict(own, lambda r: relink(r / "kit")) and not verdict(own, lambda r: relink(r / "kit/b.txt")))
    check("BC27 a checksum list that points outside its folder is refused", not verdict(cand, lambda r: (
        (r / "candidates/q/SHA256SUMS.txt").write_text(f"{S.sha256(r / 'kit/b.txt')}  ../../kit/b.txt\n"))))
    check("BC28 a missing checksum list is refused", not verdict(slim, lambda r: (r / "kit/SUMS.txt").unlink()))
    check("BC30 a checksum list outside the repository is refused",
          not verdict(lambda r: S.check_sums(Path(TMP) / "outside.txt", r, [r / "kit"]),
                      lambda r: (Path(TMP) / "outside.txt").write_text("")))
    empty = lambda r: S.check_sums(r / "kit/SUMS.txt", r, [r / "layer1", r / "kit", r / "none"])
    check("BC31 a linked scope folder is refused even when none of its files are listed",
          verdict(empty, lambda r: (r / "none").mkdir())
          and not verdict(empty, lambda r: ((r / "none").mkdir(), relink(r / "none"))))
    root = tree({"w/pkg/a.pyc": b"s"}) / "w"
    seen = S.bytecode(root)
    relink(root)
    check("BC29 the assembled folder replaced by a link during the run is caught",
          S.changes(seen, S.bytecode(root)) == ["changed: ."])

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
