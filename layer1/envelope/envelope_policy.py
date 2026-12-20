"""Zervan envelope policy: which signature suite Zervan's envelope tools may use. Fail closed, no mixed mode, no fallback.

Human Gate rulings (2026-12-20): cutover is a signed configuration change on Zero main that switches the active envelope
from P-256 to PQC R8 and turns P-256 off, followed by the cutover release tag; the cutover and any rollback are signed
with the separate G5 key; the transition state is anchored in GitHub immutable releases. This module is the thing that
switch acts on. The policy lives in ENVELOPE_POLICY.json at the repository root. States (Seat B, F-06):

  Verified baseline             P-256. Accepted only byte-for-byte as BASELINE, only with no cutover/ folder, and
                                only in a complete local Git history (the repository is the work-tree top, the clone
                                is not shallow, HEAD resolves) in which nothing under cutover/ ever appears.
  Indeterminate                 BASELINE bytes where that history cannot be established (no Git, not a repository,
                                a shallow clone, a Git error): every envelope operation is refused (Seat B F-06).
  Verified activation           PQC-R8 only (ML-DSA-65). ECDSA and RSA-PSS refused.
  Verified G5 rollback          P-256, through a Rollback Record signed with the same G5 key (spec V4).
  Verified G5 abort             P-256, after an activation whose anchor release was published but never finished,
                                through an Abort Record signed with the same G5 key (Seat B F-05). Only while
                                complete local history shows no commit with PQC-R8 active; after a completed
                                activation, only a rollback restores P-256 (Seat B F-07).
  Anything else                 Neither suite: every envelope operation is refused.

The absence of a transition cannot be signed (the G5 key does not exist before the ceremony), so offline the baseline
rests on complete local history; its independent authority is kit/cutover/verify_envelope_state.py against the
immutable releases, with branch protection on main.

Verification runs here, in the existing environment, with hashlib and the `cryptography` package only. No code from
the cutover build is imported or executed to verify anything (spec R3-2 V0; Seat B F-01). In order:
  RT5  the Anchor Record's SHA-256 equals the recorded offline reference;
  V0   every cutover-build file matches its SHA256SUMS, and SHA256SUMS and zpqc/g5.py match the Anchor Record;
  V1   the Trust Bootstrap Record matches the Anchor Record, and its key id and key hash match its public key;
  V2   the record's ML-DSA-65 signature verifies with that key and the record's context string; the record commits
       to this Anchor Record and its package hashes;
  V3   the recorded event time (the anchor release's publish time) lies inside the record's signed window;
  EV   the evidence record, signed with the same key, binds this module, the two wired tools and the anchor checker
       to the cutover build; each named file must match.
Independent provenance of the recorded references (the anchor releases' immutability, asset digests and publish
times) is checked by kit/cutover/verify_envelope_state.py in CI, against GitHub; this module works offline.
"""
import base64
import hashlib
import json
import os
import struct
import subprocess
import sys

POLICY_NAME = "ENVELOPE_POLICY.json"
PACKAGE = "candidates/pqc-r8-cutover"
CLASSICAL = ("ECDSA-SHA512", "RSA-PSS-SHA512")
BASELINE = b'{"active":"P-256","disabled":[],"policy":"ZERVAN-ENVELOPE-POLICY-v1"}\n'
DISABLED = ["ECDSA-SHA512", "P-256", "RSA-PSS-SHA512"]
CTX = {"activate": b"ZERVAN-PQC-R3 G5 cutover", "rollback": b"ZERVAN-PQC-R3 G5 rollback",
       "abort": b"ZERVAN-PQC-R3 G5 abort", "evidence": b"ZERVAN-PQC-R3 G5 evidence", "manifest": b"ZERVAN-MANIFEST-v1"}
LABEL = "ZERVAN-PQC-R3 "  # R8 zpqc/constants.py LABEL, for the key id
MLDSA65_PK, MLDSA65_SIG = 1952, 3309
CUTOVER_KEYS = {"anchor_record", "trust_bootstrap_record", "cutover_record", "cutover_signature", "evidence",
                "evidence_signature", "offline_ar_sha256", "anchor_release", "activated_utc"}
ROLLBACK_KEYS = {"rollback_record", "rollback_signature", "rollback_release", "rolled_back_utc"}
ABORT_KEYS = {"anchor_record", "trust_bootstrap_record", "offline_ar_sha256", "anchor_release", "anchor_published_utc",
              "abort_record", "abort_signature", "abort_release", "aborted_utc"}
BOUND_FILES = ("layer1/envelope/envelope_policy.py", "layer1/compiler/zervan_compiler.py",
               "kit/layer1/tools/validate_envelope.py", "kit/cutover/verify_envelope_state.py")


class PolicyError(Exception):
    pass


def _find_repo():
    """The nearest folder above this module that holds ENVELOPE_POLICY.json (the repository root); None if none."""
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        if os.path.lexists(os.path.join(d, POLICY_NAME)):
            return d
        up = os.path.dirname(d)
        if up == d:
            return None
        d = up


REPO_DEFAULT = _find_repo()


def canonical(obj) -> bytes:
    """The policy file's own form: sorted keys, no spaces, UTF-8, trailing newline."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8") + b"\n"


def jcs(obj) -> bytes:
    """RFC 8785 for the records R8 emits (same rules as R8 zpqc/enc.canonical_json; parity tested in T-ENV-16)."""
    def ser(o):
        if isinstance(o, dict):
            items = sorted(o.items(), key=lambda kv: kv[0].encode("utf-16-be"))
            return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + ser(v) for k, v in items) + "}"
        if isinstance(o, list):
            return "[" + ",".join(ser(x) for x in o) + "]"
        if isinstance(o, float) or (isinstance(o, int) and not isinstance(o, bool) and abs(o) >= 2 ** 53):
            raise PolicyError("number outside the canonical record subset")
        return json.dumps(o, ensure_ascii=False)
    return ser(obj).encode("utf-8")


def _sha256(b):
    return hashlib.sha256(b).hexdigest()


def _sha384(b):
    return hashlib.sha384(b).digest()


def _lp(b):
    return struct.pack(">I", len(b)) + b


def kid_of(pk: bytes) -> bytes:
    """R8 zpqc/crypto.kid_of: SHA-384(lp(LABEL + "kid") || lp(pk)) (parity tested in T-ENV-16)."""
    return _sha384(_lp((LABEL + "kid").encode("ascii")) + _lp(pk))


def _record(raw, what):
    try:
        obj = json.loads(raw)
    except ValueError:
        raise PolicyError(f"{what} is not JSON")
    if not isinstance(obj, dict) or jcs(obj) != raw:
        raise PolicyError(f"{what} is not canonical (RFC 8785)")
    return obj


def _mldsa_verify(pk, sig, msg, ctx):
    try:
        from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey
    except ImportError:
        raise PolicyError("the cryptography package with ML-DSA-65 is required to verify; refused")
    if len(pk) != MLDSA65_PK or len(sig) != MLDSA65_SIG:
        raise PolicyError("ML-DSA-65 key or signature has the wrong length")
    try:
        MLDSA65PublicKey.from_public_bytes(pk).verify(sig, msg, ctx)
    except Exception:
        raise PolicyError(f"ML-DSA-65 signature does not verify (ctx {ctx.decode()})")


def _read(repo, rel):
    p = os.path.realpath(os.path.join(repo, rel))
    if os.path.commonpath([p, os.path.realpath(repo)]) != os.path.realpath(repo) or not os.path.isfile(p):
        raise PolicyError(f"policy names a file that is missing or outside the repository: {rel}")
    with open(p, "rb") as f:
        return f.read()


def _package_ok(root):
    """V0, part 1: every cutover-build file matches its SHA256SUMS (hashlib only; nothing is executed)."""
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
            if _sha256(f.read()) != h:
                raise PolicyError(f"cutover build file differs from its SHA256SUMS: {rel}")


def _verify(repo, c, record_key, sig_key, at, action, v0=True):
    """RT5, V0, V1, V2, V3 for one signed record, in the existing environment. Returns the anchored key and the AR.
    An abort runs no cutover-build code and never activated it, so it skips V0 (v0=False)."""
    ar = _read(repo, c["anchor_record"])
    if _sha256(ar) != c["offline_ar_sha256"]:
        raise PolicyError("RT5: Anchor Record does not match the recorded offline reference")
    a = _record(ar, "Anchor Record")
    root = os.path.join(repo, *PACKAGE.split("/"))
    if v0:
        _check_package(repo, root, a)
    tbr = _read(repo, c["trust_bootstrap_record"])
    return _bind_and_check(repo, c, record_key, sig_key, at, action, ar, a, tbr)


def _check_package(repo, root, a):
    """V0: the cutover build is intact and is the one the Anchor Record names."""
    _package_ok(root)
    if _sha256(_read(repo, PACKAGE + "/SHA256SUMS.txt")) != a.get("pqc_package_sha256") or \
            _sha256(_read(repo, PACKAGE + "/zpqc/g5.py")) != a.get("verifier_sha256"):
        raise PolicyError("V0: cutover build or verifier hash differs from the Anchor Record")


def _bind_and_check(repo, c, record_key, sig_key, at, action, ar, a, tbr):
    """V1, V2, V3."""
    if _sha256(tbr) != a.get("tbr_sha256") or _sha384(tbr).hex() != a.get("tbr_sha384"):
        raise PolicyError("V1: Trust Bootstrap Record hash differs from the Anchor Record")
    t = _record(tbr, "Trust Bootstrap Record")
    try:
        pk = base64.b64decode(t["pk"], validate=True)
    except Exception:
        raise PolicyError("V1: Trust Bootstrap Record public key is not base64")
    if t.get("purpose") != "ZERVAN-PQC-R3 human-gate-key" or t.get("alg") != "ML-DSA-65" \
            or _sha384(pk).hex() != t.get("pk_sha384") or kid_of(pk).hex() != t.get("kid") \
            or t.get("kid") != a.get("human_gate_kid"):
        raise PolicyError("V1: Trust Bootstrap Record key binding mismatch")
    rec, sig = _read(repo, c[record_key]), _read(repo, c[sig_key])
    _mldsa_verify(pk, sig, rec, CTX[action])
    r = _record(rec, f"{action} record")
    if r.get("action") != action or r.get("ar_sha256") != _sha256(ar) \
            or r.get("pqc_package_sha256") != a.get("pqc_package_sha256") \
            or r.get("rollback_package_sha256") != a.get("rollback_package_sha256"):
        raise PolicyError(f"V2: {action} record does not commit to this Anchor Record and its package hashes")
    if not (isinstance(r.get("not_before"), int) and isinstance(r.get("not_after"), int)
            and r["not_before"] <= at <= r["not_after"]):
        raise PolicyError(f"V3: recorded {action} time is outside the signed window")
    return pk, a


def _evidence(repo, c, pk, a):
    """EV: the evidence record binds the qualified policy module, wired tools and anchor checker to the cutover build."""
    ev = _read(repo, c["evidence"])
    _mldsa_verify(pk, _read(repo, c["evidence_signature"]), ev, CTX["evidence"])
    e = _record(ev, "evidence record")
    files = e.get("files")
    if e.get("purpose") != "ZERVAN-PQC cutover evidence" or e.get("pqc_package_sha256") != a.get("pqc_package_sha256") \
            or not isinstance(files, dict) or set(files) != set(BOUND_FILES):
        raise PolicyError("EV: evidence record does not bind this cutover build and the required files")
    for rel, h in files.items():
        if _sha256(_read(repo, rel)) != h:
            raise PolicyError(f"EV: {rel} differs from the signed evidence (changing it needs new signed evidence)")


def _git(repo, *args):
    try:
        r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PolicyError(f"indeterminate: Git history cannot be established ({type(exc).__name__}); every envelope "
                          f"operation is refused (use a full clone)")
    if r.returncode != 0:
        raise PolicyError(f"indeterminate: git {args[0]} failed ({r.stderr.strip()[:120]}); every envelope operation "
                          f"is refused (use a full clone)")
    return r.stdout.strip()


def _cutover_seen(repo):
    """Why this repository counts as cut over (a cutover/ folder, or anything under cutover/ in HEAD's history), or
    None when complete local history shows no cutover. Raises PolicyError when that history cannot be established."""
    if os.path.lexists(os.path.join(repo, "cutover")):
        return "cutover/ exists"
    _full_history(repo)
    if _git(repo, "log", "--format=%H", "HEAD", "--", "cutover"):
        return "cutover/ is in this repository's history"
    return None


def _full_history(repo):
    """Complete local history, or PolicyError: the repository is the top of its own Git work tree, the clone is not
    shallow, HEAD resolves."""
    top = _git(repo, "rev-parse", "--show-toplevel")
    if os.path.realpath(top) != os.path.realpath(repo):
        raise PolicyError("indeterminate: the repository is not the top of its own Git work tree; every envelope "
                          "operation is refused")
    if _git(repo, "rev-parse", "--is-shallow-repository") != "false":
        raise PolicyError("indeterminate: shallow clone, history incomplete; every envelope operation is refused "
                          "(use a full clone)")
    _git(repo, "rev-parse", "--verify", "HEAD")


def _activation_committed(repo):
    """The first commit in HEAD's complete history whose ENVELOPE_POLICY.json has PQC-R8 active, or None (Seat B F-07:
    a completed activation is undone only by a V4 rollback, never by an abort). Raises PolicyError when that history
    cannot be established. Every commit that touched the policy is read, merges and side lines included. A commit
    where the policy is confirmed absent (ls-tree) is skipped; one where it exists but cannot be read is
    indeterminate."""
    _full_history(repo)
    commits = _git(repo, "log", "--full-history", "-m", "--format=%H", "HEAD", "--", POLICY_NAME).split()
    for h in dict.fromkeys(commits):
        if not _git(repo, "ls-tree", "--name-only", h, "--", POLICY_NAME):
            continue  # confirmed absent at this commit (the policy was deleted there)
        try:
            r = subprocess.run(["git", "-C", repo, "cat-file", "blob", f"{h}:{POLICY_NAME}"], capture_output=True,
                               timeout=60)
        except (OSError, subprocess.SubprocessError) as exc:
            raise PolicyError(f"indeterminate: policy history cannot be read ({type(exc).__name__}); refused")
        if r.returncode != 0:
            raise PolicyError(f"indeterminate: {POLICY_NAME} at commit {h[:12]} exists but cannot be read; refused")
        if b'"active":"PQC-R8"' in r.stdout:
            return h
    return None


def load(repo=None):
    """Return the verified state {"active": "P-256"|"PQC-R8", "state": ...}. Raises PolicyError on anything else."""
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
        return {"active": "P-256", "state": "baseline", "disabled": []}
    try:
        p = json.loads(raw)
    except ValueError:
        raise PolicyError(f"{POLICY_NAME} is not JSON")
    if not isinstance(p, dict) or canonical(p) != raw:
        raise PolicyError(f"{POLICY_NAME} is not in canonical form")
    c = p.get("cutover")
    shape = (p.get("policy") == "ZERVAN-ENVELOPE-POLICY-v1" and p.get("package") == PACKAGE and isinstance(c, dict)
             and set(c) == CUTOVER_KEYS and isinstance(c.get("activated_utc"), int)
             and isinstance(c.get("anchor_release"), str) and c["anchor_release"].startswith("cutover-anchor-"))
    if shape and p.get("active") == "PQC-R8" and set(p) == {"active", "disabled", "policy", "package", "cutover"} \
            and p["disabled"] == DISABLED:
        pk, a = _verify(repo, c, "cutover_record", "cutover_signature", c["activated_utc"], "activate")
        _evidence(repo, c, pk, a)
        return {"active": "PQC-R8", "state": "activated", "disabled": DISABLED, "anchor_release": c["anchor_release"]}
    rb = p.get("rollback")
    if shape and p.get("active") == "P-256" and set(p) == {"active", "disabled", "policy", "package", "cutover",
                                                          "rollback"} and p["disabled"] == [] \
            and isinstance(rb, dict) and set(rb) == ROLLBACK_KEYS and isinstance(rb.get("rolled_back_utc"), int) \
            and isinstance(rb.get("rollback_release"), str) and rb["rollback_release"].startswith("rollback-") \
            and rb["rolled_back_utc"] >= c["activated_utc"]:
        pk, a = _verify(repo, c, "cutover_record", "cutover_signature", c["activated_utc"], "activate")
        _evidence(repo, c, pk, a)
        _verify(repo, dict(c, **rb), "rollback_record", "rollback_signature", rb["rolled_back_utc"], "rollback")
        return {"active": "P-256", "state": "rolled_back", "disabled": [], "anchor_release": c["anchor_release"],
                "rollback_release": rb["rollback_release"]}
    ab = p.get("abort")
    if p.get("active") == "P-256" and set(p) == {"active", "disabled", "policy", "package", "abort"} \
            and p.get("policy") == "ZERVAN-ENVELOPE-POLICY-v1" and p.get("package") == PACKAGE and p["disabled"] == [] \
            and isinstance(ab, dict) and set(ab) == ABORT_KEYS \
            and all(isinstance(ab.get(k), int) for k in ("anchor_published_utc", "aborted_utc")) \
            and isinstance(ab.get("anchor_release"), str) and ab["anchor_release"].startswith("cutover-anchor-") \
            and isinstance(ab.get("abort_release"), str) and ab["abort_release"].startswith("abort-") \
            and ab["aborted_utc"] > ab["anchor_published_utc"]:
        done = _activation_committed(repo)
        if done:
            raise PolicyError(f"abort refused: an activation was committed ({done[:12]}); after a completed "
                              f"activation P-256 returns only through a signed rollback (V4)")
        _verify(repo, ab, "abort_record", "abort_signature", ab["aborted_utc"], "abort", v0=False)
        return {"active": "P-256", "state": "aborted", "disabled": [], "anchor_release": ab["anchor_release"],
                "abort_release": ab["abort_release"]}
    raise PolicyError(f"{POLICY_NAME} is not the baseline, a verified activation or a verified rollback")


def require_classical(alg, repo=None):
    """Called before any ECDSA or RSA-PSS operation. Allowed only while the verified state is P-256."""
    if alg not in CLASSICAL:
        raise PolicyError(f"unknown classical algorithm {alg!r}")
    pol = load(repo)
    if pol["active"] != "P-256":
        raise PolicyError(f"{alg} refused: the active envelope is {pol['active']} and classical signatures are disabled")
    return pol


def require_pqc(repo=None):
    """Called before any ML-DSA envelope operation. Allowed only while the verified state is PQC-R8."""
    pol = load(repo)
    if pol["active"] != "PQC-R8":
        raise PolicyError(f"ML-DSA-65 envelopes refused: the active envelope is {pol['active']}")
    return pol


def _g5(root):
    """The cutover build's G5 module, for signing only, after load() has authenticated the package (V0). Refuses if a
    zpqc package from anywhere else is already loaded, or if any loaded zpqc module is not from this package."""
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
    for name, mod in list(sys.modules.items()):
        if name == "zpqc" or name.startswith("zpqc."):
            f = getattr(mod, "__file__", None)
            if f and os.path.commonpath([os.path.realpath(f), os.path.realpath(root)]) != os.path.realpath(root):
                raise PolicyError(f"loaded module {name} is not from the authenticated cutover build")
    return g5


def pqc_sign_manifest(manifest, sk, pk, repo=None):
    """Sign with ML-DSA-65 through the authenticated cutover build's vault (zpqc.g5.sign_manifest)."""
    require_pqc(repo)
    g5 = _g5(os.path.join(os.path.realpath(repo or REPO_DEFAULT), *PACKAGE.split("/")))
    return g5.sign_manifest(sk, pk, manifest)


def pqc_verify_manifest(pk, body, sigobj, repo=None):
    """Verify an ML-DSA-65 manifest signature here, with the cryptography package (no candidate code)."""
    require_pqc(repo)
    if not isinstance(sigobj, dict) or sigobj.get("alg") != "ML-DSA-65" or sigobj.get("ctx") != CTX["manifest"].decode() \
            or sigobj.get("kid") != kid_of(pk).hex():
        raise PolicyError("manifest signature metadata")
    _mldsa_verify(pk, base64.b64decode(sigobj["sig"]), body, CTX["manifest"])
    return True
