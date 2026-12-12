"""TEST ONLY. Deterministic per-stream gate keys and link ids for the simulator, so runs are reproducible, and (R3)
O-6 admissions for a link id from a test gate of the pinned PQC candidate (pqc-r8/tests/testpki.py).
Never imported by gtx/ (checked in test_transport.py). Real links take provisioned keys and gate-issued link ids.
The PQC package is found through ZPQC_PACKAGE (set by run_qualification.py and CI); the vault library through
ZPQC_VAULT_LIB."""
import hmac
import os
import random
import sys

from gtx import constants as C

T_NOW = 1_765_000_000 + 10  # test-gate time (PQC simulator clock origin + 10 s)


def test_keys(seed):
    r = random.Random(("gtx-test-keys", seed).__repr__())
    return {C.STREAM_AB: r.randbytes(48), C.STREAM_BA: r.randbytes(48)}


def test_link_id(seed):
    return random.Random(("gtx-test-link-id", seed).__repr__()).randbytes(48)


_ctx = None


def o6_ctx():
    """One test gate and two test nodes (A, B) with their trust stores, shared by every test link in a process."""
    global _ctx
    if _ctx is None:
        pqc = os.environ.get("ZPQC_PACKAGE")
        if not pqc:
            raise RuntimeError("ZPQC_PACKAGE not set: R3 links need the pinned PQC package for O-6 admissions")
        for p in (pqc, os.path.join(pqc, "tests")):
            if p not in sys.path:
                sys.path.insert(0, p)
        import testpki
        from zpqc import crypto
        gate = testpki.Gate()
        ska, pka = crypto.dsa_generate()
        skb, pkb = crypto.dsa_generate()
        ka, kb = crypto.kid_of(pka), crypto.kid_of(pkb)
        _ctx = {"gate": gate, "kids": (ka, kb), "stores": (gate.store(ska), gate.store(skb)), "issued": {}}
    return _ctx


def test_o6(link_id):
    """Link keyword arguments `admissions` and `now` for `link_id`: the test gate issues a certificate for it
    (once) to nodes A and B, and each node's trust store admits it."""
    c = o6_ctx()
    ka, kb = c["kids"]
    sa, sb = c["stores"]
    if link_id not in c["issued"]:
        w = c["gate"].root.issue(link_id, 0, ka, kb, T_NOW - 60, T_NOW + 20 * 86400)
        for st in (sa, sb):
            st.accept_issue(w, T_NOW)
        c["issued"][link_id] = w
    return {"admissions": ((sa.admission(link_id, ka, kb, T_NOW), sa), (sb.admission(link_id, kb, ka, T_NOW), sb)),
            "now": T_NOW}


def test_link(seed):
    """keyword arguments for Link: provisioned keys, link id and O-6 admissions (test values)."""
    lid = test_link_id(seed)
    return {"keys": test_keys(seed), "link_id": lid, **test_o6(lid)}


def test_sign(key, link_id, stream, revolution, phase, nonce, env_hash, declared=None):
    """Build a request as a key holder could, with any stream / link id / declared hash (attack tests only;
    the production Signer always uses its own stream and link id)."""
    from gtx.gate import Request, signed_bytes
    declared = env_hash if declared is None else declared
    tag = hmac.digest(key, signed_bytes(stream, link_id, revolution, phase, nonce, env_hash, declared), "sha384")
    return Request(stream, link_id, revolution, phase, nonce, declared, tag)
