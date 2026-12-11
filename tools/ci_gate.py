"""CI gate for the PQC candidate. Reads QUALIFICATION_REPORT.json and fails the build on:
integrity not PASS, any failed unit/security test, or any requirement result that is not PASS and is not a known,
Human-Gate-tracked open item. Every non-PASS item is listed explicitly by result, so a new FAIL, NOT RUN or
NOT IMPLEMENTED can never hide behind an old one."""
import json
import sys

KNOWN_OPEN = {
    "FAIL": {"R-13"},                            # Z2/Z3 zeroization: Rust/C build or Human Gate residual-risk decision
    "NOT RUN": {"R-02", "R-03", "R-16", "R-19"},  # ACVP KATs (x2), frozen verifier re-run, O-1 Genesis transport
    "NOT IMPLEMENTED": {"DEV-1"},                 # in-session scope narrowing (fail-safe deviation)
}

r = json.load(open(sys.argv[1]))
bad = []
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
print("CI GATE PASS (known open: " + "; ".join("%s %s" % (k, ", ".join(sorted(v))) for k, v in KNOWN_OPEN.items()) + ")")
