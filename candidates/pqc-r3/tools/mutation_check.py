"""Mutation check for the three implementation policies (README (a)-(c)). In a temporary copy of this package, each
policy is removed or inverted in turn and tests/test_policy.py is run. PASS only if the unmodified copy passes every
policy test and each mutant fails exactly its own test(s). The package itself is never modified.
Usage: mutation_check.py <out.json>"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MUTANTS = [  # name, file, original text, replacement, tests that must fail (and only these)
    ("a: dead_hs suppression removed", "zpqc/session.py",
     "        if hs_id in self.dead_hs:\n            self.reasm.discarded += 1\n            return\n", "",
     {"test_T_POL_01_dead_hs_suppressed_for_replay_window"}),
    ("b: rekey retry backoff set to 0", "zpqc/constants.py",
     "RK_RETRY_BACKOFF = T_RK", "RK_RETRY_BACKOFF = 0.0", {"test_T_POL_02_rekey_retry_backoff"}),
    ("c: partial-M1 cap disabled", "zpqc/session.py",
     "if self.max_partial is not None and len(self.parts) >= self.max_partial:", "if False:",
     {"test_T_POL_03_partial_m1_cap"}),
    ("c: eviction order reversed (newest dropped)", "zpqc/session.py",
     "self.parts.pop(next(iter(self.parts)))", "self.parts.pop(list(self.parts)[-1])",
     {"test_T_POL_03_partial_m1_cap"}),
]


def run_policy_tests(pkg):
    t = os.path.join(pkg, "tests")
    r = subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s", t, "-t", t,
                        "-p", "test_policy.py"], capture_output=True, text=True)
    failed = set(re.findall(r"^(?:FAIL|ERROR): (test_\w+)", r.stderr, re.M))
    ran = re.search(r"^Ran (\d+) test", r.stderr, re.M)
    return failed, int(ran.group(1)) if ran else 0


def main(out):
    rows, ok = [], True
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "pkg")
        shutil.copytree(ROOT, base, ignore=shutil.ignore_patterns("evidence", "__pycache__"))
        failed, ran = run_policy_tests(base)
        rows.append({"mutant": "none (baseline)", "expected_fail": [], "failed": sorted(failed), "tests_run": ran,
                     "result": "PASS" if not failed and ran > 0 else "FAIL"})
        for name, rel, old, new, expect in MUTANTS:
            pkg = os.path.join(tmp, "m%d" % len(rows))
            shutil.copytree(base, pkg)
            p = os.path.join(pkg, rel)
            src = open(p, encoding="utf-8").read()
            if src.count(old) != 1:
                rows.append({"mutant": name, "result": "FAIL", "error": "mutation site not found exactly once"})
                continue
            open(p, "w", encoding="utf-8").write(src.replace(old, new))
            failed, ran = run_policy_tests(pkg)
            rows.append({"mutant": name, "expected_fail": sorted(expect), "failed": sorted(failed), "tests_run": ran,
                         "result": "PASS" if failed == expect else "FAIL"})
    ok = all(r["result"] == "PASS" for r in rows)
    json.dump({"test": "mutation check of policies (a)-(c)", "result": "PASS" if ok else "FAIL", "rows": rows},
              open(out, "w"), indent=2)
    print("PASS" if ok else "FAIL", "%d/%d" % (sum(r["result"] == "PASS" for r in rows), len(rows)))


if __name__ == "__main__":
    main(sys.argv[1])
