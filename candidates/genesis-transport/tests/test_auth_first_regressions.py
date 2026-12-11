"""Suite 4 — authentication-first adversarial regressions (rebased to Rev-B), plus gate behaviour on a live link."""
import json, os, random, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tests/testkeys.py (test only)
from dataclasses import replace
from testkeys import test_link, test_sign
from gtx import constants as C, envelope as E, transport as T
from gtx.gate import Gate, Signer, envelope_hash

checks = 0; families = set()
def ck(v, name):
    global checks
    checks += 1; families.add(name)
    if not v: raise AssertionError(name)

rng = random.Random(20261211)
for trial in range(250):
    link, key, wrong = rng.randbytes(48), rng.randbytes(48), rng.randbytes(48)
    env = E.pack(rng.randbytes(127), rng.randbytes(381), rng.randbytes(4))
    other = E.pack(rng.randbytes(127), rng.randbytes(381), rng.randbytes(4))
    h, ho = envelope_hash(env), envelope_hash(other)
    st = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB)); sg = Signer(key, link, C.STREAM_AB)
    st.load(env)
    good = sg.sign(0, 1, h, nonce=100)
    def probe(req, expected="AUTHENTICATION", s=None):
        s = s or st
        state = (s.m, tuple(s.trace), frozenset(s.gate.used_nonces), s.env_hash, s.broken)
        d, mv, em = s.move(req)
        ck(not d.allowed and d.reason == expected, "exact_denial_" + expected)
        ck(mv is None and em is None, "no_denied_movement")
        ck(state == (s.m, tuple(s.trace), frozenset(s.gate.used_nonces), s.env_hash, s.broken), "denial_state_preservation")
    for f, v in [("phase", 7), ("stream", C.STREAM_BA), ("link_id", rng.randbytes(48)), ("revolution", 1),
                 ("nonce", 101), ("env_hash", ho), ("env_hash", b"\x00" * 48)]:
        probe(replace(good, **{f: v})); ck(True, "mutation_" + f)
    alt = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB))
    alt.load(bytes([env[0] ^ 1]) + env[1:])
    probe(good, s=alt); ck(True, "envelope_bit_flip")
    probe(replace(good, tag=b"")); ck(True, "missing_authenticator")
    probe(replace(good, tag=None)); ck(True, "null_authenticator")
    probe(Signer(wrong, link, C.STREAM_AB).sign(0, 1, h, nonce=100)); ck(True, "wrong_key")
    for f, v in [("phase", 0), ("phase", 33), ("phase", -1), ("phase", None), ("phase", True), ("stream", 3),
                 ("nonce", -1), ("nonce", 1 << 64), ("revolution", None), ("link_id", b"x"), ("env_hash", b"\x00" * 47)]:
        probe(replace(good, **{f: v})); ck(True, "malformed_" + f)
    d, mv, em = st.move(good)
    ck(d.allowed and mv is not None, "valid_movement")
    ck(st.phase == 2 and 100 in st.gate.used_nonces, "nonce_commit")
    probe(replace(good, tag=b"\x00" * 48), "AUTHENTICATION")    # bad tag on a used nonce: AUTHENTICATION, not REPLAY
    probe(good, "PHASE_MISMATCH")                                # authenticated, now out of phase
    probe(sg.sign(0, 2, h, nonce=100), "REPLAY")                 # authenticated, in phase, reused nonce
    probe(test_sign(key, link, C.STREAM_AB, 0, 2, 300, h, declared=ho), "INTEGRITY")
    probe(test_sign(key, link, C.STREAM_BA, 0, 2, 301, h), "DIRECTION")
    probe(test_sign(key, rng.randbytes(48), C.STREAM_AB, 0, 2, 302, h), "IDENTITY")
    # R2 correction 2: a malformed request without fields is denied and recorded, never raises
    class Bare: pass
    for bad in (Bare(), None, 7, "req"):
        try:
            probe(bad)
            ck(True, "malformed_object_denied_without_exception")
        except AttributeError:
            ck(False, "malformed_object_denied_without_exception")
    ex = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB, valid_until=0)); ex.m = 32; ex.load(env)
    probe(sg.sign(1, 1, h, nonce=303), "TIME", s=ex)
    for k in range(2, 33):
        d, mv, em = st.move(sg.sign(0, st.phase, h, nonce=100 + k))
        ck(d.allowed and mv is not None, "full_cycle_progression")
    ck(st.phase == 1 and st.revolution == 1 and st.env is None, "revolution_wrap")
    d, mv, em = st.move(sg.sign(1, 1, h, nonce=999))
    ck(not d.allowed and d.reason == "NO_ENVELOPE" and mv is None, "no_envelope_no_movement")
    st.load(env)
    probe(sg.sign(1, 1, h, nonce=102), "REPLAY")
    probe(replace(sg.sign(1, 1, h, nonce=102), tag=b"\x01" * 48), "AUTHENTICATION")
    probe(Signer(wrong, link, C.STREAM_AB).sign(1, 1, ho, nonce=5000)); ck(True, "forged_envelope_denial")

# Live link: corrupted tags during one revolution withdraw that envelope only; no partial envelope is delivered
class Ep:
    def __init__(self, n): self.n, self.k, self.got = n, 0, []
    def tick(self):
        self.k += 1
        return bytes(127), bytes(381), self.k.to_bytes(4, "big")
    def receive(self, i, p, t): self.got.append(int.from_bytes(t, "big"))
for seed in range(20):
    a, b = Ep("A"), Ep("B")
    L = T.Link(a, b, seed=seed, **test_link(seed))
    bad = seed % 40 + 5
    hit = rng.randrange(1, 33)
    def tamper(s, req, bad=bad, hit=hit):
        if s == C.STREAM_AB and req.revolution == bad and req.phase == hit:
            return replace(req, tag=bytes(48))
        return req
    L.tamper = tamper
    L.run(n=60)
    ck(bad + 1 not in b.got and b.got == [k for k in range(1, 60) if k != bad + 1], "live_denial_withdraws_one_envelope")
    ck(L.denied[C.STREAM_AB] == 1 and L.denied[C.STREAM_BA] == 0, "live_denial_counted")
    ck(a.got == list(range(1, 60)), "live_other_direction_unaffected")
    ck(L.ch[C.STREAM_AB].stats["txn_sent"] == 60 * 4 - (4 - (hit - 1) // 8), "live_no_transactions_after_denial")

print(json.dumps({"suite": "auth_first_regressions", "status": "PASS", "assertions": checks,
                  "families": len(families), "family_names": sorted(families), "scenarios": 250}, indent=2))
