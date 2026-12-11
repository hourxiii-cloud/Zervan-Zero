#!/usr/bin/env python3
"""ZERVAN ZERO — Layer 1 verifier.

Order: package integrity -> pins -> register governance -> Zero base (exact hash,
Zero's own verifier) -> INK R2 component -> spine harnesses -> qualified regression.
Every step fails closed with exit 2. Nothing is written inside the package.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent
SUMS = ROOT / "SHA256SUMS.txt"

ZERO_SHA256 = "c2658a1fbea43caf8c9c585b46f61ea80e7dcca9cbbf3633844e4a15a30fdc48"
ZERO_BYTES = 53296550
FLOW_SOURCE_SHA256 = "b7f4fd9881e591e05ae1947ba7d84064e674c10a731ebedc1f166c3fc0de6b07"
FLOW_SOURCE_BYTES = 48946971

COMPONENT_PINS = {
    "components/01_Consolidated_Through_INK_R2.zip": "4c53799d6285d1246b5e3ff74cf3cf09101012b13cc7e5fd11f7a3a21e04095a",
}

DOC_PINS = {
    "START.md": "eb19dfe58f163c7200250a46db1ccde5fb66f249435969ed6205b05d3a77038d",
    "LAYER1_REGISTER.json": "ab92dc0016f4abe9591a11268e1507f17a14a5316328349d651e085c845aa557",
    "QUALIFIED_TESTS.json": "0edc82dbc0c1ec4d63eb5643b889beba48ce86b892ba555f6549997d5b2f0ea5",
    "EXCLUDED_TESTS.json": "a003809e6dee22b32e35b30f3573e901eb406a629aa9383d4facc1e238e6b0e0",
}

# Digest over every spine file (sorted "sha256  path" lines), pinned independently of SHA256SUMS.txt.
SPINE_DIGEST = "94f34813df38b46b8952946a3a542823aee922c82772118be14db3e65912e461"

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

REPORT: dict = {"steps": []}


def fail(msg: str) -> None:
    print(f"FAIL: {msg}")
    REPORT["result"] = "FAIL"
    REPORT["failure"] = msg
    _write_report()
    raise SystemExit(2)


def ok(step: str, detail: str = "") -> None:
    print(f"PASS {step}" + (f": {detail}" if detail else ""))
    REPORT["steps"].append({"step": step, "result": "PASS", "detail": detail})


def _write_report() -> None:
    path = REPORT.get("_path")
    if path:
        out = {k: v for k, v in REPORT.items() if not k.startswith("_")}
        Path(path).write_text(json.dumps(out, indent=2))


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def valid_rel(v: str) -> bool:
    p = PurePosixPath(v)
    return bool(v) and not p.is_absolute() and ".." not in p.parts and v == p.as_posix()


def parse_sums(p: Path) -> dict[str, str]:
    if not p.is_file():
        fail(f"missing {p.name}")
    out: dict[str, str] = {}
    for n, raw in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            h, rel = raw.split("  ", 1)
        except ValueError:
            fail(f"malformed line {p.name}:{n}")
        if len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
            fail(f"invalid sha256 {p.name}:{n}")
        if not valid_rel(rel):
            fail(f"unsafe path {p.name}:{n}: {rel!r}")
        if rel in out:
            fail(f"duplicate path {rel}")
        out[rel] = h
    return out


def package_integrity() -> dict[str, str]:
    for p in ROOT.rglob("*"):
        if p.is_symlink():
            fail(f"symlink present: {p.relative_to(ROOT)}")
        if "__pycache__" in p.parts or p.suffix == ".pyc":
            fail(f"compiled bytecode/cache present: {p.relative_to(ROOT)}")
    expected = parse_sums(SUMS)
    actual = {p.relative_to(ROOT).as_posix() for p in ROOT.rglob("*") if p.is_file() and p != SUMS}
    missing = sorted(set(expected) - actual)
    extra = sorted(actual - set(expected))
    if missing:
        fail("missing files: " + ", ".join(missing[:10]))
    if extra:
        fail("unmanifested files: " + ", ".join(extra[:10]))
    for rel, h in expected.items():
        if sha256_file(ROOT / rel) != h:
            fail(f"hash mismatch {rel}")
    for rel, pin in {**DOC_PINS, **COMPONENT_PINS}.items():
        if expected.get(rel) != pin or sha256_file(ROOT / rel) != pin:
            fail(f"pin mismatch {rel}")
    lines = sorted(f"{h}  {rel}" for rel, h in expected.items() if rel.startswith("spine/"))
    if hashlib.sha256("\n".join(lines).encode()).hexdigest() != SPINE_DIGEST:
        fail("spine digest mismatch")
    ok("package integrity", f"{len(expected)}/{len(expected)} files, pins and spine digest")
    return expected


def check_register() -> dict:
    try:
        reg = json.loads((ROOT / "LAYER1_REGISTER.json").read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        fail(f"register unreadable: {exc}")
    checks = {
        "human_gate": "AJ",
        "authority": "AJ sole Human Gate",
        "gemini": "No Seat",
        "candidate_status": "ASSEMBLED — pending Human Gate Layer 1 freeze",
    }
    for k, v in checks.items():
        if reg.get(k) != v:
            fail(f"register {k} mismatch")
    if reg.get("canon_promotion") is not False:
        fail("register canon_promotion must be false")
    if reg.get("table") != ["Seat B", "Seat C"]:
        fail("register table mismatch")
    if reg.get("base", {}).get("sha256") != ZERO_SHA256:
        fail("register base is not the frozen Zero")
    comps = {c.get("file"): c.get("sha256") for c in reg.get("components", [])}
    if comps != COMPONENT_PINS:
        fail("register component set mismatch")
    ok("register governance", "AJ sole Human Gate · canon_promotion=false · base Zero c2658a1f")
    return reg


def safe_extract(zp: Path, dest: Path) -> None:
    with zipfile.ZipFile(zp) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            fail(f"duplicate member in {zp.name}")
        for n in names:
            s = n.rstrip("/")
            if s and not valid_rel(s):
                fail(f"unsafe member {zp.name}::{n}")
        bad = z.testzip()
        if bad:
            fail(f"CRC failure {zp.name}::{bad}")
        z.extractall(dest)


def child_env() -> dict:
    env = os.environ.copy()
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    return env


def verify_zero(zero: Path | None) -> None:
    if zero is None:
        fail("Zero base required: pass --zero <frozen Zero zip>")
    if not zero.is_file():
        fail(f"Zero base not found: {zero}")
    if zero.stat().st_size != ZERO_BYTES or sha256_file(zero) != ZERO_SHA256:
        fail("Zero base is not the frozen Zero c2658a1f")
    with tempfile.TemporaryDirectory() as td:
        safe_extract(zero, Path(td))
        vs = sorted(Path(td).rglob("verify_zero.py"))
        if len(vs) != 1:
            fail("Zero verify_zero.py not found exactly once")
        cp = subprocess.run([sys.executable, "-I", "-B", str(vs[0])], cwd=vs[0].parent,
                            env=child_env(), text=True, capture_output=True)
        if cp.returncode != 0 or "ZERO CORE: PASS" not in cp.stdout:
            print(cp.stdout[-2000:])
            fail(f"Zero verifier exit {cp.returncode}")
    ok("Zero base", "exact hash c2658a1f, ZERO CORE: PASS")


def verify_ink() -> None:
    zp = ROOT / "components/01_Consolidated_Through_INK_R2.zip"
    with tempfile.TemporaryDirectory() as td:
        safe_extract(zp, Path(td))
        vs = sorted(Path(td).rglob("verify.py"))
        top = [v for v in vs if v.parent.parent == Path(td)]
        if len(top) != 1:
            fail("INK R2 top-level verify.py not found exactly once")
        cp = subprocess.run([sys.executable, "-I", "-B", str(top[0])], cwd=top[0].parent,
                            env=child_env(), text=True, capture_output=True)
        if cp.returncode != 0 or "OVERALL PASS" not in cp.stdout:
            print(cp.stdout[-2000:])
            fail(f"INK R2 verifier exit {cp.returncode}")
        last = [l for l in cp.stdout.splitlines() if "OVERALL PASS" in l][-1].strip()
    ok("INK R2 component", last)


def verify_flow_submask_source(source: Path | None) -> None:
    if source is None:
        fail("Flow/Submask provenance source required: pass --flow-source <frozen source zip>")
    if not source.is_file():
        fail(f"Flow/Submask source not found: {source}")
    if source.stat().st_size != FLOW_SOURCE_BYTES or sha256_file(source) != FLOW_SOURCE_SHA256:
        fail("Flow/Submask source is not frozen b7f4fd98")
    with tempfile.TemporaryDirectory() as td:
        safe_extract(source, Path(td))
        vs = sorted(Path(td).rglob("verify_freeze.py"))
        if len(vs) != 1:
            fail("Flow/Submask verify_freeze.py not found exactly once")
        cp = subprocess.run([sys.executable, "-I", "-B", str(vs[0])], cwd=vs[0].parent,
                            env=child_env(), text=True, capture_output=True, timeout=900)
        if cp.returncode != 0 or "PASS: 3947 payload files match SHA-256/SHA-512" not in cp.stdout:
            print(cp.stdout[-2000:])
            print(cp.stderr[-2000:], file=sys.stderr)
            fail(f"Flow/Submask source verifier exit {cp.returncode}")
    ok("Flow/Submask source freeze", "exact b7f4fd98; 3947 payload files match SHA-256/SHA-512")


RUNNER = r'''
import json, os, sys, unittest, io
spine, start, qfile, out = sys.argv[1:5]
os.chdir(spine); sys.path.insert(0, spine)
want = set(json.load(open(qfile))[start])
suite = unittest.TestLoader().discover(start_dir=start, pattern="test_*.py")
def flat(s):
    for t in s:
        if isinstance(t, unittest.TestSuite):
            yield from flat(t)
        else:
            yield t
picked = unittest.TestSuite([t for t in flat(suite) if t.id() in want])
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
json.dump(r.st, open(out, "w"))
'''


def verify_spine() -> None:
    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "spine"
        shutil.copytree(ROOT / "spine", work)
        for name, cmd in HARNESSES:
            cp = subprocess.run([sys.executable, "-I", "-B", *cmd], cwd=work,
                                env=child_env(), text=True, capture_output=True, timeout=900)
            if cp.returncode != 0:
                print(cp.stdout[-1500:])
                print(cp.stderr[-1500:], file=sys.stderr)
                fail(f"{name} exit {cp.returncode}")
            tail = [l.strip() for l in cp.stdout.splitlines() if l.strip()]
            ok(name, tail[-1][:120] if tail else "exit 0")
        qfile = ROOT / "QUALIFIED_TESTS.json"
        qualified = json.loads(qfile.read_text(encoding="utf-8"))
        runner = Path(td) / "runner.py"
        runner.write_text(RUNNER)
        for start, ids in qualified.items():
            out = Path(td) / "result.json"
            cp = subprocess.run([sys.executable, "-I", "-B", str(runner), str(work), start, str(qfile), str(out)],
                                cwd=work, env=child_env(), text=True, capture_output=True, timeout=1800)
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
            ok(f"regression {start}", f"{len(ids)}/{len(ids)} qualified tests")
        if any(p.name == "__pycache__" or p.suffix == ".pyc" for p in work.rglob("*")):
            fail("bytecode written during spine run")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zero", type=Path, help="path to the frozen Zero zip (required)")
    ap.add_argument("--flow-source", type=Path, help="path to the frozen Flow/Submask provenance zip (required)")
    ap.add_argument("--report", type=Path, help="JSON report path outside the package")
    a = ap.parse_args()
    if a.report:
        rp = a.report.resolve()
        if rp == ROOT or ROOT in rp.parents:
            print("FAIL: report must be written outside the package")
            return 2
        REPORT["_path"] = str(rp)
    print("ZERVAN ZERO — Layer 1 verifier")
    print("Baseline: Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline")
    package_integrity()
    check_register()
    verify_zero(a.zero)
    verify_ink()
    verify_flow_submask_source(a.flow_source)
    verify_spine()
    REPORT["result"] = "PASS"
    _write_report()
    print("LAYER 1: PASS")
    print("Canon promotion: False. Human Gate: AJ (sole authority).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
