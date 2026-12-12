"""Negative and positive tests for tools/ci_gate.py (DEV-1 category restricted by explicit candidate revision).
Builds small reports from the R9 evidence report and runs the gate on each. Exit 0 only if every case behaves.
Usage: test_ci_gate.py <R9 QUALIFICATION_REPORT.json>"""
import copy
import json
import os
import subprocess
import sys
import tempfile

GATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ci_gate.py")


def gate(rep):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(rep, f)
    try:
        return subprocess.run([sys.executable, "-I", "-B", GATE, f.name], capture_output=True, text=True).returncode
    finally:
        os.unlink(f.name)


def variant(base, package, sets):
    r = copy.deepcopy(base)
    r["package"] = package
    for q in r["requirements"]:
        if q["req"] in sets:
            q["result"] = sets[q["req"]]
    return r


base = json.load(open(sys.argv[1]))
if not any(q["req"] == "DEV-1" for q in base["requirements"]):
    sys.exit("DEV-1 not in base report")
other = next(q["req"] for q in base["requirements"] if q["result"] == "PASS")
cases = [  # (name, report, expected exit 0?)
    ("R9 DEV-1 ACCEPTED DEVIATION passes", variant(base, "pqc-r9", {"DEV-1": "ACCEPTED DEVIATION"}), True),
    ("R8 DEV-1 NOT IMPLEMENTED passes", variant(base, "pqc-r8", {"DEV-1": "NOT IMPLEMENTED"}), True),
    ("R4 DEV-1 NOT IMPLEMENTED passes", variant(base, "pqc-r4", {"DEV-1": "NOT IMPLEMENTED"}), True),
    ("R8 DEV-1 relabelled ACCEPTED DEVIATION fails", variant(base, "pqc-r8", {"DEV-1": "ACCEPTED DEVIATION"}), False),
    ("R4 DEV-1 relabelled ACCEPTED DEVIATION fails", variant(base, "pqc-r4", {"DEV-1": "ACCEPTED DEVIATION"}), False),
    ("R9 DEV-1 NOT IMPLEMENTED fails", variant(base, "pqc-r9", {"DEV-1": "NOT IMPLEMENTED"}), False),
    ("R9 other requirement ACCEPTED DEVIATION fails",
     variant(base, "pqc-r9", {"DEV-1": "ACCEPTED DEVIATION", other: "ACCEPTED DEVIATION"}), False),
    ("R8 other requirement NOT IMPLEMENTED fails",
     variant(base, "pqc-r8", {"DEV-1": "NOT IMPLEMENTED", other: "NOT IMPLEMENTED"}), False),
    ("missing revision fails", variant(base, "", {"DEV-1": "ACCEPTED DEVIATION"}), False),
    ("malformed revision fails", variant(base, "pqc-r9x", {"DEV-1": "ACCEPTED DEVIATION"}), False),
    ("R3 DEV-1 NOT IMPLEMENTED fails (before R4)", variant(base, "pqc-r3", {"DEV-1": "NOT IMPLEMENTED"}), False),
]
bad = [n for n, rep, ok in cases if (gate(rep) == 0) != ok]
print(json.dumps({"test": "ci_gate DEV-1 revision scope", "cases": len(cases), "failed": bad,
                  "result": "FAIL" if bad else "PASS"}))
sys.exit(1 if bad else 0)
