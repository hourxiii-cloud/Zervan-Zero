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
                             "required_checks": ["trusted-gate", "verify", "envelope-state"],
                             "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"},
                             "principal": {"platform": "github", "login": "adopter", "account_id": 42}},
         "originating_provenance": {"core_register": "core/ZERO_REGISTER.json"}}
    for k, v in over.items():
        a[k] = v
    return a


def build(root, auth=None, rules=None, extra=None, envelope=None, fp="", evidence=False, git=True, after=None):
    """A synthetic unprovisioned deployment (the only state that can be built without a signing ceremony).
    AFTER(root) runs once the fixture is committed (for deletions, links, worktrees)."""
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
        subprocess.run(G(root) + ["init", "-q"], check=True)
        subprocess.run(G(root) + ["add", "-A"], check=True)
        subprocess.run(G(root) + ["commit", "-q", "-m", "fixture"], check=True)
    return after(root) if after else root


def G(root):
    return ["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@t.invalid", "-c", "init.defaultBranch=main"]


def run(root, env_repo=None):
    env = dict(os.environ)
    env.pop("GITHUB_REPOSITORY", None)
    if env_repo:
        env["GITHUB_REPOSITORY"] = env_repo
    cp = subprocess.run([sys.executable, "-I", "-B", VALIDATOR, root], capture_output=True, text=True, env=env)
    return cp.returncode, cp.stdout


def markers(out):
    """{check key: [markers]} from the validator's result lines (MARKER KEY  message)."""
    got = {}
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) >= 2 and parts[0] in ("PASS", "FAIL", "UNVERIFIED", "STATE") and len(parts[1]) == 1:
            got.setdefault(parts[1], []).append(parts[0])
    return got


def basis(**over):
    b = authority()["authority_basis"]
    b.update(over)
    return b


def linked_worktree(root):
    wt = root + "-worktree"
    subprocess.run(G(root) + ["worktree", "add", "-q", wt], check=True)
    return wt


def delete_tracked(root):
    os.unlink(os.path.join(root, "kit", "gone.py"))     # tracked, deleted from the work tree, not staged
    return root


def outside_dir_link(root):
    out = root + "-outside"
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "fp.txt"), "w") as fh:
        fh.write("")
    os.symlink(out, os.path.join(root, "kit", "linkdir"))     # a directory link leading out of the repository
    return root


def fingerprint_symlink(root):
    p = os.path.join(root, "kit", "cutover", "APPROVED_FINGERPRINT.txt")
    os.unlink(p)
    os.symlink(os.path.join(root, "kit", "tool.py"), p)
    return root


R_EVID = RULES + [("deployment_evidence", "candidates/pqc-r8-cutover/**")]
CASES = [
    # name, build kwargs, env repo, expected exit, (check key, exact marker), text that must appear
    ("unprovisioned deployment passes and says it authorizes nothing", {}, None, 0, ("S", "STATE"),
     "authorizes nothing for production use"),
    ("without Git history the state is UNVERIFIED, not PASS", {"git": False}, None, 0, ("S", "UNVERIFIED"),
     "cannot be established"),
    ("repository binding in matching CI passes", {}, "adopter/zervan", 0, ("B", "PASS"), "repository binding"),
    ("repository binding in another repository fails", {}, "someone/else", 1, ("B", "FAIL"), "someone/else"),
    ("outside CI the binding is UNVERIFIED", {}, None, 0, ("B", "UNVERIFIED"), "not running in a repository's CI"),
    ("a file matching no rule fails", {"extra": ["stray.txt"]}, None, 1, ("M", "FAIL"), "match no rule"),
    ("a rule matching no file fails", {"rules": RULES + [("universal_product", "docs/**")]}, None, 1, ("M", "FAIL"),
     "match no file"),
    ("a deployment file reclassified as product fails",
     {"rules": [RULES[0], ("universal_product", "kit/**")] + [r for r in RULES[1:] if r[1] != "kit/**"]},
     None, 1, ("M", "FAIL"), "outside their deployment class"),
    ("the frozen core reclassified as product fails",
     {"rules": [("universal_product", "core/**")] + [r for r in RULES if r[1] != "core/**"]}, None, 1, ("M", "FAIL"),
     "outside their deployment class"),
    ("a wildcard rule is refused", {"rules": RULES + [("universal_product", "kit/*.py")]}, None, 1, ("M", "FAIL"),
     "manifest schema"),
    ("a linked Git worktree is listed by Git, not by walking the folder", {"after": linked_worktree}, None, 0,
     ("M", "PASS"), "7 files in 4 classes"),
    ("a tracked file deleted from the work tree is not counted",
     {"extra": ["kit/gone.py"], "after": delete_tracked}, None, 0, ("M", "PASS"), "7 files in 4 classes"),
    ("a name that claims authority (label_only false) fails",
     {"auth": authority(human_gate={"display_name": "Adopter", "label_only": False})}, None, 1, ("A", "FAIL"),
     "label_only"),
    ("a malformed repository fails", {"auth": authority(authority_basis=basis(repository="no-slash"))}, None, 1,
     ("A", "FAIL"), "authority_basis"),
    ("required checks without the mandatory gates fail",
     {"auth": authority(authority_basis=basis(required_checks=["lint"]))}, None, 1, ("A", "FAIL"), "mandatory gates"),
    ("required checks without envelope-state fail (Human Gate ruling 2026-12-24)",
     {"auth": authority(authority_basis=basis(required_checks=["trusted-gate", "verify"]))}, None, 1, ("A", "FAIL"),
     "'envelope-state'"),
    ("a missing principal fails",
     {"auth": authority(authority_basis={k: v for k, v in basis().items() if k != "principal"})}, None, 1,
     ("A", "FAIL"), "principal"),
    ("a principal without a numeric account id fails",
     {"auth": authority(authority_basis=basis(principal={"platform": "github", "login": "adopter", "account_id": "42"}))},
     None, 1, ("A", "FAIL"), "principal"),
    ("duplicate seats fail", {"auth": authority(roles={"seats": [{"id": "Seat B"}, {"id": "Seat B"}]})}, None, 1,
     ("A", "FAIL"), "distinct seat ids"),
    ("a fingerprint file outside the repository fails",
     {"auth": authority(authority_basis=basis(cryptographic_root={"fingerprint_file": "../outside.txt"}))}, None, 1,
     ("S", "FAIL"), "not a relative path inside the repository"),
    ("a fingerprint file reached through a directory link out of the repository fails",
     {"auth": authority(authority_basis=basis(cryptographic_root={"fingerprint_file": "kit/linkdir/fp.txt"})),
      "after": outside_dir_link}, None, 1, ("S", "FAIL"), "resolves outside the repository"),
    ("a fingerprint file the manifest classes as product fails",
     {"auth": authority(authority_basis=basis(cryptographic_root={"fingerprint_file": "kit/tool.py"}))}, None, 1,
     ("S", "FAIL"), "not 'deployment_configuration'"),
    ("a fingerprint file that is a link fails", {"after": fingerprint_symlink}, None, 1, ("S", "FAIL"),
     "not a regular file"),
    ("unprovisioned but carrying another deployment's fingerprint fails", {"fp": FP}, None, 1, ("S", "FAIL"),
     "must not be carried"),
    ("unprovisioned but carrying cutover evidence is refused by the envelope policy", {"evidence": True}, None, 1,
     ("S", "FAIL"), "refuses this tree"),
    ("unprovisioned but carrying another deployment's cutover build fails",
     {"rules": R_EVID, "extra": ["candidates/pqc-r8-cutover/zpqc/trust_root.py"]}, None, 1, ("S", "FAIL"),
     "cutover evidence is present"),
    ("an unknown envelope state fails", {"envelope": '{"active":"P-384"}'}, None, 1, ("S", "FAIL"), "refuses this tree"),
    ("a core register the manifest does not class as provenance fails",
     {"auth": authority(originating_provenance={"core_register": "kit/tool.py"})}, None, 1, ("P", "FAIL"),
     "not 'originating_provenance'"),
    ("originating deployment whose label differs from the frozen register fails",
     {"auth": authority(is_originating_deployment=True)}, None, 1, ("P", "FAIL"), "differs from the frozen core"),
    ("originating deployment whose label equals the frozen register passes",
     {"auth": authority(is_originating_deployment=True, human_gate={"display_name": "Originator", "label_only": True})},
     None, 0, ("P", "PASS"), "originating deployment"),
    ("independent deployment reports the frozen register as provenance only", {}, None, 0, ("P", "PASS"),
     "originating provenance only"),
]

# States that need a signing ceremony cannot be built synthetically: their mapping is tested directly.
FPREL = "kit/cutover/APPROVED_FINGERPRINT.txt"
OTHER = "cd" * 48
STATE_CASES = [
    # name, (policy verdict, refusal, fingerprint, cutover-build pin, carried evidence), outcome, text
    ("verified activation whose fingerprint equals the build's pin is PROVISIONED",
     ({"state": "activated", "anchor_release": "a-1"}, None, FP, FP, ()), "STATE", "PROVISIONED"),
    ("verified activation whose fingerprint differs from the build's pin fails",
     ({"state": "activated", "anchor_release": "a-1"}, None, FP, OTHER, ()), "FAIL", "differs from the K3 fingerprint"),
    ("verified activation with no build pin fails", ({"state": "activated"}, None, FP, None, ()), "FAIL",
     "differs from the K3 fingerprint"),
    ("verified activation without a fingerprint fails", ({"state": "activated"}, None, "", FP, ()), "FAIL", "96-hex"),
    ("verified rollback keeps its own state", ({"state": "rolled_back", "anchor_release": "a-1"}, None, FP, FP, ()),
     "STATE", "ROLLED BACK"),
    ("verified abort keeps its own state", ({"state": "aborted", "anchor_release": "a-1"}, None, FP, FP, ()), "STATE",
     "ABORTED"),
    ("rollback without the provisioning record fails", ({"state": "rolled_back"}, None, "", FP, ()), "FAIL", "96-hex"),
    ("verified baseline carrying a fingerprint fails", ({"state": "baseline"}, None, FP, None, ()), "FAIL",
     "must not be carried"),
    ("verified baseline carrying a cutover build fails",
     ({"state": "baseline"}, None, "", None, ("candidates/pqc-r8-cutover/x",)), "FAIL", "cutover evidence is present"),
    ("an unknown state from the policy fails", ({"state": "half-active"}, None, FP, FP, ()), "FAIL", "unknown state"),
    ("an indeterminate history is UNVERIFIED", (None, "PolicyError: indeterminate: shallow clone", "", None, ()),
     "UNVERIFIED", "cannot be established"),
    ("no ML-DSA-65 library is UNVERIFIED, not PASS or FAIL",
     (None, "PolicyError: the cryptography package with ML-DSA-65 is required to verify; refused", FP, FP, ()),
     "UNVERIFIED", "cannot be verified here"),
    ("any other refusal fails", (None, "PolicyError: V2: signature does not verify", FP, FP, ()), "FAIL",
     "refuses this tree"),
]


def state_cases():
    spec = importlib.util.spec_from_file_location("vd", VALIDATOR)
    vd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(vd)
    passed = 0
    for name, (pol, refusal, fp, bfp, carried), want, text in STATE_CASES:
        got, msg = vd.classify_state(pol, refusal, fp, FPREL, bfp, carried)
        if got == want and text in msg:
            passed += 1
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}: got {got} '{msg}' (want {want} containing '{text}')")
    return passed


def main():
    passed = 0
    for name, kw, env_repo, want_code, (key, marker), want_text in CASES:
        base = tempfile.mkdtemp(prefix="zdeploy.")
        root = os.path.join(base, "repo")
        os.makedirs(root)
        try:
            target = build(root, **kw)
            code, out = run(target, env_repo)
        finally:
            shutil.rmtree(base, ignore_errors=True)
        got = markers(out)
        dup = {k: v for k, v in got.items() if len(set(v)) != 1}
        # Exact result (Sourcery): the targeted check reports only MARKER, and no check gives contradictory markers.
        ok = code == want_code and set(got.get(key, [])) == {marker} and not dup and want_text in out
        if ok:
            passed += 1
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}: exit {code} (want {want_code}); {key} = {got.get(key)} (want only {marker}); "
                  f"contradictory {dup}; '{want_text}' {'found' if want_text in out else 'missing'}")
            print("      " + out.replace("\n", "\n      ")[:1500])
    passed += state_cases()
    total = len(CASES) + len(STATE_CASES)
    print(f"{passed}/{total} deployment self-tests passed")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(main())
