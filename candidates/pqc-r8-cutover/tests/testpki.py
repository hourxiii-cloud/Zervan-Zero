"""TEST ONLY -- O-6 test gate (P7 / O6-B-06). Never used by the protocol library.

With the test-export vault build, the test root and the test operational signer come from fixed seeds, so their
fingerprints are known and pinned in zpqc/trust_root.py (TEST_ROOT_FP, TEST_DENY). With the production vault build
(vault_audit.py, perf.py) there is no import path for known seeds: a fresh root is generated inside the vault and the
in-process production pin is set to it for that run only (a harness action; a real production pin is a frozen build)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from zpqc import crypto, custody as O, trust_root as TR, vault as V  # noqa: E402
from zpqc.crypto import sha384  # noqa: E402

ROOT_SEED = sha384(b"ZERVAN-O6 TEST ROOT")[:32]
OP_SEED = sha384(b"ZERVAN-O6 TEST OPERATIONAL SIGNER")[:32]
DAY = O.DAY
T0 = 1_765_000_000  # simulator clock origin (zpqc.session.Clock base) in seconds


def _test_build():
    return hasattr(V.lib(), "zv_test_import")


def _seeded(seed):
    from helpers import import_secret
    return import_secret(V.K_DSASEED, seed)


class Gate:
    """A complete gate for tests: K3 root, one K3-op delegation, base list, first heartbeat addition."""

    def __init__(self, env=None, t0=T0):
        test = _test_build()
        self.env = env or ("test" if test else "prod")
        if self.env == "test":
            root_sk, op_sk = _seeded(ROOT_SEED), _seeded(OP_SEED)
        else:
            root_sk, _ = crypto.dsa_generate()
            op_sk, _ = crypto.dsa_generate()
            TR.PROD_ROOT_FP = O.fingerprint(crypto.dsa_public(root_sk))  # harness: this run's production pin
        self.root, self.op = O.Signer(root_sk, self.env), O.Signer(op_sk, self.env)
        self.t0 = t0
        self.registry = set()
        self.delegation = self.root.delegate(self.op.pk, O.S_RENEW | O.S_AUTHZ | O.S_ADDITION, 1, t0 - 60,
                                             t0 + 89 * DAY)
        self.base_seq = 1
        self.base = self.root.base_list(1, t0 - 60, t0 + 29 * DAY)
        self.adds = [self.op.addition(self.delegation, 1, 1, O.record_hash(self.base), t0 - 30, t0 + 6 * DAY)]
        self.issues = []

    def link(self, kid_a, kid_b, epoch=0, nb=None, na=None):
        link_id = O.new_link_id(self.registry)
        nb = self.t0 - 60 if nb is None else nb
        na = self.t0 + 29 * DAY if na is None else na
        w = self.root.issue(link_id, epoch, kid_a, kid_b, nb, na)
        self.issues.append(w)
        return link_id, w

    def store(self, node_sk, now=None):
        now = self.t0 if now is None else now
        st = O.TrustStore(self.env, self.root.pk, node_sk, now)
        st.accept_delegation(self.delegation, now)
        st.accept_base_list(self.base, now)
        for a in self.adds:
            st.accept_addition(a, now)
        for w in self.issues:
            st.accept_issue(w, now)
        return st

    def next_addition(self, at, revoked=(), blocked=(), expires=None):
        st_prev = self.adds[-1] if self.adds else self.base
        a = self.op.addition(self.delegation, self.base_seq, len(self.adds) + 1, O.record_hash(st_prev), at,
                             at + 6 * DAY if expires is None else expires, revoked, blocked)
        self.adds.append(a)
        return a
