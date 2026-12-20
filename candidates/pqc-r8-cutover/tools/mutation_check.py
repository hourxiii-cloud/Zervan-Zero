"""Mutation check for the three implementation policies (README (a)-(c)) and, from R7, the O-6 custody rules. In a
temporary copy of this package, each rule is removed or inverted in turn and its test file (tests/test_policy.py or
tests/test_custody.py) is run. PASS only if the unmodified copy passes every test of both files and each mutant fails
exactly its own test(s). The package itself is never modified.
B-R4-02: every run must also report the full number of policy tests (counted from test_policy.py by AST, so a run
that stops early or loads nothing cannot pass), and the exit code must agree: 0 for the baseline, non-zero for every
mutant.
Usage: mutation_check.py <out.json>"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P, O6 = "test_policy.py", "test_custody.py"
MUTANTS = [  # name, file, original text, replacement, test file, tests that must fail (and only these)
    ("a: dead_hs suppression removed", "zpqc/session.py",
     "        if hs_id in self.dead_hs:\n            self.reasm.discarded += 1\n            return\n", "",
     P, {"test_T_POL_01_dead_hs_suppressed_for_replay_window"}),
    ("b: rekey retry backoff set to 0", "zpqc/constants.py",
     "RK_RETRY_BACKOFF = T_RK", "RK_RETRY_BACKOFF = 0.0", P, {"test_T_POL_02_rekey_retry_backoff"}),
    ("c: partial-M1 cap disabled", "zpqc/session.py",
     "if self.max_partial is not None and len(self.parts) >= self.max_partial:", "if False:",
     P, {"test_T_POL_03_partial_m1_cap"}),
    ("c: eviction order reversed (newest dropped)", "zpqc/session.py",
     "self.parts.pop(next(iter(self.parts)))", "self.parts.pop(list(self.parts)[-1])",
     P, {"test_T_POL_03_partial_m1_cap"}),
    # R7 / O-6 custody rules
    ("O-6 H-4a: root-only record types accepted from K3-op", "zpqc/custody.py",
     "            if rec.type in ROOT_ONLY:\n                raise TrustError(\"%s must be signed by the gate root (K3)\" % TYPE_NAME[rec.type])\n",
     "", O6, "MUT_H4A"),
    ("O-6 H-4a: RENEW not bound to its K3 ISSUE", "zpqc/custody.py",
     'issue = next((i for i in self.links.values() if i.hash == f["issue"]), None)',
     "issue = next(iter(self.links.values()), None)", O6, "MUT_RENEW"),
    ("O-6 B-05.2: freshness not enforced", "zpqc/custody.py", "        if not self.fresh(now):\n",
     "        if False:\n", O6, "MUT_FRESH"),
    ("O-6 B-05.1: addition predecessor hash unchecked", "zpqc/custody.py",
     'if not ct_equal(f["prev"], self.add_hash):', "if False:", O6, "MUT_CHAIN"),
    ("O-6 equal-epoch rule: change without a higher epoch", "zpqc/custody.py",
     '                raise TrustError("a change to a link requires a strictly higher epoch")\n', "", O6,
     "MUT_EPOCH"),
    ("O-6 O6-B-06: production accepts test keys", "zpqc/custody.py",
     'return self.env == "prod" and fp in TR.TEST_DENY', "return False", O6, "MUT_DENY"),
    ("O-6 O6-R7-01: base list may drop a revoked key", "zpqc/custody.py",
     "            if not (self.revoked | self.add_revoked) <= f[\"revoked\"]:\n",
     "            if False:\n", O6, "MUT_MONO"),
    ("R8 H-5: lift precondition (link must be blocked) removed", "zpqc/custody.py",
     '                raise TrustError("lift names a link that is not blocked")\n', "                pass\n", O6,
     "MUT_LIFTPRE"),
    ("R8 H-5: lift set canonical/unique check removed", "zpqc/custody.py",
     "            if lifts != sorted(lifts) or len(set(ids)) != len(ids):\n", "            if False:\n", O6,
     "MUT_LIFTCANON"),
    ("R8: record format version 1 accepted", "zpqc/custody.py", "        if q.u8() != REC_VERSION:\n",
     "        if q.u8() not in (1, REC_VERSION):\n", O6, "MUT_V1"),
    ("R8: no re-admission when starting a rekey", "zpqc/session.py",
     "        try:\n            self._o6_readmit()\n        except ERRORS as e:\n",
     "        try:\n            pass\n        except ERRORS as e:\n", O6, "MUT_READMIT_A"),
    ("R8: no re-admission on rekey messages", "zpqc/session.py",
     "        self._o6_readmit()  # R8: a rekey message", "        pass  # R8: a rekey message", O6, "MUT_READMIT_B"),
    ("O-6 O6-B-04: responder skips the link binding", "zpqc/session.py",
     "link_id, _ = self._o6_admit(m1.kid_i, bind=m1.link_bind)", "link_id = self.link_id", O6, "MUT_BIND"),
]


EXPECT = {  # O-6 mutants: the custody tests that must fail
    "MUT_H4A": {"test_T_O6_04_operational_signer_cannot_create_or_change", "test_T_O6_19_no_in_band_root_change",
                "test_T_O6_24_operational_signer_cannot_lift"},
    "MUT_RENEW": {"test_T_O6_05_renewal_extends_only_the_k3_issued_link"},
    "MUT_FRESH": {"test_T_O6_09_freshness_blocks_new_links"},
    "MUT_CHAIN": {"test_T_O6_08_addition_chain"},
    "MUT_EPOCH": {"test_T_O6_11_epochs_and_reprovision_keep_link_id"},
    "MUT_DENY": {"test_T_O6_13_environment_isolation"},
    "MUT_MONO": {"test_T_O6_22_revocation_survives_base_list_rollover"},
    "MUT_LIFTPRE": {"test_T_O6_25_lift_preconditions_and_atomicity"},
    "MUT_LIFTCANON": {"test_T_O6_28_duplicate_lift_refused"},
    "MUT_V1": {"test_T_O6_27_record_version_1_refused"},
    "MUT_READMIT_A": {"test_T_O6_30_rekey_requires_readmission"},
    "MUT_READMIT_B": {"test_T_O6_30_rekey_requires_readmission"},
    "MUT_BIND": {"test_T_O6_01_link_admitted_and_bound_in_handshake",
                 "test_T_O6_11_epochs_and_reprovision_keep_link_id",
                 "test_T_O6_12_m1_binding_tamper_and_unknown_link_rejected"},
}


def expected_tests(pkg, tf):
    tree = ast.parse(open(os.path.join(pkg, "tests", tf), encoding="utf-8").read())
    return sum(1 for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_"))


def run_tests(pkg, tf):
    t = os.path.join(pkg, "tests")
    r = subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover", "-s", t, "-t", t,
                        "-p", tf], capture_output=True, text=True)
    failed = set(re.findall(r"^(?:FAIL|ERROR): (test_\w+)", r.stderr, re.M))
    ran = re.search(r"^Ran (\d+) test", r.stderr, re.M)
    return failed, int(ran.group(1)) if ran else 0, r.returncode


def main(out):
    rows, ok = [], True
    with tempfile.TemporaryDirectory() as tmp:
        base = os.path.join(tmp, "pkg")
        shutil.copytree(ROOT, base, ignore=shutil.ignore_patterns("evidence", "__pycache__", "target*"))
        totals = {}
        for tf in (P, O6):
            totals[tf] = total = expected_tests(base, tf)
            failed, ran, rc = run_tests(base, tf)
            rows.append({"mutant": "none (baseline) " + tf, "expected_fail": [], "failed": sorted(failed),
                         "tests_run": ran, "tests_expected": total, "exit_code": rc,
                         "result": "PASS" if not failed and total > 0 and ran == total and rc == 0 else "FAIL"})
        for name, rel, old, new, tf, expect in MUTANTS:
            expect = EXPECT[expect] if isinstance(expect, str) else expect
            total = totals[tf]
            pkg = os.path.join(tmp, "m%d" % len(rows))
            shutil.copytree(base, pkg)
            p = os.path.join(pkg, rel)
            src = open(p, encoding="utf-8").read()
            if src.count(old) != 1:
                rows.append({"mutant": name, "result": "FAIL", "error": "mutation site not found exactly once"})
                continue
            open(p, "w", encoding="utf-8").write(src.replace(old, new))
            failed, ran, rc = run_tests(pkg, tf)
            rows.append({"mutant": name, "test_file": tf, "expected_fail": sorted(expect), "failed": sorted(failed), "tests_run": ran,
                         "tests_expected": total, "exit_code": rc,
                         "result": "PASS" if failed == expect and ran == total and rc != 0 else "FAIL"})
    ok = all(r["result"] == "PASS" for r in rows)
    json.dump({"test": "mutation check of policies (a)-(c) and O-6 custody rules", "result": "PASS" if ok else "FAIL", "rows": rows},
              open(out, "w"), indent=2)
    print("PASS" if ok else "FAIL", "%d/%d" % (sum(r["result"] == "PASS" for r in rows), len(rows)))


if __name__ == "__main__":
    main(sys.argv[1])
