#!/usr/bin/env python3
"""Check that candidates/pqc-r8-cutover is exactly frozen PQC R8 plus the approved cutover changes. Read only.

    python3 -I -B kit/cutover/check_cutover_build.py [<96-hex fingerprint>]

The pinned fingerprint must equal kit/cutover/APPROVED_FINGERPRINT.txt, the master gate key (K3) fingerprint the Human
Gate confirmed character for character on 2026-12-20 (Seat B F-04: CI enforces it, with or without an argument). An
argument, if given, must equal it too. Checks (all must PASS):
  1. Frozen R8's SHA256SUMS is the tag value and every R8 file matches it.
  2. Every cutover-build file matches the cutover SHA256SUMS; no unlisted files, no bytecode.
  3. File set = frozen R8's file set + CUTOVER_BUILD.md.
  4. Every file outside evidence/ is byte-identical to frozen R8, except zpqc/trust_root.py, tests/test_custody.py,
     CUTOVER_BUILD.md and SHA256SUMS.txt.
  5. zpqc/trust_root.py and tests/test_custody.py are frozen R8 with exactly the approved replacement and nothing else.
  6. The pinned fingerprint is 48 bytes, is neither the test root nor a test signing key, equals
     APPROVED_FINGERPRINT.txt (and the argument, if given).
  7. The build's own evidence: integrity PASS, package pqc-r8-cutover, and kit/tools/ci_gate.py passes on it.
"""
import hashlib
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import make_cutover_build as M  # noqa: E402  (shared constants)

SRC, DST, REPO = M.SRC, M.DST, M.REPO


def tree(root):
    out = {}
    for d, ds, fs in os.walk(root):
        for f in fs:
            rel = os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
            out[rel] = os.path.join(d, f)
    return out


def sums_ok(root):
    want = {}
    for line in open(os.path.join(root, "SHA256SUMS.txt"), encoding="utf-8").read().splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            want[rel] = h
    have = tree(root)
    have.pop("SHA256SUMS.txt", None)
    bad = [r for r in have if "__pycache__" in r or r.endswith((".pyc", ".pyo"))]
    if set(have) != set(want):
        return False, f"file set differs from SHA256SUMS (extra {sorted(set(have) - set(want))[:3]}, " \
                      f"missing {sorted(set(want) - set(have))[:3]})"
    bad += [r for r, h in want.items() if M.sha(have[r]) != h]
    return (not bad), (f"{len(bad)} problem(s), e.g. {bad[0]}" if bad else f"{len(want)} files verified")


def main():
    arg = sys.argv[1].strip().lower() if len(sys.argv) > 1 else None
    checks = []
    if not os.path.isdir(DST):
        print("FAIL  candidates/pqc-r8-cutover does not exist")
        return 1
    checks.append(("frozen R8 SHA256SUMS is the tag value", M.sha(os.path.join(SRC, "SHA256SUMS.txt")) == M.R8_SUMS))
    ok, d = sums_ok(SRC)
    checks.append((f"frozen R8 tree matches its SHA256SUMS ({d})", ok))
    ok, d = sums_ok(DST)
    checks.append((f"cutover build matches its own SHA256SUMS ({d})", ok))
    a, b = tree(SRC), tree(DST)
    checks.append(("file set = frozen R8 + CUTOVER_BUILD.md", set(b) == set(a) | {"CUTOVER_BUILD.md"}))
    changed = {"zpqc/trust_root.py", "tests/test_custody.py", "CUTOVER_BUILD.md", "SHA256SUMS.txt"}
    diff = sorted(r for r in set(a) & set(b) if not r.startswith("evidence/") and r not in changed
                  and M.sha(a[r]) != M.sha(b[r]))
    checks.append((f"every other file outside evidence/ is byte-identical to frozen R8 ({len(diff)} differ)", not diff))

    src_tr = open(os.path.join(SRC, "zpqc", "trust_root.py"), encoding="utf-8").read()
    dst_tr = open(os.path.join(DST, "zpqc", "trust_root.py"), encoding="utf-8").read()
    m = re.search(r'PROD_ROOT_FP = bytes\.fromhex\("([0-9a-f]{96})"\)', dst_tr)
    fp = m.group(1) if m else None
    checks.append(("zpqc/trust_root.py = frozen R8 with only the pin line replaced",
                   bool(fp) and src_tr.count(M.TRUST_OLD) == 1
                   and src_tr.replace(M.TRUST_OLD, M.TRUST_NEW.format(fp=fp)) == dst_tr))
    src_t = open(os.path.join(SRC, "tests", "test_custody.py"), encoding="utf-8").read()
    dst_t = open(os.path.join(DST, "tests", "test_custody.py"), encoding="utf-8").read()
    checks.append(("tests/test_custody.py = frozen R8 with only the T-O6-17 pin assertion replaced",
                   bool(fp) and src_t.count(M.TEST_OLD) == 1
                   and src_t.replace(M.TEST_OLD, M.TEST_NEW.format(fp=fp)) == dst_t))
    sys.path.insert(0, SRC)
    import zpqc.trust_root as TR  # noqa: E402  (frozen R8's test pins)
    sys.path.pop(0)
    not_test = bool(fp) and bytes.fromhex(fp) != TR.TEST_ROOT_FP and bytes.fromhex(fp) not in TR.TEST_DENY
    checks.append((f"pinned fingerprint is 48 bytes and not a test key ({fp})", not_test))
    try:
        approved = open(os.path.join(HERE, "APPROVED_FINGERPRINT.txt"), encoding="ascii").read()
    except OSError:
        approved = ""
    approved_ok = re.fullmatch(r"[0-9a-f]{96}\n", approved) is not None
    checks.append((f"pinned fingerprint equals kit/cutover/APPROVED_FINGERPRINT.txt ({approved.strip() or 'missing'})",
                   approved_ok and fp == approved.strip()))
    if arg is not None:
        checks.append(("pinned fingerprint equals the one given", fp == arg))

    rp = os.path.join(DST, "evidence", "QUALIFICATION_REPORT.json")
    rep = json.load(open(rp)) if os.path.isfile(rp) else {}
    checks.append((f"evidence: integrity {rep.get('integrity')}, package {rep.get('package')}, "
                   f"summary {rep.get('summary')}",
                   rep.get("integrity") == "PASS" and rep.get("package") == "pqc-r8-cutover"))
    g = subprocess.run([sys.executable, "-I", "-B", os.path.join(REPO, "kit", "tools", "ci_gate.py"), rp],
                       capture_output=True, text=True)
    checks.append((f"kit/tools/ci_gate.py on the build's evidence (exit {g.returncode})", g.returncode == 0))

    for c, ok in checks:
        print(f"{'PASS' if ok else 'FAIL'}  {c}")
    res = all(ok for _, ok in checks)
    print(f"CUTOVER BUILD CHECK: {'PASS' if res else 'FAIL'}")
    return 0 if res else 1


if __name__ == "__main__":
    raise SystemExit(main())
