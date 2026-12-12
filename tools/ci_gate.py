"""CI gate for the PQC candidate. Reads QUALIFICATION_REPORT.json and fails the build on:
integrity not PASS, any failed unit/security test, or any requirement result that is not PASS and is not a known,
Human-Gate-tracked open item. Every non-PASS item is listed explicitly by result, so a new FAIL, NOT RUN or
NOT IMPLEMENTED can never hide behind an old one."""
import json
import sys

import re

KNOWN_OPEN_BASE = {  # candidate R5: R-13 (Z2/Z3) and R-02/R-03 (full ACVP KATs) are expected to PASS, no longer listed
    "FAIL": set(),
    "NOT RUN": {"R-16", "R-19"},   # frozen verifier re-run (Human Gate disposition); O-1 transport, run in transport R1
}
DEV1_ACCEPTED_FROM = 9  # Human Gate ruling 2026-12-11: DEV-1 accepted deviation from candidate R9 on


def known_open(rev):
    """Open items allowed for an explicit candidate revision. DEV-1 is NOT IMPLEMENTED for R4..R8 only and ACCEPTED
    DEVIATION for R9 on only; no other requirement may use either category."""
    k = {c: set(v) for c, v in KNOWN_OPEN_BASE.items()}
    if rev >= DEV1_ACCEPTED_FROM:
        k["ACCEPTED DEVIATION"] = {"DEV-1"}
    elif rev >= 4:
        k["NOT IMPLEMENTED"] = {"DEV-1"}
    return k


def revision(r):
    m = re.fullmatch(r"pqc-r([1-9][0-9]?)", str(r.get("package", "")))
    return int(m.group(1)) if m else None


r = json.load(open(sys.argv[1]))
bad = []
rev = revision(r)
if rev is None:
    print("CI GATE FAIL: report has no valid candidate revision (package must be pqc-rN)")
    sys.exit(1)
KNOWN_OPEN = known_open(rev)
if r.get("integrity") != "PASS":
    bad.append("integrity")
if r["unit_and_security_tests"]["failed"]:
    bad.append("%d unit/security test(s) failed" % r["unit_and_security_tests"]["failed"])
for q in r["requirements"]:
    res = q["result"]
    if res != "PASS" and q["req"] not in KNOWN_OPEN.get(res, set()):
        bad.append("new %s: %s %s" % (res, q["req"], q["requirement"]))
print("Summary:", r["summary"], "| tests %d/%d" % (r["unit_and_security_tests"]["passed"], r["unit_and_security_tests"]["total"]))
if bad:
    print("CI GATE FAIL:", "; ".join(bad))
    sys.exit(1)
print("CI GATE PASS (pqc-r%d; known open: " % rev + "; ".join("%s %s" % (k, ", ".join(sorted(v))) for k, v in KNOWN_OPEN.items()) + ")")
