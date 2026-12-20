"""Zervan envelope policy: which signature suite Zervan's envelope tools may use. Fail closed, no mixed mode, no fallback.

Human Gate ruling (2026-12-20): cutover is a signed configuration change on Zero main that switches the active envelope
from P-256 to PQC R8 and turns P-256 off, followed by the cutover release tag. This module is the thing that
switch acts on.
The policy lives in ENVELOPE_POLICY.json at the repository root and has exactly two accepted forms:

  P-256 (the baseline, before cutover). Accepted only byte-for-byte as BASELINE below: the current authorized state,
  pinned here exactly like every other frozen value. Classical signing (ECDSA-SHA512, RSA-PSS-SHA512) is allowed;
  ML-DSA envelopes are refused.

  PQC-R8 (after cutover). Accepted only if the Human Gate's signed cutover chain verifies with the cutover build's
  own G5 verifier (candidates/pqc-r8-cutover/zpqc/g5.py, spec R3-2 §D3): the cutover build matches its SHA256SUMS;
  verify_activation(RT5, V0, V1, V2, V3) passes on the Anchor Record, the Trust Bootstrap Record, the Cutover Record
  and its ML-DSA-65 signature, at the recorded activation time. Then ML-DSA-65 is the only suite: ECDSA and RSA-PSS
  are refused.

  P-256 after a rollback (Human Gate approval 2026-12-20). Once a cutover exists (a cutover/ folder, or cutover/CR.json
  anywhere in HEAD's Git history), the baseline bytes are refused: restoring the old file does not undo a cutover. P-256
  returns only with a rollback policy whose activation chain still verifies and whose rollback record is signed with
  the same G5 key under ctx "ZERVAN-PQC-R3 G5 rollback" (spec V4), at a time inside its signed window.

Anything else (missing file, unknown form, an extra or changed field, a failed check) raises PolicyError, and every
signing and verification call refuses. Nothing ever falls back to the other suite.
"""
import hashlib
import json
import os
import subprocess
import sys

POLICY_NAME = "ENVELOPE_POLICY.json"
PACKAGE = "candidates/pqc-r8-cutover"
CLASSICAL = ("ECDSA-SHA512", "RSA-PSS-SHA512")
BASELINE = b'{"active":"P-256","disabled":[],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n'
PQC_KEYS = {"active", "disabled", "policy", "package", "cutover"}
ROLLBACK_KEYS = {"rollback_record", "rollback_signature", "rolled_back_utc"}
CUTOVER_KEYS = {"anchor_record", "trust_bootstrap_record", "cutover_record", "cutover_signature",
                "offline_ar_sha256", "activated_utc"}


def _find_repo():
    """The nearest folder above this module that holds ENVELOPE_POLICY.json (the repository root); None if none."""
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        if os.path.lexists(os.path.join(d, "ENVELOPE_POLICY.json")):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


REPO_DEFAULT = _find_repo()


class PolicyError(Exception):
    pass


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _read(repo, rel):
    p = os.path.realpath(os.path.join(repo, rel))
    if os.path.commonpath([p, os.path.realpath(repo)]) != os.path.realpath(repo) or not os.path.isfile(p):
        raise PolicyError(f"policy names a file that is missing or outside the repository: {rel}")
    with open(p, "rb") as f:
        return f.read()


def _package_ok(root):
    sums = os.path.join(root, "SHA256SUMS.txt")
    if not os.path.isfile(sums):
        raise PolicyError("cutover build has no SHA256SUMS.txt")
    want = {}
    for line in open(sums, encoding="utf-8").read().splitlines():
        if line.strip():
            h, rel = line.split("  ", 1)
            want[rel] = h
    have = set()
    for d, ds, fs in os.walk(root):
        ds[:] = [x for x in ds if x not in ("__pycache__", "target")]
        for f in fs:
            if f.endswith((".pyc", ".pyo")):
                continue
            rel = os.path.relpath(os.path.join(d, f), root).replace(os.sep, "/")
            if rel != "SHA256SUMS.txt":
                have.add(rel)
    if have != set(want):
        raise PolicyError("cutover build file set differs from its SHA256SUMS")
    for rel, h in want.items():
        with open(os.path.join(root, rel), "rb") as f:
            if _sha(f.read()) != h:
                raise PolicyError(f"cutover build file differs from its SHA256SUMS: {rel}")


def _g5(root):
    """The cutover build's own G5 module. Refuses if a zpqc package from anywhere else is already loaded."""
    loaded = sys.modules.get("zpqc")
    if loaded is not None:
        if os.path.realpath(os.path.dirname(os.path.dirname(loaded.__file__))) != os.path.realpath(root):
            raise PolicyError("a zpqc package from another location is already loaded")
    else:
        sys.path.insert(0, root)
    try:
        from zpqc import g5  # noqa: E402
    finally:
        if sys.path and sys.path[0] == root:
            sys.path.pop(0)
    return g5


def _cutover_seen(repo):
    """Why this repository counts as cut over, or None. A cutover/ folder counts; in a Git work tree, so does any commit
    in HEAD's history that holds cutover/CR.json (deleting the folder does not undo a cutover). If Git is unavailable
    only the folder is checked."""
    if os.path.lexists(os.path.join(repo, "cutover")):
        return "cutover/ exists"
    try:
        r = subprocess.run(["git", "-C", repo, "log", "--format=%H", "HEAD", "--", "cutover/CR.json"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode == 0 and r.stdout.strip():
        return "cutover/CR.json is in this repository's history"
    return None


def _verify(repo, c, record_key, sig_key, now, action):
    """The cutover build's own G5 chain (RT5, V0-V3) for one signed record. Any failure raises PolicyError."""
    root = os.path.join(repo, *PACKAGE.split("/"))
    _package_ok(root)
    g5 = _g5(root)
    try:
        res = g5.verify_activation(
            offline_ar_sha256=c["offline_ar_sha256"], ar=_read(repo, c["anchor_record"]),
            tbr=_read(repo, c["trust_bootstrap_record"]),
            pkg=_read(repo, PACKAGE + "/SHA256SUMS.txt"), verifier=_read(repo, PACKAGE + "/zpqc/g5.py"),
            record=_read(repo, c[record_key]), sig=_read(repo, c[sig_key]), now=now, action=action)
    except PolicyError:
        raise
    except Exception as exc:  # G5Failure, CryptoFailure, VaultError, malformed records: all refuse
        raise PolicyError(f"cutover chain does not verify: {type(exc).__name__}: {exc}")
    return res


def load(repo=None):
    """Return the verified policy as {"active": "P-256"|"PQC-R8", ...}. Raises PolicyError on anything else."""
    if not (repo or REPO_DEFAULT):
        raise PolicyError(f"{POLICY_NAME} not found above {os.path.abspath(__file__)}: every envelope operation is refused")
    repo = os.path.realpath(repo or REPO_DEFAULT)
    path = os.path.join(repo, POLICY_NAME)
    if not os.path.isfile(path) or os.path.islink(path):
        raise PolicyError(f"{POLICY_NAME} missing: every envelope operation is refused")
    raw = open(path, "rb").read()
    if raw == BASELINE:
        seen = _cutover_seen(repo)
        if seen:
            raise PolicyError(f"P-256 baseline refused: {seen}; P-256 returns only through a signed rollback record")
        return {"active": "P-256", "disabled": [], "verified": "baseline (byte-for-byte, no cutover)"}
    try:
        p = json.loads(raw)
    except ValueError:
        raise PolicyError(f"{POLICY_NAME} is not JSON")
    if not isinstance(p, dict) or canonical(p) != raw:
        raise PolicyError(f"{POLICY_NAME} is not in canonical form")
    c = p.get("cutover")
    shape = (p.get("policy") == "ZERVAN-ENVELOPE-POLICY-v1" and p.get("package") == PACKAGE and isinstance(c, dict)
             and set(c) == CUTOVER_KEYS and isinstance(c.get("activated_utc"), int))
    if shape and p.get("active") == "PQC-R8" and set(p) == PQC_KEYS \
            and p["disabled"] == ["ECDSA-SHA512", "P-256", "RSA-PSS-SHA512"]:
        res = _verify(repo, c, "cutover_record", "cutover_signature", c["activated_utc"], "activate")
        return {"active": "PQC-R8", "disabled": p["disabled"], "verified": res, "package": PACKAGE}
    rb = p.get("rollback")
    if shape and p.get("active") == "P-256" and set(p) == PQC_KEYS | {"rollback"} and p["disabled"] == [] \
            and isinstance(rb, dict) and set(rb) == ROLLBACK_KEYS and isinstance(rb.get("rolled_back_utc"), int):
        _verify(repo, c, "cutover_record", "cutover_signature", c["activated_utc"], "activate")
        res = _verify(repo, dict(c, **rb), "rollback_record", "rollback_signature", rb["rolled_back_utc"], "rollback")
        return {"active": "P-256", "disabled": [], "verified": res, "rolled_back": True}
    raise PolicyError(f"{POLICY_NAME} is not the baseline, a verified PQC-R8 policy or a verified rollback")


def require_classical(alg, repo=None):
    """Called before any ECDSA or RSA-PSS operation. Allowed only while the verified policy is P-256 (baseline or rollback)."""
    if alg not in CLASSICAL:
        raise PolicyError(f"unknown classical algorithm {alg!r}")
    pol = load(repo)
    if pol["active"] != "P-256":
        raise PolicyError(f"{alg} refused: the active envelope is {pol['active']} and classical signatures are disabled")
    return pol


def require_pqc(repo=None):
    """Called before any ML-DSA envelope operation. Allowed only while the verified policy is PQC-R8."""
    pol = load(repo)
    if pol["active"] != "PQC-R8":
        raise PolicyError(f"ML-DSA-65 envelopes refused: the active envelope is {pol['active']}")
    return pol, _g5(os.path.join(os.path.realpath(repo or REPO_DEFAULT), *PACKAGE.split("/")))  # load() ran: set


def pqc_sign_manifest(manifest, sk, pk, repo=None):
    """Sign with ML-DSA-65 through the cutover build (zpqc.g5.sign_manifest). Returns (canonical_body, signature)."""
    _, g5 = require_pqc(repo)
    return g5.sign_manifest(sk, pk, manifest)


def pqc_verify_manifest(pk, body, sigobj, repo=None):
    _, g5 = require_pqc(repo)
    g5.verify_manifest(pk, body, sigobj)
    return True
