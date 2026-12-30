#!/usr/bin/env python3
"""Self-test of kit/deploy/validate_deployment.py: synthetic unprovisioned deployments with one break each, the
lifecycle mapping tested directly, and end-to-end signed lifecycle states (activated, rolled back, aborted).

    python3 -I -B kit/deploy/test_deployment.py [--require-lifecycle]

The end-to-end lifecycle cases (Seat B B-PR08-R6-01, R6-02) build complete deployments around the real cutover build
and the real envelope policy, with records signed by a fresh TEST ML-DSA-65 key (never the Human Gate's), and run the
validator on them. They need the cryptography package with ML-DSA-65: without it they are reported NOT RUN, and with
--require-lifecycle (the envelope-state CI job) that is a failure.

The same holds for kit/cutover/test_classical_units.py, which this script runs: classical signing and verification must be refused
on the live envelope. Every test in CLASSICAL must report that it ran, passed and made at least that many assertions.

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
REGISTER = "core/ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01/ZERO_REGISTER.json"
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
SRC = os.path.dirname(os.path.dirname(HERE))
POLICY_SRC = os.path.join(SRC, "layer1", "envelope", "envelope_policy.py")


def authority(**over):
    a = {"schema": "ZERVAN-DEPLOYMENT-AUTHORITY-v1", "deployment_id": "drill", "is_originating_deployment": False,
         "roles": {"human_gate": "sole authority", "seats": [{"id": "Seat B"}, {"id": "Seat C"}]},
         "human_gate": {"display_name": "Adopter", "label_only": True},
         "authority_basis": {"repository": "adopter/zervan", "protected_branch": "main",
                             "required_checks": ["gate", "trusted-gate", "verify", "envelope-state", "deploy-inversions",
                                                 "package-fire"],
                             "cryptographic_root": {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt"},
                             "principal": {"platform": "github", "login": "adopter", "account_id": 42}},
         "originating_provenance": {"core_register": REGISTER}}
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
    put(REGISTER, json.dumps({"human_gate": "Originator"}))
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


def run(root, env_repo=None, args=()):
    env = dict(os.environ)
    env.pop("GITHUB_REPOSITORY", None)
    if env_repo:
        env["GITHUB_REPOSITORY"] = env_repo
    cp = subprocess.run([sys.executable, "-I", "-B", VALIDATOR, root, *args], capture_output=True, text=True, env=env)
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


def decoy(rel, text):
    """AFTER hook: a decoy file whose content the old checks would accept (Sourcery #1), committed."""
    def hook(root):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        subprocess.run(G(root) + ["add", "-A"], check=True)
        subprocess.run(G(root) + ["commit", "-q", "-m", "decoy"], check=True)
        return root
    return hook


def nested(root):
    """AFTER hook (build with git=False): the deployment becomes a subdirectory of an outer Git repository, with one
    untracked stray file. Not the top of a work tree, so the validator walks the folder and sees the stray."""
    outer = root + "-outer"
    os.makedirs(outer)
    sub = os.path.join(outer, "sub")
    shutil.move(root, sub)
    os.makedirs(root)                      # keep the caller's directory, so its cleanup still works
    subprocess.run(G(outer) + ["init", "-q"], check=True)
    subprocess.run(G(outer) + ["add", "-A"], check=True)
    subprocess.run(G(outer) + ["commit", "-q", "-m", "outer"], check=True)
    with open(os.path.join(sub, "stray.txt"), "w") as fh:
        fh.write("x")
    return sub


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
    ("with --require-lifecycle an unverified state fails (Seat B B-PR08-R6-01)", {"git": False}, None, 1, ("S", "FAIL"),
     "--require-lifecycle: the lifecycle state must be verified here", ("--require-lifecycle",)),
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
     {"auth": authority(authority_basis=basis(required_checks=["gate", "trusted-gate", "verify", "deploy-inversions",
                                                               "package-fire"]))}, None,
     1, ("A", "FAIL"), "missing ['envelope-state']"),
    ("required checks without deploy-inversions fail (Human Gate decision 2026-12-24, PR-09)",
     {"auth": authority(authority_basis=basis(required_checks=["gate", "trusted-gate", "verify", "envelope-state",
                                                               "package-fire"]))}, None,
     1, ("A", "FAIL"), "missing ['deploy-inversions']"),
    ("required checks without package-fire fail (Human Gate ruling HG-2026-12-25-F1)",
     {"auth": authority(authority_basis=basis(required_checks=["gate", "trusted-gate", "verify", "envelope-state",
                                                               "deploy-inversions"]))}, None,
     1, ("A", "FAIL"), "missing ['package-fire']"),
    ("required checks without gate fail (Human Gate decision 2026-12-30)",
     {"auth": authority(authority_basis=basis(required_checks=["trusted-gate", "verify", "envelope-state",
                                                               "deploy-inversions", "package-fire"]))}, None,
     1, ("A", "FAIL"), "missing ['gate']"),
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
    ("a fingerprint file of the right class but not the designated one fails (Sourcery #1)",
     {"auth": authority(authority_basis=basis(cryptographic_root={"fingerprint_file": "kit/cutover/OTHER_FP.txt"})),
      "rules": [("deployment_configuration", "kit/cutover/OTHER_FP.txt")] + RULES,
      "after": decoy("kit/cutover/OTHER_FP.txt", "")}, None, 1, ("S", "FAIL"), "not the designated file"),
    ("a decoy register under core/ is not the designated register (Sourcery #1)",
     {"auth": authority(is_originating_deployment=True, human_gate={"display_name": "x", "label_only": True},
                        originating_provenance={"core_register": "core/decoy_register.json"}),
      "after": decoy("core/decoy_register.json", '{"human_gate": "x"}')}, None, 1, ("P", "FAIL"),
     "not the designated file"),
    # Coverage added after the PR-09 independent review (each kills a break that survived before):
    ("a file in a sibling of a rule's folder (kitchen/ beside kit/**) matches no rule", {"extra": ["kitchen/x.txt"]},
     None, 1, ("M", "FAIL"), "kitchen/x.txt"),
    ("a deployment nested in another repository is listed from its own folder, untracked files included",
     {"git": False, "after": nested}, None, 1, ("M", "FAIL"), "stray.txt"),
    ("a rule pattern containing .. is refused", {"rules": RULES + [("universal_product", "kit/../core/**")]}, None, 1,
     ("M", "FAIL"), "manifest schema"),
    ("the cutover build reclassified as product fails",
     {"rules": [("universal_product", "candidates/pqc-r8-cutover/**")] + RULES,
      "extra": ["candidates/pqc-r8-cutover/zpqc/trust_root.py"]}, None, 1, ("M", "FAIL"),
     "outside their deployment class"),
    ("a required check that is not text fails",
     {"auth": authority(authority_basis=basis(required_checks=["gate", "trusted-gate", "verify", "envelope-state",
                                                               "deploy-inversions", "package-fire", 5]))}, None, 1, ("A", "FAIL"),
     "authority_basis needs"),
    ("a repository name with a space fails", {"auth": authority(authority_basis=basis(repository="adopter/zer van"))},
     None, 1, ("A", "FAIL"), "authority_basis needs"),
    ("a blank deployment_id fails", {"auth": authority(deployment_id="   ")}, None, 1, ("A", "FAIL"), "deployment_id"),
    ("is_originating_deployment that is not true or false fails", {"auth": authority(is_originating_deployment="yes")},
     None, 1, ("A", "FAIL"), "is_originating_deployment must be true or false"),
    ("repository binding in a repository whose name only contains the record's fails", {}, "adopter/zervan-fork", 1,
     ("B", "FAIL"), "adopter/zervan-fork"),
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
    # name, (policy verdict, refusal, fingerprint, cutover-build pin, carried evidence[, build authentication]),
    # outcome, text. Build authentication defaults to None (authenticated) here; the validator's own default fails.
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
    ("a verified abort whose cutover build is not authenticated fails (Seat B B-PR08-R6-02)",
     ({"state": "aborted", "anchor_release": "a-1"}, None, FP, FP, (), "V0: build differs"), "FAIL",
     "not authenticated by the signed Anchor Record"),
    ("a verified activation whose cutover build is not authenticated fails",
     ({"state": "activated", "anchor_release": "a-1"}, None, FP, FP, (), "V0: build differs"), "FAIL",
     "not authenticated by the signed Anchor Record"),
    ("a signed state whose build authentication was never run fails (fail closed)",
     ({"state": "rolled_back", "anchor_release": "a-1"}, None, FP, FP, (), "default"), "FAIL", "was not authenticated"),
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
    for name, args, want, text in STATE_CASES:
        pol, refusal, fp, bfp, carried = args[:5]
        if len(args) > 5 and args[5] == "default":
            got, msg = vd.classify_state(pol, refusal, fp, FPREL, bfp, carried)
        else:
            got, msg = vd.classify_state(pol, refusal, fp, FPREL, bfp, carried, args[5] if len(args) > 5 else None)
        if got == want and text in msg:
            passed += 1
            print(f"PASS  {name}")
        else:
            print(f"FAIL  {name}: got {got} '{msg}' (want {want} containing '{text}')")
    return passed


# ---- End-to-end signed lifecycle states (B-PR08-R6-01, R6-02) ----
PKG = "candidates/pqc-r8-cutover"
R_LIFE = RULES + [("deployment_evidence", PKG + "/**")]
PIN_RE = r'^PROD_ROOT_FP = bytes\.fromhex\("([0-9a-f]{96})"\)'
CTXS = {"activate": b"ZERVAN-PQC-R3 G5 cutover", "rollback": b"ZERVAN-PQC-R3 G5 rollback",
        "abort": b"ZERVAN-PQC-R3 G5 abort", "evidence": b"ZERVAN-PQC-R3 G5 evidence"}


def have_mldsa():
    try:
        from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey  # noqa: F401
        return True
    except ImportError:
        return False


def policy_module():
    spec = importlib.util.spec_from_file_location("zervan_policy_for_lifecycle_fixture", POLICY_SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def forge_pin(root, resum):
    """Replace the cutover build's K3 pin (and, if RESUM, regenerate its SHA256SUMS so the build is self-consistent);
    returns the forged pin. The Anchor Record still names the real build."""
    import hashlib
    import re
    tr = os.path.join(root, PKG, "zpqc", "trust_root.py")
    body = open(tr, encoding="utf-8").read()
    pin = re.search(PIN_RE, body, re.M).group(1)
    forged = OTHER if pin != OTHER else "ef" * 48
    open(tr, "w", encoding="utf-8").write(body.replace(pin, forged))
    if resum:
        sums = os.path.join(root, PKG, "SHA256SUMS.txt")
        lines = []
        for line in open(sums, encoding="utf-8").read().splitlines():
            h, rel = line.split(None, 1)
            rel = rel.lstrip("*")
            p = os.path.join(root, PKG, rel)
            lines.append(f"{hashlib.sha256(open(p, 'rb').read()).hexdigest()}  {rel}" if os.path.isfile(p) else line)
        open(sums, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    return forged


def lifecycle(root, state, tamper=None):
    """A complete deployment in a signed STATE (activated, rolled_back, aborted) around the real cutover build and the
    real envelope policy, signed with a fresh TEST ML-DSA-65 key. TAMPER: 'pin' (build pin and fingerprint file forged
    together), 'pin+sums' (the same, build SHA256SUMS regenerated), 'fp' (fingerprint file differs from the pin),
    'sig' (the state's own signature altered)."""
    import base64
    import hashlib
    import re
    from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PrivateKey
    E = policy_module()
    sha = lambda b: hashlib.sha256(b).hexdigest()  # noqa: E731
    shutil.copytree(os.path.join(SRC, PKG), os.path.join(root, PKG),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "target"))
    pin = re.search(PIN_RE, open(os.path.join(root, PKG, "zpqc", "trust_root.py"), encoding="utf-8").read(),
                    re.M).group(1)
    build(root, rules=R_LIFE, fp=pin, git=False)
    for rel in E.BOUND_FILES:
        os.makedirs(os.path.dirname(os.path.join(root, rel)), exist_ok=True)
        shutil.copy(os.path.join(SRC, rel), os.path.join(root, rel))
    subprocess.run(G(root) + ["init", "-q"], check=True)
    subprocess.run(G(root) + ["add", "-A"], check=True)
    subprocess.run(G(root) + ["commit", "-q", "-m", "baseline"], check=True)
    sk = MLDSA65PrivateKey.generate()
    pk = sk.public_key().public_bytes_raw()
    tbr = E.jcs({"purpose": "ZERVAN-PQC-R3 human-gate-key", "alg": "ML-DSA-65",
                 "pk": base64.b64encode(pk).decode(), "pk_sha384": E._sha384(pk).hex(), "kid": E.kid_of(pk).hex()})
    pkg_sha = sha(open(os.path.join(root, PKG, "SHA256SUMS.txt"), "rb").read())
    ar = E.jcs({"tbr_sha256": sha(tbr), "tbr_sha384": E._sha384(tbr).hex(), "human_gate_kid": E.kid_of(pk).hex(),
                "pqc_package_sha256": pkg_sha, "rollback_package_sha256": "ab" * 32,
                "verifier_sha256": sha(open(os.path.join(root, PKG, "zpqc", "g5.py"), "rb").read())})

    def record(action, lo, hi):
        rec = E.jcs({"action": action, "ar_sha256": sha(ar), "pqc_package_sha256": pkg_sha,
                     "rollback_package_sha256": "ab" * 32, "not_before": lo, "not_after": hi})
        return rec, sk.sign(rec, CTXS[action])
    out = {"AR.json": ar, "TBR.json": tbr}
    anchor = {"anchor_record": "cutover/AR.json", "trust_bootstrap_record": "cutover/TBR.json",
              "offline_ar_sha256": sha(ar), "anchor_release": "cutover-anchor-1"}
    if state in ("activated", "rolled_back"):
        out["CR.json"], out["CR.sig"] = record("activate", 1000, 2000)
        ev = E.jcs({"purpose": "ZERVAN-PQC cutover evidence", "freeze_tag": "test", "pqc_package_sha256": pkg_sha,
                    "files": {rel: sha(open(os.path.join(root, rel), "rb").read()) for rel in E.BOUND_FILES}})
        out["EVIDENCE.json"], out["EVIDENCE.sig"] = ev, sk.sign(ev, CTXS["evidence"])
        c = dict(anchor, cutover_record="cutover/CR.json", cutover_signature="cutover/CR.sig",
                 evidence="cutover/EVIDENCE.json", evidence_signature="cutover/EVIDENCE.sig", activated_utc=1500)
        pol = {"active": "PQC-R8", "disabled": E.DISABLED, "policy": "ZERVAN-ENVELOPE-POLICY-v1", "package": PKG,
               "cutover": c}
        sig_name = "CR.sig"
        if state == "rolled_back":
            out["ROLLBACK.json"], out["ROLLBACK.sig"] = record("rollback", 3000, 4000)
            pol = dict(pol, active="P-256", disabled=[], rollback={
                "rollback_record": "cutover/ROLLBACK.json", "rollback_signature": "cutover/ROLLBACK.sig",
                "rollback_release": "rollback-1", "rolled_back_utc": 3500})
            sig_name = "ROLLBACK.sig"
    else:
        out["ABORT.json"], out["ABORT.sig"] = record("abort", 3000, 4000)
        pol = {"active": "P-256", "disabled": [], "policy": "ZERVAN-ENVELOPE-POLICY-v1", "package": PKG,
               "abort": dict(anchor, abort_record="cutover/ABORT.json", abort_signature="cutover/ABORT.sig",
                             anchor_published_utc=2500, abort_release="abort-1", aborted_utc=3500)}
        sig_name = "ABORT.sig"
    os.makedirs(os.path.join(root, "cutover"))
    for n, b in out.items():
        open(os.path.join(root, "cutover", n), "wb").write(b)
    open(os.path.join(root, "ENVELOPE_POLICY.json"), "wb").write(E.canonical(pol))
    fpf = os.path.join(root, "kit", "cutover", "APPROVED_FINGERPRINT.txt")
    if tamper in ("pin", "pin+sums"):
        open(fpf, "w").write(forge_pin(root, tamper == "pin+sums"))
    elif tamper == "upper":
        open(fpf, "w").write(pin.upper())
    elif tamper == "fp":
        open(fpf, "w").write(OTHER if pin != OTHER else "ef" * 48)
    elif tamper == "sig":
        p = os.path.join(root, "cutover", sig_name)
        b = bytearray(open(p, "rb").read())
        b[100] ^= 1
        open(p, "wb").write(bytes(b))
    subprocess.run(G(root) + ["add", "-A"], check=True)
    subprocess.run(G(root) + ["commit", "-q", "-m", state], check=True)
    return root


LIFE_CASES = [
    # name, state, tamper, expected exit, (check key, exact marker), text
    ("signed abort, intact build: ABORTED, build authenticated", "aborted", None, 0, ("S", "STATE"),
     "ABORTED: verified G5 abort"),
    ("signed abort, build pin and fingerprint forged together fails (B-PR08-R6-02)", "aborted", "pin", 1,
     ("S", "FAIL"), "not authenticated by the signed Anchor Record"),
    ("signed abort, forged pin with a regenerated SHA256SUMS fails (B-PR08-R6-02)", "aborted", "pin+sums", 1,
     ("S", "FAIL"), "not authenticated by the signed Anchor Record"),
    ("signed abort, fingerprint differs from the build pin fails", "aborted", "fp", 1, ("S", "FAIL"),
     "differs from the K3 fingerprint"),
    ("signed abort, altered abort signature is refused", "aborted", "sig", 1, ("S", "FAIL"), "refuses this tree"),
    ("signed activation, intact build: PROVISIONED", "activated", None, 0, ("S", "STATE"), "PROVISIONED"),
    ("signed activation, fingerprint file in upper case: PROVISIONED (hex compared case-insensitively)", "activated",
     "upper", 0, ("S", "STATE"), "PROVISIONED"),
    ("signed activation, forged pin with a regenerated SHA256SUMS is refused (V0)", "activated", "pin+sums", 1,
     ("S", "FAIL"), "refuses this tree"),
    ("signed rollback, intact build: ROLLED BACK", "rolled_back", None, 0, ("S", "STATE"), "ROLLED BACK"),
    ("signed rollback, altered rollback signature is refused", "rolled_back", "sig", 1, ("S", "FAIL"),
     "refuses this tree"),
]


def check_case(name, code, out, want_code, key, marker, want_text):
    got = markers(out)
    dup = {k: v for k, v in got.items() if len(set(v)) != 1}
    # Exact result (Sourcery): the targeted check reports only MARKER, and no check gives contradictory markers.
    if code == want_code and set(got.get(key, [])) == {marker} and not dup and want_text in out:
        print(f"PASS  {name}")
        return 1
    print(f"FAIL  {name}: exit {code} (want {want_code}); {key} = {got.get(key)} (want only {marker}); "
          f"contradictory {dup}; '{want_text}' {'found' if want_text in out else 'missing'}")
    print("      " + out.replace("\n", "\n      ")[:1500])
    return 0


def lifecycle_cases():
    if not have_mldsa():
        return 0, len(LIFE_CASES)
    passed = 0
    for name, state, tamper, want_code, (key, marker), want_text in LIFE_CASES:
        base = tempfile.mkdtemp(prefix="zlife.")
        root = os.path.join(base, "repo")
        os.makedirs(root)
        try:
            lifecycle(root, state, tamper)
            code, out = run(root, None, ("--require-lifecycle",))
        except Exception as e:
            code, out = -1, f"fixture error: {type(e).__name__}: {e}"
        finally:
            shutil.rmtree(base, ignore_errors=True)
        passed += check_case(name, code, out, want_code, key, marker, want_text)
    return passed, 0


CLASSICAL = {"test_generated_keys": 8, "test_live_signing_is_refused": 6, "test_live_verification_is_refused": 2,
             "test_historical_signing_is_correct": 8, "test_historical_verification_is_correct": 4}


def classical_units():
    """(all passed, not run): runs the classical signing tests in a process of their own and reads what each one reports."""
    if not have_mldsa():
        return False, True
    cp = subprocess.run([sys.executable, "-I", "-B", os.path.join(os.path.dirname(os.path.dirname(HERE)), "kit", "cutover",
                                                                  "test_classical_units.py")], capture_output=True, text=True, timeout=300)
    lines = cp.stdout.splitlines()
    made = {}
    for line in lines[:-1]:
        name, _, rest = line.partition(": ")
        made[name] = int(rest.split()[0]) if rest.endswith(" assertions made") else 0
    good = (cp.returncode == 0 and lines and lines[-1] == f"{len(CLASSICAL)}/{len(CLASSICAL)} classical tests passed"
            and set(made) == {"PASS  " + n for n in CLASSICAL} and all(made["PASS  " + n] >= k for n, k in CLASSICAL.items()))
    print("\n".join(lines) if good else f"FAIL  classical signing tests: exit {cp.returncode}\n{cp.stdout[-1500:]}{cp.stderr[-1500:]}")
    return bool(good), False


def main():
    require = "--require-lifecycle" in sys.argv
    passed = 0
    for case in CASES:
        name, kw, env_repo, want_code, (key, marker), want_text = case[:6]
        args = case[6] if len(case) > 6 else ()
        base = tempfile.mkdtemp(prefix="zdeploy.")
        root = os.path.join(base, "repo")
        os.makedirs(root)
        try:
            target = build(root, **kw)
            code, out = run(target, env_repo, args)
        finally:
            shutil.rmtree(base, ignore_errors=True)
        passed += check_case(name, code, out, want_code, key, marker, want_text)
    passed += state_cases()
    lp, not_run = lifecycle_cases()
    passed += lp
    total = len(CASES) + len(STATE_CASES) + len(LIFE_CASES) - not_run
    if passed != total:                                     # this run has failed already; nothing below could change that
        classical, classical_not_run = False, False
        print("NOT RUN  classical signing tests: a deployment self-test failed first")
    else:
        classical, classical_not_run = classical_units()
        if classical_not_run:
            print("NOT RUN  classical signing tests: no cryptography package with ML-DSA-65 in this environment")
    if not_run:
        print(f"NOT RUN  {not_run} end-to-end signed lifecycle cases: no ML-DSA-65 library in this environment "
              f"({sys.version.split()[0]})" + ("; --require-lifecycle makes this a failure" if require else ""))
        print(f"{passed}/{total} deployment self-tests passed; {not_run} lifecycle cases NOT RUN")
    else:
        print(f"{passed}/{total} deployment self-tests passed (including {len(LIFE_CASES)} end-to-end signed lifecycle "
              f"cases)")
    classical_ok = classical or (classical_not_run and not require)
    return 0 if passed == total and classical_ok and not (require and not_run) else 1


if __name__ == "__main__":
    raise SystemExit(main())
