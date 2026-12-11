"""CI gate for the PQC candidate. Reads QUALIFICATION_REPORT.json and fails the build on:
integrity not PASS, any failed unit/security test, or any requirement FAIL that is not a known, Human-Gate-tracked
open item. Known open items are listed explicitly so a NEW failure can never hide behind an old one."""
import json
import sys

KNOWN_OPEN_FAIL = {"R-13"}  # Z2/Z3 zeroization — awaiting Rust/C build or Human Gate residual-risk decision

r = json.load(open(sys.argv[1]))
bad = []
if r.get("integrity") != "PASS":
    bad.append("integrity")
if r["unit_and_security_tests"]["failed"]:
    bad.append("%d unit/security test(s) failed" % r["unit_and_security_tests"]["failed"])
for q in r["requirements"]:
    if q["result"] == "FAIL" and q["req"] not in KNOWN_OPEN_FAIL:
        bad.append("new FAIL: %s %s" % (q["req"], q["requirement"]))
print("Summary:", r["summary"], "| tests %d/%d" % (r["unit_and_security_tests"]["passed"], r["unit_and_security_tests"]["total"]))
if bad:
    print("CI GATE FAIL:", "; ".join(bad))
    sys.exit(1)
print("CI GATE PASS (known open FAIL items:", ", ".join(sorted(KNOWN_OPEN_FAIL)) + ")")
