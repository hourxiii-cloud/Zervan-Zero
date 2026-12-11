"""Suite 3 — authenticated interaction (rebased from the Nov 21 suite to Rev-B): live phase, HMAC-SHA-384,
policy reasons, replay, denial non-mutation, 64 authenticated movements across a revolution wrap, closure."""
import json, math, os, random, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from dataclasses import replace
from fractions import Fraction
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tests/testkeys.py (test only)
from testkeys import test_sign
from gtx import constants as C, envelope as E, transport as T
from gtx.gate import Gate, Signer, envelope_hash

checks = 0; families = set()
def ck(v, name):
    global checks
    checks += 1; families.add(name)
    if not v: raise AssertionError(name)

def rot_step():
    a = math.radians(6.628001690075734)
    def rx(a): c, s = math.cos(a), math.sin(a); return [[1, 0, 0], [0, c, -s], [0, s, c]]
    def ry(a): c, s = math.cos(a), math.sin(a); return [[c, 0, s], [0, 1, 0], [-s, 0, c]]
    def rz(a): c, s = math.cos(a), math.sin(a); return [[c, -s, 0], [s, c, 0], [0, 0, 1]]
    return mm(rz(a), mm(ry(a), rx(a)))
def mm(a, b): return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
STEP = rot_step()
I3 = [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]

def attempt(st, req, orient):
    before = (st.m, tuple(st.trace), frozenset(st.gate.used_nonces), st.env_hash, st.broken)
    d, mv, em = st.move(req)
    if not d.allowed:
        ck((st.m, tuple(st.trace), frozenset(st.gate.used_nonces), st.env_hash, st.broken) == before, "denial_nonmutation")
        ck(mv is None and em is None, "denial_no_movement")
        return d, orient
    ck(mv.index == before[0] and st.m == before[0] + 1, "live_phase_advancement")
    ck(req.nonce in st.gate.used_nonces, "successful_nonce_commit")
    return d, mm(STEP, orient)

rng = random.Random(20261211)
for trial in range(200):
    link, key, wrong = rng.randbytes(48), rng.randbytes(48), rng.randbytes(48)
    env = E.pack(rng.randbytes(127), rng.randbytes(381), rng.randbytes(4))
    env2 = E.pack(rng.randbytes(127), rng.randbytes(381), rng.randbytes(4))
    h, h2 = envelope_hash(env), envelope_hash(env2)
    st = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB)); sg = Signer(key, link, C.STREAM_AB)
    st.load(env); orient = I3
    d, orient = attempt(st, sg.sign(0, 7, h, nonce=10), orient)
    ck(not d.allowed and d.reason == "PHASE_MISMATCH", "phase_spoof_denial")
    d, orient = attempt(st, Signer(wrong, link, C.STREAM_AB).sign(0, 1, h2, nonce=11), orient)
    ck(not d.allowed and d.reason == "AUTHENTICATION", "forged_envelope_denial")
    good = sg.sign(0, 1, h, nonce=12)
    st_t = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB)); st_t.load(env2)  # envelope changed after signing
    d, _ = attempt(st_t, good, I3)
    ck(not d.allowed and d.reason == "AUTHENTICATION", "tampered_envelope_denial")
    d, orient = attempt(st, replace(good, tag=bytes([good.tag[0] ^ 1]) + good.tag[1:]), orient)
    ck(not d.allowed and d.reason == "AUTHENTICATION", "tag_tamper_denial")
    d, orient = attempt(st, test_sign(key, link, C.STREAM_BA, 0, 1, 13, h), orient)
    ck(not d.allowed and d.reason == "DIRECTION", "authenticated_direction_denial")
    st_x = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB, valid_from=5)); st_x.load(env)
    d, _ = attempt(st_x, sg.sign(0, 1, h, nonce=14), I3)
    ck(not d.allowed and d.reason == "TIME", "authenticated_expiry_denial")
    d, orient = attempt(st, test_sign(key, link, C.STREAM_AB, 0, 1, 15, h, declared=h2), orient)
    ck(not d.allowed and d.reason == "INTEGRITY", "authenticated_integrity_denial")
    for name, value in [("nonce", 999), ("phase", 2), ("stream", C.STREAM_BA), ("revolution", 1), ("link_id", rng.randbytes(48)), ("env_hash", h2)]:
        d, orient = attempt(st, replace(good, **{name: value}), orient)
        ck(not d.allowed and d.reason == "AUTHENTICATION", "signed_field_mutation_denial_" + name)
    moves = []
    for k in range(64):
        if st.phase == 1 and st.env is None:
            st.load(env if st.revolution == 0 else env2)
        hh = st.env_hash
        d, orient = attempt(st, sg.sign(st.revolution, st.phase, hh, nonce=100 + k), orient)
        ck(d.allowed and d.reason == "ALLOW", "authenticated_movement")
        moves.append(st.trace[-1])
    ck(st.revolution == 2 and st.phase == 1 and len(st.trace) == 64, "revolution_wrap")
    ck(max(abs(orient[i][j] - (i == j)) for i in range(3) for j in range(3)) < 1e-9, "orientation_closure")
    ck([m.phase for m in moves] == list(range(1, 33)) * 2, "phase_order")
    ck(len(st.gate.used_nonces) == 64, "nonce_count")
    ck(all(m.env_hash == (h if m.revolution == 0 else h2).hex() for m in moves), "envelope_hash_preservation")
    ck(all(m.t == Fraction(m.index, 1542) for m in moves), "exact_movement_clock")
    st.load(env)
    d, orient = attempt(st, sg.sign(2, 1, h, nonce=100), orient)
    ck(not d.allowed and d.reason == "REPLAY", "replay_after_wrap")
    d, orient = attempt(st, Signer(wrong, link, C.STREAM_AB).sign(2, 1, h, nonce=500), orient)
    ck(not d.allowed and d.reason == "AUTHENTICATION", "wrong_key_denial")
    st2 = T.Stream(C.STREAM_AB, Gate(link, key, C.STREAM_AB)); o2 = I3
    for k in range(64):
        if st2.phase == 1 and st2.env is None:
            st2.load(env if st2.revolution == 0 else env2)
        d, o2 = attempt(st2, sg.sign(st2.revolution, st2.phase, st2.env_hash, nonce=100 + k), o2)
    ck(list(st2.trace) == moves and st2.gate.used_nonces == st.gate.used_nonces, "deterministic_replay")

print(json.dumps({"suite": "authenticated_interaction", "status": "PASS", "assertions": checks,
                  "families": len(families), "family_names": sorted(families), "scenarios": 200,
                  "authentication": "HMAC-SHA-384 over domain, stream, link id, revolution, phase, nonce, loaded-envelope SHA-384, declared SHA-384"}, indent=2))
