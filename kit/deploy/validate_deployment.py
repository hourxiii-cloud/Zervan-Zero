#!/usr/bin/env python3
"""Validate this deployment's boundary and authority record. Read only.

    python3 -I -B kit/deploy/validate_deployment.py [REPO_DIR] [--require-lifecycle]

--require-lifecycle (the envelope-state CI job, which installs requirements.txt): the lifecycle state S must be
verified; an UNVERIFIED state (no ML-DSA-65 library, history indeterminate) is then a FAIL (Seat B B-PR08-R6-01).

Human Gate rulings (2026-12-23, portability review): every file belongs to one of four classes (universal product,
originating provenance, deployment configuration, deployment evidence); the frozen core register is originating
provenance and is never edited; each deployment carries its own authority record, deploy/AUTHORITY.json.

A name confers no authority. The record binds the Human Gate role to mechanisms that can be checked: merges into a
protected branch of one repository with named required checks (verified live by check_repository_settings.py), and,
in a provisioned deployment, the master gate key (K3) fingerprint. This script checks what can be checked offline and
reports the rest as UNVERIFIED, never as PASS.

Checks:
  M  deploy/DEPLOYMENT_MANIFEST.json: every tracked file matches a rule, every rule matches a file (deployment_evidence
     rules excepted: an unprovisioned deployment has no evidence yet), and the files of one deployment (SENTINELS) stay
     in a deployment class.
  A  deploy/AUTHORITY.json: schema; the display name is a label only; repository, branch and required checks well formed;
     the required checks include the mandatory gates (MANDATORY_CHECKS). Files it points at must be regular files inside
     the repository with the manifest class they need (fingerprint: deployment_configuration; core register:
     originating_provenance).
  B  repository binding: in CI ($GITHUB_REPOSITORY set) the record's repository must equal it; otherwise UNVERIFIED.
  S  lifecycle state, from the established envelope policy itself (layer1/envelope/envelope_policy.py load(), which
     verifies the signed records offline; structural presence of evidence is never taken as activation):
       baseline      -> UNPROVISIONED: no K3 fingerprint and no cutover evidence (cutover/ or the cutover build) may be
                        carried. Authorizes nothing for production use,
                        classical cryptography included;
       activated     -> PROVISIONED: the fingerprint file must hold 96 hex characters equal to the K3 fingerprint pinned in
                        the cutover build;
       rolled_back   -> ROLLED BACK (signed G5 rollback; P-256 active); the provisioning record must remain;
       aborted       -> ABORTED (signed G5 abort); the provisioning record must remain;
                        in all three, before the pin is trusted, this script authenticates the cutover build itself
                        against the signed Anchor Record (RT5 and V0, with the policy module's own functions). The
                        policy's load() does that for an activation and a rollback, but not for an abort: an abort runs
                        no cutover-build code, so it skips V0 (Seat B B-PR08-R6-02). The Anchor Record carries no K3
                        fingerprint; the signed path to the pin is record -> AR -> pqc_package_sha256 -> the build's
                        SHA256SUMS -> zpqc/trust_root.py;
       indeterminate -> UNVERIFIED (history cannot be established offline; every envelope operation is refused);
       no ML-DSA-65 library in the running environment (SLIM's CI job installs none) -> UNVERIFIED: an environment
                        limit, not a verdict on the tree;
       any other refusal -> FAIL.
     Live provenance of the anchor releases stays with the envelope-state check.
  P  originating provenance: the frozen core register is present; if this is the originating deployment, its Human
     Gate label equals the core register's; if not, the core register is reported as provenance only.
Exit 0 when no check FAILs (UNVERIFIED lines are not failures, and are listed), 1 on any FAIL, 2 if it could not run.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys

SENTINELS = {                        # files of one deployment: they may never be reclassified as product or provenance
    "deploy/AUTHORITY.json": "deployment_configuration",
    "ENVELOPE_POLICY.json": "deployment_configuration",
    "kit/cutover/APPROVED_FINGERPRINT.txt": "deployment_configuration",
}
SENTINEL_PREFIXES = {"cutover/": "deployment_evidence", "candidates/pqc-r8-cutover/": "deployment_evidence",
                     "core/": "originating_provenance"}             # the frozen core can never be reclassified (Sourcery)
# The one file each authority reference may name (Sourcery #1): the cutover tooling reads the fingerprint from this
# path (kit/cutover/check_cutover_build.py), and the frozen core register is pinned by kit/CORE_R8_PIN.txt.
DESIGNATED = {"fingerprint_file": "kit/cutover/APPROVED_FINGERPRINT.txt",
              "originating_provenance.core_register": "core/ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01/ZERO_REGISTER.json"}
CUTOVER_BUILD = "candidates/pqc-r8-cutover"                         # envelope_policy.PACKAGE
MANDATORY_CHECKS = ("gate", "trusted-gate", "verify", "envelope-state", "deploy-inversions", "package-fire")   # envelope-state: Human Gate ruling 2026-12-24 (option A); deploy-inversions: Human Gate decision 2026-12-24 (PR-09); package-fire: Human Gate ruling HG-2026-12-25-F1; gate: Human Gate decision 2026-12-30 (option C)                        # the gates every deployment must require
CLASSES = ("universal_product", "originating_provenance", "deployment_configuration", "deployment_evidence")
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class Report:
    def __init__(self):
        self.lines, self.failed, self.unverified = [], 0, 0

    def ok(self, k, msg):
        self.lines.append(f"PASS        {k}  {msg}")

    def fail(self, k, msg):
        self.failed += 1
        self.lines.append(f"FAIL        {k}  {msg}")

    def unv(self, k, msg):
        self.unverified += 1
        self.lines.append(f"UNVERIFIED  {k}  {msg}")

    def note(self, k, msg):
        self.lines.append(f"STATE       {k}  {msg}")


def tracked_files(repo):
    """Tracked files that exist. Git is asked whether REPO is the top of a work tree (clones and linked worktrees alike);
    a tracked file deleted from the work tree is not counted. Without Git, the files on disk."""
    top = subprocess.run(["git", "-C", repo, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if top.returncode == 0 and os.path.realpath(top.stdout.strip()) == os.path.realpath(repo):
        cp = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True)
        if cp.returncode == 0:
            return sorted(p for p in cp.stdout.decode().split("\0")
                          if p and os.path.lexists(os.path.join(repo, p)))
    out = []
    for root, dirs, files in os.walk(repo):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__")]
        for f in files:
            out.append(os.path.relpath(os.path.join(root, f), repo).replace(os.sep, "/"))
    return sorted(out)


def valid_pattern(p):
    """A rule is an exact path or DIR/** (everything under DIR). No other wildcards: rules stay reviewable."""
    body = p[:-3] if p.endswith("/**") else p
    return bool(body) and not any(c in body for c in "*?[]") and not body.startswith("/") and ".." not in body.split("/")


def match(pattern, path):
    if pattern.endswith("/**"):
        return path.startswith(pattern[:-2])
    return path == pattern


def load_json(repo, rel, r, key):
    try:
        with open(os.path.join(repo, rel), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as e:
        r.fail(key, f"{rel} unreadable: {type(e).__name__}: {e}")
        return None


def check_manifest(repo, files, r):
    m = load_json(repo, "deploy/DEPLOYMENT_MANIFEST.json", r, "M")
    if m is None:
        return None
    rules = m.get("rules")
    if m.get("schema") != "ZERVAN-DEPLOYMENT-MANIFEST-v1" or not isinstance(rules, list) or not rules or \
            set(m.get("classes", {})) != set(CLASSES) or \
            not all(isinstance(x, dict) and x.get("class") in CLASSES and isinstance(x.get("pattern"), str)
                    and valid_pattern(x["pattern"]) for x in rules):
        r.fail("M", "manifest schema: schema id, the four classes and well-formed rules are required")
        return None
    cls, used, unmatched = {}, [0] * len(rules), []
    for f in files:
        for i, rule in enumerate(rules):
            if match(rule["pattern"], f):
                cls[f] = rule["class"]
                used[i] += 1
                break
        else:
            unmatched.append(f)
    if unmatched:
        r.fail("M", f"{len(unmatched)} tracked file(s) match no rule, e.g. {unmatched[:3]}")
    dead = [rules[i]["pattern"] for i, n in enumerate(used) if n == 0      # evidence exists only once provisioned
            and rules[i]["class"] != "deployment_evidence"]
    if dead:
        r.fail("M", f"{len(dead)} rule(s) match no file: {dead[:3]}")
    wrong = [f"{p} -> {cls.get(p)}" for p, c in SENTINELS.items() if p in cls and cls[p] != c]
    wrong += [f"{p} -> {c2}" for p, c2 in cls.items() for pre, c in SENTINEL_PREFIXES.items()
              if p.startswith(pre) and c2 != c]
    if wrong:
        r.fail("M", f"deployment file(s) classified outside their deployment class: {wrong[:3]}")
    if not unmatched and not dead and not wrong:
        counts = {c: sum(1 for v in cls.values() if v == c) for c in CLASSES}
        r.ok("M", f"{len(files)} files in 4 classes: " + ", ".join(f"{c} {n}" for c, n in counts.items()))
    return cls


def check_authority(repo, r):
    a = load_json(repo, "deploy/AUTHORITY.json", r, "A")
    if a is None:
        return None
    hg, basis = a.get("human_gate"), a.get("authority_basis")
    seats = (a.get("roles") or {}).get("seats")
    problems = []
    if a.get("schema") != "ZERVAN-DEPLOYMENT-AUTHORITY-v1":
        problems.append("schema id")
    if not isinstance(a.get("deployment_id"), str) or not a["deployment_id"].strip():
        problems.append("deployment_id")
    if not isinstance(a.get("is_originating_deployment"), bool):
        problems.append("is_originating_deployment must be true or false")
    if not isinstance(hg, dict) or not isinstance(hg.get("display_name"), str) or not hg["display_name"].strip() \
            or hg.get("label_only") is not True:
        problems.append("human_gate needs a non-empty display_name with label_only true")
    if not isinstance(seats, list) or not all(isinstance(s, dict) and isinstance(s.get("id"), str) for s in seats) \
            or len({s.get("id") for s in seats}) != len(seats):
        problems.append("roles.seats must be a list of distinct seat ids")
    if not isinstance(basis, dict) or not REPO_RE.match(str(basis.get("repository", ""))) \
            or not isinstance(basis.get("protected_branch"), str) or not basis["protected_branch"] \
            or not isinstance(basis.get("required_checks"), list) or not basis["required_checks"] \
            or not all(isinstance(c, str) and c for c in basis["required_checks"]) \
            or not isinstance((basis.get("cryptographic_root") or {}).get("fingerprint_file"), str) \
            or not isinstance(basis.get("principal"), dict) or basis["principal"].get("platform") != "github" \
            or not isinstance(basis["principal"].get("login"), str) or not basis["principal"]["login"] \
            or type(basis["principal"].get("account_id")) is not int or basis["principal"]["account_id"] <= 0:
        problems.append("authority_basis needs repository owner/name, protected_branch, required_checks, "
                        "cryptographic_root.fingerprint_file and a github principal with login and numeric account_id")
    if not problems:
        missing = [c for c in MANDATORY_CHECKS if c not in basis["required_checks"]]
        if missing:
            problems.append(f"required_checks must include the mandatory gates {list(MANDATORY_CHECKS)}; missing {missing}")
    if problems:
        r.fail("A", "authority record: " + "; ".join(problems))
        return None
    r.ok("A", f"authority record: deployment {a['deployment_id']}, Human Gate label '{hg['display_name']}' (label only), "
              f"{len(seats)} seat(s), {basis['repository']}@{basis['protected_branch']}, principal "
              f"{basis['principal']['login']} (id {basis['principal']['account_id']}), "
              f"required checks {', '.join(basis['required_checks'])}")
    return a


def check_binding(a, r):
    want, here = a["authority_basis"]["repository"], os.environ.get("GITHUB_REPOSITORY")
    if not here:
        r.unv("B", f"repository binding: not running in a repository's CI ($GITHUB_REPOSITORY unset); record names {want}")
    elif here.lower() != want.lower():
        r.fail("B", f"repository binding: this run is in {here}, the authority record names {want}")
    else:
        r.ok("B", f"repository binding: running in {here}, as the authority record names")
    r.unv("L", "branch protection and merge rights are checked live by kit/deploy/check_repository_settings.py, "
               "not by this offline check")


def designated(repo, rel, cls, want, r, key, what):
    """A file the authority record points at must be a relative path inside the repository, a regular file (not a
    link), classified by the manifest as WANT, and the designated file itself (DESIGNATED). Returns its absolute path,
    or None after a FAIL (Sourcery #1)."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or ".." in rel.split("/") or "\\" in rel:
        r.fail(key, f"{what} {rel!r} is not a relative path inside the repository")
        return None
    path = os.path.join(repo, rel)
    if not os.path.realpath(path).startswith(os.path.realpath(repo) + os.sep):
        r.fail(key, f"{what} {rel!r} resolves outside the repository")
        return None
    if os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
        r.fail(key, f"{what} {rel!r} is not a regular file")
        return None
    if cls is not None and os.path.lexists(path) and cls.get(rel) != want:
        r.fail(key, f"{what} {rel!r} is classified {cls.get(rel)!r} by the manifest, not {want!r}")
        return None
    if what in DESIGNATED and rel != DESIGNATED[what]:
        r.fail(key, f"{what} {rel!r} is not the designated file {DESIGNATED[what]!r}; another file of the same class "
                    "does not stand in for it")
        return None
    return path


def build_fingerprint(repo):
    """The K3 fingerprint pinned in the cutover build (zpqc/trust_root.py), or None. Trusted only after
    authenticate_build() has passed for the same tree."""
    p = os.path.join(repo, CUTOVER_BUILD, "zpqc", "trust_root.py")
    try:
        m = re.search(r'^PROD_ROOT_FP = bytes\.fromhex\("([0-9a-f]{96})"\)', open(p, encoding="utf-8").read(), re.M)
    except OSError:
        return None
    return m.group(1) if m else None


def load_policy(repo):
    """The established envelope policy's own verdict for this tree: (state dict, None, module) or (None, refusal text,
    module or None)."""
    path = os.path.join(repo, "layer1", "envelope", "envelope_policy.py")
    if not os.path.isfile(path):
        return None, "layer1/envelope/envelope_policy.py missing", None
    spec = importlib.util.spec_from_file_location("zervan_envelope_policy_for_deploy_check", path)
    mod = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        return None, f"{type(e).__name__}: {e}", None
    try:
        return mod.load(repo), None, mod
    except Exception as e:  # PolicyError or anything else: a refusal, never a pass
        return None, f"{type(e).__name__}: {e}", mod


def authenticate_build(repo, mod, state):
    """None when the cutover build is the one the signed Anchor Record names, else the reason (B-PR08-R6-02).
    Uses the established policy's own RT5 and V0 (offline_ar_sha256, _record, _check_package); nothing in the cutover
    build is imported or run. The policy has already verified the signed record that commits to this Anchor Record
    (the Cutover Record, or for an abort the Abort Record)."""
    try:
        p = json.loads(mod._read(repo, mod.POLICY_NAME))
        sec = p["abort"] if state == "aborted" else p["cutover"]
        ar = mod._read(repo, sec["anchor_record"])
        if mod._sha256(ar) != sec["offline_ar_sha256"]:
            return "RT5: the Anchor Record does not match the recorded offline reference"
        a = mod._record(ar, "Anchor Record")
        mod._check_package(repo, os.path.join(repo, *mod.PACKAGE.split("/")), a)
        return None
    except Exception as e:  # PolicyError, missing key, unreadable file: not authenticated
        return f"{type(e).__name__}: {e}"


NOT_CHECKED = "the cutover build was not authenticated"


def classify_state(pol, refusal, fp, fp_rel, build_fp=None, carried=(), build_auth=NOT_CHECKED):
    """Pure mapping from the envelope policy's verdict to (outcome, message); outcome is STATE, UNVERIFIED or FAIL.
    BUILD_AUTH is authenticate_build()'s result: None when the cutover build is authenticated, else the reason; by
    default a signed state FAILs (fail closed)."""
    if pol is None:
        if refusal and "indeterminate" in refusal:
            return "UNVERIFIED", f"lifecycle state cannot be established offline ({refusal[:160]})"
        if refusal and "cryptography package with ML-DSA-65 is required" in refusal:
            return "UNVERIFIED", ("this environment has no ML-DSA-65 library, so the signed lifecycle records cannot be "
                                  "verified here; the envelope-state CI job runs this check with --require-lifecycle "
                                  "and requirements.txt installed")
        return "FAIL", f"the envelope policy refuses this tree: {(refusal or 'no verdict')[:200]}"
    st, has_fp = pol.get("state"), bool(re.fullmatch(r"[0-9a-f]{96}", fp))
    if st == "baseline":
        if carried:
            return "FAIL", (f"unprovisioned (verified baseline) but another deployment's cutover evidence is present: "
                            f"{list(carried)[:3]}")
        if fp:
            return "FAIL", (f"unprovisioned (verified baseline) but {fp_rel} carries a K3 fingerprint: another "
                            "deployment's provisioning must not be carried")
        return "STATE", ("UNPROVISIONED: verified P-256 baseline, no K3 fingerprint, no cutover evidence. This authorizes "
                         "nothing for production use, classical cryptography included.")
    if st in ("activated", "rolled_back", "aborted"):
        if not has_fp:
            return "FAIL", f"{st} (verified) but {fp_rel} does not hold the 96-hex K3 fingerprint"
        if build_auth is not None:
            return "FAIL", (f"{st} (verified) but the cutover build is not authenticated by the signed Anchor Record "
                            f"({str(build_auth)[:200]}), so its K3 pin cannot be trusted")
        if build_fp != fp:
            return "FAIL", (f"{st} (verified) but {fp_rel} ({fp[:16]}…) differs from the K3 fingerprint pinned in the "
                            f"authenticated cutover build ({(build_fp or 'none')[:16]}…)")
        label = {"activated": "PROVISIONED: verified PQC-R8 activation",
                 "rolled_back": "ROLLED BACK: verified G5 rollback, P-256 active; the provisioning record remains",
                 "aborted": "ABORTED: verified G5 abort, P-256 active; the provisioning record remains"}[st]
        return "STATE", (f"{label} (anchor release {pol.get('anchor_release')}); K3 fingerprint {fp[:16]}… ({fp_rel}), "
                         "equal to the pin in the cutover build, which is authenticated by the signed Anchor Record "
                         "(RT5, V0). Verified offline; live anchor provenance is the envelope-state check.")
    return "FAIL", f"the envelope policy returned an unknown state {st!r}"


def check_state(repo, a, r, cls, files, require=False):
    fp_rel = a["authority_basis"]["cryptographic_root"]["fingerprint_file"]
    fp_path = designated(repo, fp_rel, cls, "deployment_configuration", r, "S", "fingerprint_file")
    if fp_path is None:
        return
    fp = open(fp_path, encoding="utf-8").read().strip().lower() if os.path.isfile(fp_path) else ""
    carried = [f for f in files if f.startswith(CUTOVER_BUILD + "/") or f.startswith("cutover/")]
    pol, refusal, mod = load_policy(repo)
    st = (pol or {}).get("state")
    auth = authenticate_build(repo, mod, st) if st in ("activated", "rolled_back", "aborted") else NOT_CHECKED
    outcome, msg = classify_state(pol, refusal, fp, fp_rel, build_fingerprint(repo), carried, auth)
    if outcome == "UNVERIFIED" and require:
        outcome, msg = "FAIL", f"--require-lifecycle: the lifecycle state must be verified here, but {msg}"
    {"STATE": r.note, "UNVERIFIED": r.unv, "FAIL": r.fail}[outcome]("S", msg)


def check_provenance(repo, a, r, cls):
    rel = a["originating_provenance"]["core_register"] if isinstance(a.get("originating_provenance"), dict) and \
        isinstance(a["originating_provenance"].get("core_register"), str) else None
    if not rel:
        r.fail("P", "originating_provenance.core_register missing")
        return
    if designated(repo, rel, cls, "originating_provenance", r, "P", "originating_provenance.core_register") is None:
        return
    reg = load_json(repo, rel, r, "P")
    if reg is None:
        return
    label = a["human_gate"]["display_name"]
    if a["is_originating_deployment"]:
        if reg.get("human_gate") != label:
            r.fail("P", f"originating deployment, but its Human Gate label '{label}' differs from the frozen core "
                        f"register's '{reg.get('human_gate')}'")
        else:
            r.ok("P", f"originating deployment: Human Gate label matches the frozen core register ('{label}')")
    else:
        r.ok("P", f"independent deployment: the frozen core register (Human Gate '{reg.get('human_gate')}') is "
                  "originating provenance only; this deployment's authority is deploy/AUTHORITY.json")


def main(argv):
    require = "--require-lifecycle" in argv
    argv = [x for x in argv if x != "--require-lifecycle"]
    repo = os.path.abspath(argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    r = Report()
    files = tracked_files(repo)
    if not files:
        print("DEPLOYMENT CHECK: could not list the repository's files")
        return 2
    cls = check_manifest(repo, files, r)
    a = check_authority(repo, r)
    if a is not None:
        check_binding(a, r)
        check_state(repo, a, r, cls, files, require)
        check_provenance(repo, a, r, cls)
    print("\n".join(r.lines))
    verdict = "FAIL" if r.failed else "PASS"
    print(f"DEPLOYMENT CHECK: {verdict} — {r.failed} failed, {r.unverified} unverified (not counted as passing)")
    return 1 if r.failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
