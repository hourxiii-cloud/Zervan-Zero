import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zpqc import crypto, sim, constants as C, session as S  # noqa: E402
from zpqc.authority import INK, Bouncer  # noqa: E402


class Pair:
    """Initiator/Responder pair on a simulated Genesis link, each with an O-6 trust store and a gate-issued link."""
    def __init__(self, ops=(1, 2), grant_ops=None, ttl=1e9, seed=1, start=True, gate=None, **chan):
        from testpki import Gate
        self.clock = S.Clock()
        self.ink = INK()
        self.bouncer = Bouncer(self.clock)
        self.skI, self.pkI = crypto.dsa_generate()
        self.skR, self.pkR = crypto.dsa_generate()
        self.kI, self.kR = crypto.kid_of(self.pkI), crypto.kid_of(self.pkR)
        self.ink.register(self.kI, self.pkI)
        self.ink.register(self.kR, self.pkR)
        self.auth = b"auth-ref-1"
        self.bouncer.grant(self.auth, self.kI, grant_ops if grant_ops is not None else ops, ttl)
        self.ops = list(ops)
        self.gate = gate or Gate()
        self.link_id, self.issue = self.gate.link(self.kI, self.kR)
        self.tsI, self.tsR = self.gate.store(self.skI), self.gate.store(self.skR)
        self.I = S.Endpoint("I", "I", self.skI, self.pkI, self.ink, self.bouncer, self.clock,
                            peer_kid=self.kR, auth_ref=self.auth, ops=ops, custody=self.tsI, link_id=self.link_id)
        self.R = S.Endpoint("R", "R", self.skR, self.pkR, self.ink, self.bouncer, self.clock, custody=self.tsR)
        self.L = sim.Link(self.I, self.R, self.clock, seed=seed, **chan)
        if start:
            self.I.start(self.ops)

    def establish(self, limit=3000):
        self.L.run(until=lambda: self.I.state in ("ADMITTED", "TERMINATED") and
                   self.R.state in ("ADMITTED", "TERMINATED", "PRE"), limit=limit)
        # let R's beacon stop
        self.L.run(n=4)
        return self.I.state == "ADMITTED" and self.R.state == "ADMITTED"

    def run(self, n):
        self.L.run(n=n)

    def run_until(self, f, limit=200000):
        self.L.run(until=f, limit=limit)


# ---- R5 test-build helpers (need the test-export vault library; the production library has no such symbols) ----
import ctypes  # noqa: E402
from zpqc import vault as V  # noqa: E402


def _tl():
    L = V.lib()
    if not hasattr(L, "zv_test_export_masked"):
        raise AssertionError("unit tests need the test-export vault build (ZPQC_VAULT_LIB)")
    u64, sz, p = ctypes.c_uint64, ctypes.c_size_t, ctypes.c_char_p
    L.zv_test_import.argtypes = [u64, p, sz, ctypes.POINTER(u64)]
    L.zv_test_export_masked.argtypes = [u64, p, sz, p, sz]
    L.zv_test_import.restype = L.zv_test_export_masked.restype = ctypes.c_int32
    return L


def import_secret(kind, data):
    """Load known bytes into the vault (published vectors, reference cross-checks)."""
    h = ctypes.c_uint64(0)
    V.check(_tl().zv_test_import(kind, data, len(data), ctypes.byref(h)), "test import")
    return V.Secret(h.value, kind)


def secret_bytes(s):
    """Read a secret back through a one-time mask (test build only)."""
    n = {V.K_SS: 32, V.K_PRK: 48, V.K_KEY: 32, V.K_PFX: 4, V.K_REKEY: 48, V.K_KEMSEED: 64, V.K_DSASEED: 32}[s.kind]
    mask = os.urandom(n)
    out = ctypes.create_string_buffer(n)
    V.check(_tl().zv_test_export_masked(V.handle(s, s.kind), mask, n, out, n), "test export")
    return bytes(a ^ b for a, b in zip(out.raw, mask))
