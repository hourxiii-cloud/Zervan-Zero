#!/usr/bin/env python3
"""Validate this deployment's boundary and authority record. Read only.

    python3 -I -B kit/deploy/validate_deployment.py [REPO_DIR]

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
  A  deploy/AUTHORITY.json: schema; the display name is a label only; repository, branch and required checks well formed.
  B  repository binding: in CI ($GITHUB_REPOSITORY set) the record's repository must equal it; otherwise UNVERIFIED.
  S  lifecycle state, from ENVELOPE_POLICY.json:
       provisioned    PQC-R8 active: the fingerprint file holds 96 hex characters and cutover/ evidence is present;
       unprovisioned  the P-256 baseline bytes: no fingerprint, no cutover/ evidence. Reported as UNPROVISIONED: this
                      authorizes nothing for production, classical cryptography included;
       anything else  FAIL.
  P  originating provenance: the frozen core register is present; if this is the originating deployment, its Human
     Gate label equals the core register's; if not, the core register is reported as provenance only.
Exit 0 when no check FAILs (UNVERIFIED lines are not failures, and are listed), 1 on any FAIL, 2 if it could not run.
"""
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
SENTINEL_PREFIXES = {"cutover/": "deployment_evidence", "candidates/pqc-r8-cutover/": "deployment_evidence"}
CLASSES = ("universal_product", "originating_provenance", "deployment_configuration", "deployment_evidence")
BASELINE = b'{"active":"P-256","disabled":[],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n'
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
    if os.path.isdir(os.path.join(repo, ".git")):
        cp = subprocess.run(["git", "-C", repo, "ls-files", "-z"], capture_output=True)
        if cp.returncode == 0:
            return sorted(p for p in cp.stdout.decode().split("\0") if p)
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
            or not isinstance((basis.get("cryptographic_root") or {}).get("fingerprint_file"), str):
        problems.append("authority_basis needs repository owner/name, protected_branch, required_checks and "
                        "cryptographic_root.fingerprint_file")
    if problems:
        r.fail("A", "authority record: " + "; ".join(problems))
        return None
    r.ok("A", f"authority record: deployment {a['deployment_id']}, Human Gate label '{hg['display_name']}' (label only), "
              f"{len(seats)} seat(s), {basis['repository']}@{basis['protected_branch']}, "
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
    r.unv("B", "branch protection and merge rights are checked live by kit/deploy/check_repository_settings.py, "
               "not by this offline check")


def check_state(repo, a, r):
    try:
        raw = open(os.path.join(repo, "ENVELOPE_POLICY.json"), "rb").read()
    except OSError as e:
        r.fail("S", f"ENVELOPE_POLICY.json unreadable: {e}")
        return
    fp_rel = a["authority_basis"]["cryptographic_root"]["fingerprint_file"]
    fp_path = os.path.join(repo, fp_rel)
    fp = open(fp_path, encoding="utf-8").read().strip().lower() if os.path.isfile(fp_path) else ""
    evidence = os.path.isdir(os.path.join(repo, "cutover"))
    if raw == BASELINE:
        if fp or evidence:
            r.fail("S", "unprovisioned (P-256 baseline) but a K3 fingerprint or cutover/ evidence is present: "
                        "provisioning files of another deployment must not be carried")
        else:
            r.note("S", "UNPROVISIONED: P-256 baseline, no K3 fingerprint, no cutover evidence. This authorizes "
                        "nothing for production use, classical cryptography included.")
        return
    try:
        p = json.loads(raw)
    except ValueError:
        p = None
    if isinstance(p, dict) and p.get("active") == "PQC-R8":
        bad = []
        if not re.fullmatch(r"[0-9a-f]{96}", fp):
            bad.append(f"{fp_rel} must hold the 96-hex K3 fingerprint")
        if not evidence:
            bad.append("cutover/ evidence missing")
        if bad:
            r.fail("S", "provisioned (PQC-R8 active) but " + "; ".join(bad))
        else:
            r.note("S", f"PROVISIONED: PQC-R8 active; K3 fingerprint {fp[:16]}… ({fp_rel}); cutover evidence present. "
                        "Its live verification is the envelope-state and pqc-cutover checks.")
        return
    r.fail("S", "ENVELOPE_POLICY.json is neither the unprovisioned baseline nor a PQC-R8 activation")


def check_provenance(repo, a, r):
    rel = a["originating_provenance"]["core_register"] if isinstance(a.get("originating_provenance"), dict) and \
        isinstance(a["originating_provenance"].get("core_register"), str) else None
    if not rel:
        r.fail("P", "originating_provenance.core_register missing")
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
    repo = os.path.abspath(argv[1] if len(argv) > 1 else os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    r = Report()
    files = tracked_files(repo)
    if not files:
        print("DEPLOYMENT CHECK: could not list the repository's files")
        return 2
    check_manifest(repo, files, r)
    a = check_authority(repo, r)
    if a is not None:
        check_binding(a, r)
        check_state(repo, a, r)
        check_provenance(repo, a, r)
    print("\n".join(r.lines))
    verdict = "FAIL" if r.failed else "PASS"
    print(f"DEPLOYMENT CHECK: {verdict} — {r.failed} failed, {r.unverified} unverified (not counted as passing)")
    return 1 if r.failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
