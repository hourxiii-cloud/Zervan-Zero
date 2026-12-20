"""G5 trust chain (R3.1 C5 as amended by R3.2 D3): TBR, Anchor Record, Cutover/Rollback Records,
durable signed provenance. Hash comparisons use SHA-256 for anchoring (matching existing freeze practice)
and SHA-384 inside new records. This module verifies; it never creates authority."""
import base64
import hashlib
import json

from .crypto import CryptoFailure, dsa_sign, dsa_verify, kid_of, sha384
from .enc import canonical_json

CTX_CUTOVER = "ZERVAN-PQC-R3 G5 cutover"
CTX_ROLLBACK = "ZERVAN-PQC-R3 G5 rollback"
CTX_MANIFEST = "ZERVAN-MANIFEST-v1"


class G5Failure(Exception):
    pass


def sha256_hex(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def make_tbr(pk: bytes, created_utc: str) -> bytes:
    return canonical_json({
        "purpose": "ZERVAN-PQC-R3 human-gate-key", "alg": "ML-DSA-65", "kid": kid_of(pk).hex(),
        "pk_sha384": sha384(pk).hex(), "pk": base64.b64encode(pk).decode(), "created_utc": created_utc})


def make_ar(tbr: bytes, human_gate_kid: bytes, pkg: bytes, verifier: bytes, rollback_pkg_sha256: str,
            created_utc: str) -> bytes:
    return canonical_json({
        "tbr_sha256": sha256_hex(tbr), "tbr_sha384": sha384(tbr).hex(), "human_gate_kid": human_gate_kid.hex(),
        "pqc_package_sha256": sha256_hex(pkg), "verifier_sha256": sha256_hex(verifier),
        "rollback_package_sha256": rollback_pkg_sha256, "created_utc": created_utc})


def make_record(action: str, ar: bytes, pkg_sha256: str, rollback_sha256: str, not_before: int, not_after: int):
    return canonical_json({"action": action, "ar_sha256": sha256_hex(ar), "pqc_package_sha256": pkg_sha256,
                           "rollback_package_sha256": rollback_sha256, "not_before": not_before,
                           "not_after": not_after})


def sign_record(sk, record: bytes, ctx: str) -> bytes:
    return dsa_sign(sk, record, ctx)


def verify_activation(*, offline_ar_sha256: str, ar: bytes, tbr: bytes, pkg: bytes, verifier: bytes,
                      record: bytes, sig: bytes, now: int, action: str = "activate") -> dict:
    """Implements RT5, V0, V1, V2, V3 in order. Raises G5Failure on the first failure."""
    # RT5: Human Gate's offline copy of the AR hash
    if sha256_hex(ar) != offline_ar_sha256:
        raise G5Failure("RT5: AR does not match the Human Gate offline reference")
    a = json.loads(ar)
    if canonical_json(a) != ar:
        raise G5Failure("AR not canonical")
    # V0: authenticate verifier and package before use
    if sha256_hex(verifier) != a["verifier_sha256"] or sha256_hex(pkg) != a["pqc_package_sha256"]:
        raise G5Failure("V0: verifier/package hash mismatch — verifier not executed")
    # V1: TBR against AR
    if sha256_hex(tbr) != a["tbr_sha256"] or sha384(tbr).hex() != a["tbr_sha384"]:
        raise G5Failure("V1: TBR hash mismatch")
    t = json.loads(tbr)
    pk = base64.b64decode(t["pk"])
    if kid_of(pk).hex() != t["kid"] or t["kid"] != a["human_gate_kid"] or sha384(pk).hex() != t["pk_sha384"]:
        raise G5Failure("V1: TBR key binding mismatch")
    # V2: record signature with anchored key; record commits to the exact AR
    ctx = CTX_CUTOVER if action == "activate" else CTX_ROLLBACK
    try:
        dsa_verify(pk, sig, record, ctx)
    except CryptoFailure:
        raise G5Failure("V2: record signature invalid for anchored Human Gate key")
    r = json.loads(record)
    if r["action"] != action or r["ar_sha256"] != sha256_hex(ar):
        raise G5Failure("V2: record does not commit to the confirmed AR / action")
    if r["pqc_package_sha256"] != a["pqc_package_sha256"] or \
            r["rollback_package_sha256"] != a["rollback_package_sha256"]:
        raise G5Failure("V2: record package hashes differ from AR")
    # V3: activation window
    if not (r["not_before"] <= now <= r["not_after"]):
        raise G5Failure("V3: outside activation window")
    return {"result": "ACTIVATE" if action == "activate" else "ROLLBACK", "ar_sha256": sha256_hex(ar)}


def sign_manifest(sk, pk, manifest: dict):
    body = canonical_json(manifest)
    return body, {"alg": "ML-DSA-65", "ctx": CTX_MANIFEST, "kid": kid_of(pk).hex(),
                  "sig": base64.b64encode(dsa_sign(sk, body, CTX_MANIFEST)).decode()}


def verify_manifest(pk, body: bytes, sigobj: dict):
    if sigobj.get("alg") != "ML-DSA-65" or sigobj.get("ctx") != CTX_MANIFEST or sigobj.get("kid") != kid_of(pk).hex():
        raise G5Failure("manifest signature metadata")
    dsa_verify(pk, base64.b64decode(sigobj["sig"]), body, CTX_MANIFEST)
