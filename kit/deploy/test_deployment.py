#!/usr/bin/env python3
"""Self-test of kit/deploy/validate_deployment.py: synthetic unprovisioned deployments with one break each, and the
lifecycle mapping for the states that need a signing ceremony (activated, rolled back, aborted), tested directly.

    python3 -I -B kit/deploy/test_deployment.py

Each case builds a small synthetic deployment tree in a temporary directory (never the repository), breaks exactly one
thing, runs the validator as a separate process and requires the stated outcome. A break that the validator lets pass
fails this test.
"""
import importlib.util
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
    ("universal_product", "layer1/**"),
    ("universal_product", "deploy/DEPLOYMENT_MANIFEST.json"),
]
POLICY_SRC = os.path.join(os.path.dirname(os.path.dirname(HERE)), "layer1", "envelope", "envelope_policy.py")


def authority(**over):
    a = {"schema": "ZERVAN-DEPLOYMENT-AUTHORITY-v1", "deployment_id": "drill", "is_originating_deployment": False,
         "roles": {"human_gate": "sole authority", "seats": [{"id": "Seat B"}, {"id": "Seat C"}]},
         "human_gate": {"display_name": "Adopter", "label_only": True},
         "authority_basis": {"repository": "adopter/zervan", "protected_branch": "main",
                             "required_checks": ["trusted-gate", "verify"],
                             "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"},
                             "principal": {"platform": "github", "login": "adopter", "account_id": 42}},
         "originating_provenance": {"core_register": "core/ZERO_REGISTER.json"}}
    for k, v in over.items():
        a[k] = v
    return a


def build(root, auth=None, rules=None, extra=None, envelope=None, fp="", evidence=False, git=True):
    """A synthetic unprovisioned deployment (the only state that can be built without a signing ceremony)."""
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
    os.makedirs(os.path.join(root, "layer1", "envelope"))
    shutil.copy(POLICY_SRC, os.path.join(root, "layer1", "envelope", "envelope_policy.py"))
    put("ENVELOPE_POLICY.json", BASELINE if envelope is None else envelope)
    put("kit/cutover/APPROVED_FINGERPRINT.txt", fp)
    if evidence:
        put("cutover/AR.json", "{}")
    for rel in extra or ():
        put(rel, "x")
    if git:
        g = ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main"]
        subprocess.run(g + ["init", "-q"], check=True)
        subprocess.run(g + ["add", "-A"], check=True)
        subprocess.run(g + ["commit", "-q", "-m", "fixture"], check=True)


def run(root, env_repo=None):
    env = dict(os.environ)
    env.pop("GITHUB_REPOSITORY", None)
    if env_repo:
        env["GITHUB_REPOSITORY"] = env_repo
    cp = subprocess.run([sys.executable, "-I", "-B", VALIDATOR, root], capture_output=True, text=True, env=env)
    return cp.returncode, cp.stdout


CASES = [
    # name, build kwargs, env repo, expected exit, text that must appear
    ("unprovisioned deployment passes and says it authorizes nothing", {}, None, 0,
     "authorizes nothing for production use"),
    ("without Git history the state is UNVERIFIED, not PASS", {"git": False}, None, 0, "UNVERIFIED  S"),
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
     {"auth": authority(authority_basis={**authority()["authority_basis"], "repository": "no-slash"})}, None, 1,
     "FAIL        A"),
    ("a missing principal fails",
     {"auth": authority(authority_basis={k: v for k, v in authority()["authority_basis"].items() if k != "principal"})},
     None, 1, "FAIL        A"),
    ("a principal without a numeric account id fails",
     {"auth": authority(authority_basis={**authority()["authority_basis"],
                                         "principal": {"platform": "github", "login": "adopter", "account_id": "42"}})},
     None, 1, "FAIL        A"),
    ("duplicate seats fail", {"auth": authority(roles={"seats": [{"id": "Seat B"}, {"id": "Seat B"}]})}, None, 1,
     "FAIL        A"),
    ("unprovisioned but carrying another deployment's fingerprint fails", {"fp": FP}, None, 1, "FAIL        S"),
    ("unprovisioned but carrying cutover evidence is refused by the envelope policy", {"evidence": True}, None, 1,
     "FAIL        S"),
    ("an unknown envelope state fails", {"envelope": '{"active":"P-384"}'}, None, 1, "FAIL        S"),
    ("originating deployment whose label differs from the frozen register fails",
     {"auth": authority(is_originating_deployment=True)}, None, 1, "FAIL        P"),
    ("originating deployment whose label equals the frozen register passes",
     {"auth": authority(is_originating_deployment=True, human_gate={"display_name": "Originator", "label_only": True})},
     None, 0, "PASS        P  originating deployment"),
    ("independent deployment reports the frozen register as provenance only", {}, None, 0,
     "originating provenance only"),
]

# States that need a signing ceremony cannot be built synthetically: their mapping is tested directly.
FPREL = "kit/cutover/APPROVED_FINGERPRINT.txt"
STATE_CASES = [
    ("verified activation with its fingerprint is PROVISIONED", ({"state": "activated", "anchor_release": "a-1"}, None, FP),
     "STATE", "PROVISIONED"),
    ("verified activation without a fingerprint fails", ({"state": "activated"}, None, ""), "FAIL", "96-hex"),
    ("verified rollback keeps its own state", ({"state": "rolled_back", "anchor_release": "a-1"}, None, FP), "STATE",
     "ROLLED BACK"),
    ("verified abort keeps its own state", ({"state": "aborted", "anchor_release": "a-1"}, None, FP), "STATE", "ABORTED"),
    ("rollback without the provisioning record fails", ({"state": "rolled_back"}, None, ""), "FAIL", "96-hex"),
    ("verified baseline carrying a fingerprint fails", ({"state": "baseline"}, None, FP), "FAIL", "must not be carried"),
    ("an unknown state from the policy fails", ({"state": "half-active"}, None, FP), "FAIL", "unknown state"),
    ("an indeterminate history is UNVERIFIED", (None, "PolicyError: indeterminate: shallow clone", ""), "UNVERIFIED",
     "cannot be established"),
    ("no ML-DSA-65 library is UNVERIFIED, not PASS or FAIL",
     (None, "PolicyError: the cryptography package with ML-DSA-65 is required to verify; refused", FP), "UNVERIFIED",
     "cannot be verified here"),
    ("any other refusal fails", (None, "PolicyError: V2: signature does not verify", FP), "FAIL", "refuses this tree"),
]


def state_cases():
    spec = importlib.util.spec_from_file_location("vd", VALIDATOR)
    vd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vd)
    passed = 0
    for name, (pol, refusal, fp), want, text in STATE_CASES:
        got, msg = vd.classify_state(pol, refusal, fp, FPREL)
        if got == want and text in msg:
            passed += 1
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}: got {got} '{msg}' (want {want} containing '{text}')")
    return passed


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
    passed += state_cases()
    total = len(CASES) + len(STATE_CASES)
    print(f"{passed}/{total} deployment self-tests passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
