#!/usr/bin/env python3
"""Self-test of verify_slim.py's compiled-file handling. Runs in temporary folders; the repository is not touched.

    python3 -I -B kit/tools/test_slim_bytecode.py

A package may ship compiled Python files (zervan-core-main_5_6_bridge_patched does). They must be accepted when they are
unchanged and listed, and every other compiled file must still fail."""
import contextlib
import importlib.util
import io
import sys
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location("slim_under_test", Path(__file__).resolve().parents[1] / "verify_slim.py")
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
results = []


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
    return S.bytecode_changes(before, S.bytecode(root))


def sums(files, listed):
    """check_sums over a small repository: True when it accepts the tree."""
    root = tree({f"kit/{k}": v for k, v in files.items()})
    lst = root / "SUMS.txt"
    lst.write_text("".join(f"{S.hashlib.sha256(v).hexdigest()}  kit/{k}\n" for k, v in listed.items()))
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

print(f"{sum(results)}/{len(results)} self-tests passed")
sys.exit(0 if all(results) else 1)
