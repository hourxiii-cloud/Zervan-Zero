"""TEST ONLY. Deterministic per-stream gate keys for the simulator, so runs are reproducible.
Never imported by gtx/ (checked in test_transport.py). Real links take provisioned keys (O-6, Human Gate)."""
import random

from gtx import constants as C


def test_keys(seed):
    r = random.Random(("gtx-test-keys", seed).__repr__())
    return {C.STREAM_AB: r.randbytes(48), C.STREAM_BA: r.randbytes(48)}
