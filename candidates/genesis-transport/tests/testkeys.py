"""TEST ONLY. Deterministic per-stream gate keys and link ids for the simulator, so runs are reproducible.
Never imported by gtx/ (checked in test_transport.py). Real links take provisioned keys (O-6, Human Gate)."""
import hmac
import random

from gtx import constants as C


def test_keys(seed):
    r = random.Random(("gtx-test-keys", seed).__repr__())
    return {C.STREAM_AB: r.randbytes(48), C.STREAM_BA: r.randbytes(48)}


def test_link_id(seed):
    return random.Random(("gtx-test-link-id", seed).__repr__()).randbytes(48)


def test_link(seed):
    """keyword arguments for Link: provisioned keys and link id (test values)."""
    return {"keys": test_keys(seed), "link_id": test_link_id(seed)}


def test_sign(key, link_id, stream, revolution, phase, nonce, env_hash, declared=None):
    """Build a request as a key holder could, with any stream / link id / declared hash (attack tests only;
    the production Signer always uses its own stream and link id)."""
    from gtx.gate import Request, signed_bytes
    declared = env_hash if declared is None else declared
    tag = hmac.digest(key, signed_bytes(stream, link_id, revolution, phase, nonce, env_hash, declared), "sha384")
    return Request(stream, link_id, revolution, phase, nonce, declared, tag)
