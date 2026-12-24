#!/usr/bin/env python3
"""Self-test of kit/deploy/validate_deployment.py: one passing fixture per lifecycle state, and one break per check.

    python3 -I -B kit/deploy/test_deployment.py

Each case builds a small synthetic deployment tree in a temporary directory (never the repository), breaks exactly one
thing, runs the validator as a separate process and requires the stated outcome. A break that the validator lets pass
fails this test.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
VALIDATOR = os.path.join(HERE, "validate_deployment.py")
BASELINE = '{"active":"P-256","disabled":[],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n'
FP = "ab" * 48
CLASSES = {c: c for c in ("universal_product", "originating_provenance", "deployment_configuration",
                          "deployment_evidence")}
RULES = [
    ("deployment_evidence", "cutover/**"),
    ("deployment_configuration", "deploy/AUTHORITY.json"),
    ("deployment_configuration", "ENVELOPE_POLICY.json"),
    ("deployment_configuration", "kit/cutover/APPROVED_FINGERPRINT.txt"),
    ("originating_provenance", "core/**"),
    ("universal_product", "kit/**"),
    ("universal_product", "deploy/DEPLOYMENT_MANIFEST.json"),
]


def authority(**over):
    a = {"schema": "ZERVAN-DEPLOYMENT-AUTHORITY-v1", "deployment_id": "drill", "is_originating_deployment": False,
         "roles": {"human_gate": "sole authority", "seats": [{"id": "Seat B"}, {"id": "Seat C"}]},
         "human_gate": {"display_name": "Adopter", "label_only": True},
         "authority_basis": {"repository": "adopter/zervan", "protected_branch": "main",
                             "required_checks": ["trusted-gate", "verify"],
                             "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"}},
         "originating_provenance": {"core_register": "core/ZERO_REGISTER.json"}}
    for k, v in over.items():
        a[k] = v
    return a


def build(root, provisioned=True, auth=None, rules=None, extra=None, envelope=None, fp=None, evidence=None):
    def put(rel, text):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
    put("deploy/AUTHORITY.json", json.dumps(auth or authority()))
    put("deploy/DEPLOYMENT_MANIFEST.json", json.dumps({
        "schema": "ZERVAN-DEPLOYMENT-MANIFEST-v1", "classes": CLASSES,
        "rules": [{"class": c, "pattern": p} for c, p in (rules or RULES)]}))
    put("core/ZERO_REGISTER.json", json.dumps({"human_gate": "Originator"}))
    put("kit/tool.py", "print(1)\n")
    if envelope is not None:
        put("ENVELOPE_POLICY.json", envelope)
    elif provisioned:
        put("ENVELOPE_POLICY.json", json.dumps({"active": "PQC-R8"}))
    else:
        put("ENVELOPE_POLICY.json", BASELINE)
    put("kit/cutover/APPROVED_FINGERPRINT.txt", (FP if provisioned else "") if fp is None else fp)
    if (provisioned if evidence is None else evidence):
        put("cutover/AR.json", "{}")
    for rel in extra or ():
        put(rel, "x")


def run(root, env_repo=None):
    env = dict(os.environ)
    env.pop("GITHUB_REPOSITORY", None)
    if env_repo:
        env["GITHUB_REPOSITORY"] = env_repo
    cp = subprocess.run([sys.executable, "-I", "-B", VALIDATOR, root], capture_output=True, text=True, env=env)
    return cp.returncode, cp.stdout


CASES = [
    # name, build kwargs, env repo, expected exit, text that must appear
    ("provisioned deployment passes", {}, None, 0, "STATE       S  PROVISIONED"),
    ("unprovisioned deployment passes and says it authorizes nothing", {"provisioned": False}, None, 0,
     "authorizes nothing for production use"),
    ("repository binding in matching CI passes", {}, "adopter/zervan", 0, "PASS        B  repository binding"),
    ("repository binding in another repository fails", {}, "someone/else", 1, "FAIL        B"),
    ("a file matching no rule fails", {"extra": ["stray.txt"]}, None, 1, "match no rule"),
    ("a rule matching no file fails", {"rules": RULES + [("universal_product", "docs/**")]}, None, 1,
     "match no file"),
    ("a deployment file reclassified as product fails",
     {"rules": [RULES[0], ("universal_product", "kit/**")] + [r for r in RULES[1:] if r[1] != "kit/**"]},
     None, 1, "outside their deployment class"),
    ("a wildcard rule is refused", {"rules": RULES + [("universal_product", "kit/*.py")]}, None, 1,
     "manifest schema"),
    ("a name that claims authority (label_only false) fails",
     {"auth": authority(human_gate={"display_name": "Adopter", "label_only": False})}, None, 1, "FAIL        A"),
    ("a malformed repository fails",
     {"auth": authority(authority_basis={"repository": "no-slash", "protected_branch": "main",
                                         "required_checks": ["verify"],
                                         "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"}})},
     None, 1, "FAIL        A"),
    ("duplicate seats fail", {"auth": authority(roles={"seats": [{"id": "Seat B"}, {"id": "Seat B"}]})}, None, 1,
     "FAIL        A"),
    ("unprovisioned but carrying another deployment's fingerprint fails", {"provisioned": False, "fp": FP}, None, 1,
     "FAIL        S"),
    ("unprovisioned but carrying cutover evidence fails", {"provisioned": False, "evidence": True}, None, 1,
     "FAIL        S"),
    ("provisioned without a fingerprint fails", {"fp": ""}, None, 1, "FAIL        S"),
    ("provisioned without cutover evidence fails", {"evidence": False, "rules": [r for r in RULES if r[1] != "cutover/**"]},
     None, 1, "cutover/ evidence missing"),
    ("an unknown envelope state fails", {"envelope": '{"active":"P-384"}'}, None, 1, "neither the unprovisioned"),
    ("originating deployment whose label differs from the frozen register fails",
     {"auth": authority(is_originating_deployment=True)}, None, 1, "FAIL        P"),
    ("originating deployment whose label equals the frozen register passes",
     {"auth": authority(is_originating_deployment=True, human_gate={"display_name": "Originator", "label_only": True})},
     None, 0, "PASS        P  originating deployment"),
    ("independent deployment reports the frozen register as provenance only", {}, None, 0,
     "originating provenance only"),
]


def main():
    passed = 0
    for name, kw, env_repo, want_code, want_text in CASES:
        root = tempfile.mkdtemp(prefix="zdeploy.")
        try:
            build(root, **kw)
            code, out = run(root, env_repo)
        finally:
            shutil.rmtree(root, ignore_errors=True)
        if code == want_code and want_text in out:
            passed += 1
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}: exit {code} (want {want_code}); '{want_text}' {'found' if want_text in out else 'missing'}")
            print("      " + out.replace("\n", "\n      ")[:1200])
    print(f"{passed}/{len(CASES)} deployment self-tests passed")
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    raise SystemExit(main())
