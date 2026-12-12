"""W-02: mutation check of the Chronos inter-node sync. One defect at a time in a temporary copy of w1/; the
deterministic simulation suite tests/test_chronos.py must FAIL (non-zero exit) for every mutant and PASS unmodified.
Usage: mutation_check.py <out.json>"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MUTANTS = [
    ("C1 suspension threshold removed", "w1/chronos.py", "        elif abs(ef) + u >= R.SUSPEND_NS:",
     "        elif False:"),
    ("C2 warning/correction removed", "w1/chronos.py", "        elif abs(ef) >= R.WARN_NS:\n", "        elif False:\n"),
    ("C3 alignment allowed without a provable bound", "w1/chronos.py",
     "ALIGN_TOL_NS = 0.5 * R.MOVEMENT_NS", "ALIGN_TOL_NS = 1e12"),
    ("C4 ambiguous datagrams given an identity", "w1/chronos.py",
     "        if abs(x - r) * R.REVOLUTION_NS > IDENT_TOL_NS:\n", "        if False:\n"),
    ("C5 90-degree I/Q reference dropped", "w1/chronos.py",
     "        t_a = a0 + r * R.REVOLUTION_NS + R.QUARTER_NS  # A boundary + 90 degrees, A-local",
     "        t_a = a0 + r * R.REVOLUTION_NS  # A boundary + 90 degrees, A-local"),
    ("C6 data plane opened before the agreed revolution", "w1/chronos.py",
     "and self.act_rev is not None and rev >= self.act_rev", "and self.act_rev is not None"),
    ("C7 peer suspension ignored", "w1/chronos.py",
     "                self._suspend(\"peer_suspended\", notify=False)", "                pass"),
    ("C8 frequency (ppm) not estimated", "w1/chronos.py",
     "        f = sum((t - mt) * (y - mth) for t, y in zip(ts, th)) / sxx if sxx > 0 else 0.0\n        theta = mth",
     "        f = 0.0\n        theta = mth"),
    ("C9 correction steered without this node's own innovations", "w1/chronos.py",
     "            if len(self.innov) >= 3:  # correction from this node's own measured innovations only\n",
     "            if True:\n"),
    ("C14 identity window widened past one corner", "w1/chronos.py",
     "IDENT_TOL_NS = R.QUARTER_NS  #", "IDENT_TOL_NS = 0.45 * R.REVOLUTION_NS  #"),
    ("C15 innovations taken from visibly held-up samples", "w1/chronos.py",
     " and got[1] <= self.est.delta_cut():", ":"),
    ("C10 suspension ignores the uncertainty u", "w1/chronos.py",
     "        elif abs(ef) + u >= R.SUSPEND_NS:", "        elif abs(ef) >= R.SUSPEND_NS:"),
    ("C11 application delivered without a proven identity", "w1/chronos.py",
     "        if r is None:\n            return False, \"identity_none\"\n",
     "        if r is None:\n            return True, None\n"),
    ("C12 application delivered on a conflicting identity", "w1/chronos.py",
     "        if last_rev is not None and r <= last_rev:\n", "        if False:\n"),
    ("C13 application delivered while not established", "w1/chronos.py",
     "        if not self.aligned or self.suspended:\n            return False, \"not_established\"\n",
     "        if False:\n            return False, \"not_established\"\n"),
]


def run(root):
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(root, "tests", "test_chronos.py")],
                       capture_output=True, text=True, timeout=900)
    return r.returncode


def main(out):
    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "base")
        for sub in ("w1", "tests"):
            shutil.copytree(os.path.join(ROOT, sub), os.path.join(base, sub))
        rc = run(base)
        rows.append({"mutant": "none (baseline)", "exit_code": rc, "result": "PASS" if rc == 0 else "FAIL"})
        for name, rel, old, new in MUTANTS:
            d = os.path.join(tmp, "m%d" % len(rows))
            shutil.copytree(base, d)
            p = os.path.join(d, rel)
            src = open(p).read()
            if src.count(old) != 1:
                rows.append({"mutant": name, "result": "FAIL", "error": "mutation site not found exactly once"})
                continue
            open(p, "w").write(src.replace(old, new))
            rc = run(d)
            rows.append({"mutant": name, "exit_code": rc, "result": "PASS" if rc != 0 else "FAIL"})
    ok = all(r["result"] == "PASS" for r in rows)
    json.dump({"test": "W-02 Chronos sync mutation check", "result": "PASS" if ok else "FAIL", "rows": rows},
              open(out, "w"), indent=2)
    print("PASS" if ok else "FAIL", "%d/%d" % (sum(r["result"] == "PASS" for r in rows), len(rows)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
