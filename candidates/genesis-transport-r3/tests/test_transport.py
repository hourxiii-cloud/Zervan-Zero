"""Suite 2 — transport: movement machine, quarters/transactions, exact clock, per-direction streams, delivery
contract (in order, at most once, fail-closed), loss/duplication/delay/restart behaviour."""
import json, math, os, random, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # tests/testkeys.py (test only)
from fractions import Fraction
from gtx import constants as C, envelope as E, transport as T
from gtx.gate import Gate, Signer, envelope_hash
from testkeys import test_keys, test_link_id, test_link, test_sign, test_o6, o6_ctx, T_NOW

checks = 0
families = set()
def ck(ok, name):
    global checks
    checks += 1; families.add(name)
    if not ok: raise AssertionError(name)

rng = random.Random(20261211)
LINK = bytes(range(48))

# A. One stream, one revolution per trial
for trial in range(1000):
    key = rng.randbytes(48)
    st, sg = T.Stream(C.STREAM_AB, Gate(LINK, key, C.STREAM_AB)), Signer(key, LINK, C.STREAM_AB)
    st2, sg2 = T.Stream(C.STREAM_AB, Gate(LINK, key, C.STREAM_AB)), Signer(key, LINK, C.STREAM_AB)
    env = E.pack(rng.randbytes(127), rng.randbytes(381), rng.randbytes(4))
    traces, outs = [], []
    for s, g in ((st, sg), (st2, sg2)):
        s.load(env)
        em, at = {}, []
        for _ in range(32):
            d, mv, e = s.move(g.sign(s.revolution, s.phase, s.env_hash))
            ck(d.allowed, "authorized_movement")
            if e: em[e[1]] = e; at.append(mv.phase)
        ck(at == [8, 16, 24, 32], "transaction_emitted_when_quarter_completes")
        traces.append(list(s.trace)); outs.append(em)
    tr = traces[0]
    ck([m.phase for m in tr] == list(range(1, 33)), "phase_order_P01_P32")
    ck([m.quarter for m in tr] == ["N"] * 8 + ["E"] * 8 + ["S"] * 8 + ["W"] * 8, "quarter_order")
    ck({m.phase: m.cardinal for m in tr if m.cardinal} == {1: "N", 9: "E", 17: "S", 25: "W"}, "cardinal_anchors")
    ck([m.stroke for m in tr] == ["CONVERGE"] * 16 + ["DISCHARGE"] * 16, "stroke_split")
    ck([m.transaction for m in tr] == ["T1"] * 8 + ["T2"] * 8 + ["T3"] * 8 + ["T4"] * 8, "transaction_by_quarter")
    em = outs[0]
    ck(sorted(em) == ["T1", "T2", "T3", "T4"] and all(em[t][0] == 0 for t in em), "four_transactions_per_revolution")
    ck(E.join({t: em[t][2] for t in em}) == env, "transactions_reassemble_envelope")
    ck(all(len(em[t][2]) == 128 for t in em), "transaction_128B")
    ck(all(m.env_hash == envelope_hash(env).hex() for m in tr), "envelope_hash_each_movement")
    ck(all(m.t == Fraction(m.index, 1542) for m in tr) and tr[-1].t + Fraction(1, 1542) == Fraction(1) / C.REVOLUTION_HZ, "exact_clock")
    ck(st.revolution == 1 and st.phase == 1 and st.env is None, "revolution_wrap_clears_envelope")
    ck(traces[0] == traces[1] and outs[0] == outs[1], "deterministic_replay")
    try: st.load(env); st.load(env); ok = False
    except ValueError: ok = True
    ck(ok, "double_load_rejected")
    st.idle()
    try: st.load(env); ok = False
    except ValueError: ok = True
    ck(ok, "load_only_at_P01")
for n in (0, 1, 127, 128, 511, 513, 1024):
    for f in (E.split, E.unpack):
        try: f(bytes(n)); ok = False
        except ValueError: ok = True
        ck(ok, "invalid_envelope_length_rejected")
try: E.join({"T1": bytes(128), "T2": bytes(128), "T3": bytes(128)}); ok = False
except ValueError: ok = True
ck(ok, "partial_join_rejected")

# B. Duplex link behaviour
class Ep:
    def __init__(self, name, idle_every=0):
        self.name, self.k, self.got, self.sent, self.idle_every = name, 0, [], {}, idle_every
    def tick(self):
        self.k += 1
        if self.idle_every and self.k % self.idle_every == 0:
            return None
        ident, pay = random.Random(hash((self.name, self.k))).randbytes(127), random.Random(hash((self.name, self.k, 1))).randbytes(381)
        t = self.k.to_bytes(4, "big")
        self.sent[self.k] = E.pack(ident, pay, t)
        return ident, pay, t
    def receive(self, i, p, t):
        self.got.append((int.from_bytes(t, "big"), E.pack(i, p, t)))

def run(revs, seed, **chan):
    a, b = Ep("A"), Ep("B")
    L = T.Link(a, b, seed=seed, **test_link(seed), **chan)
    L.run(n=revs)
    return a, b, L

def exact(a, b):
    return all(env == b.sent[k] for k, env in a.got) and all(env == a.sent[k] for k, env in b.got)

def in_order_once(x):
    ks = [k for k, _ in x.got]
    return ks == sorted(set(ks))

for seed in range(5):
    a, b, L = run(1542, seed)  # 1,542 revolutions = 32 s
    ck(L.loaded[C.STREAM_AB] == 1542 and L.loaded[C.STREAM_BA] == 1542, "one_envelope_per_revolution_per_direction")
    ck(len(b.got) == 1541 and len(a.got) == 1541, "delivery_latency_one_revolution")
    ck(Fraction(len(b.got) + 1) / (Fraction(1542 * 32) / C.MOVEMENT_HZ) == C.REVOLUTION_HZ, "rate_48_1875_per_direction")
    ck(exact(a, b), "byte_exact_both_directions")
    ck(in_order_once(a) and in_order_once(b), "in_order_at_most_once")
    ck(L.tx[1].m == L.tx[2].m == 1542 * 32, "streams_clock_locked")
    ck(all(L.ch[s].stats["txn_sent"] == 1542 * 4 for s in C.STREAMS), "transactions_192_75_per_second")
    ck(list(L.delivery_log[C.STREAM_AB]) == list(range(1, 1542)), "delivery_at_revolution_boundary")  # 1,541 < DELIVERY_LOG_KEEP
    ck(L.denied == {1: 0, 2: 0}, "no_denials_clean_link")

# Independent directions: loss on A->B only
a, b, L = run(2000, 7, ab_txn_loss=0.3)
ck(len(a.got) == 1999 and len(b.got) < 1999, "directions_independent")

# Loss: per-transaction loss q -> envelope delivered only if all four arrive
for q in (0.01, 0.05, 0.1, 0.2):
    a, b, L = run(2000, int(q * 1000), txn_loss=q)
    p = (1 - q) ** 4
    for x, s in ((b, C.STREAM_AB), (a, C.STREAM_BA)):
        n = 1999
        got = len(x.got)
        sd = math.sqrt(n * p * (1 - p))
        ck(abs(got - n * p) <= 4 * sd + 1, "envelope_loss_amplification_%g" % q)
        inc = L.rx[s].stats["incomplete"]
        ck(inc > 0 and got + inc <= n and L.ch[s].stats["txn_lost"] > 0, "fail_closed_incomplete_dropped")
    ck(exact(a, b) and in_order_once(a) and in_order_once(b), "no_partial_or_corrupt_delivery_under_loss")

# Duplication: never delivered twice
a, b, L = run(2000, 11, dup=0.5)
ck(len(a.got) == len(b.got) == 1999 and in_order_once(a) and in_order_once(b) and exact(a, b), "duplicates_suppressed")
ck(L.ch[1].stats["txn_dup"] > 0, "duplication_was_injected")

# Delay: late envelopes dropped, never reordered
a, b, L = run(3000, 13, max_delay=3)
ck(len(a.got) > 0 and len(b.got) > 0, "delay_delivers_something")  # R2 correction 2: empty delivery is not a pass
ck(in_order_once(a) and in_order_once(b) and exact(a, b), "delay_no_reorder")
ck(L.rx[1].stats["duplicate_or_late"] > 0, "late_envelopes_dropped_and_counted")
ck(L.rx[1].stats["delivered"] + L.rx[1].stats["duplicate_or_late"] + L.rx[1].stats["incomplete"] + len(L.rx[1].due) == 3000, "every_envelope_accounted")

# Restart mid-revolution: that envelope and in-flight ones are lost; the stream resumes at the next P01
a, b, L = run(100, 17, restarts={C.STREAM_AB: {50 * 32 + 12}})
ks = [k for k, _ in b.got]
ck(51 not in ks and 50 in ks and 52 in ks and exact(a, b) and in_order_once(b), "restart_drops_current_resumes_next")
ck(len(a.got) == 99, "restart_other_direction_unaffected")

# Idle revolutions: nothing sent, clock still turns
a, b = Ep("A", idle_every=3), Ep("B")
L = T.Link(a, b, seed=19, **test_link(19)); L.run(n=300)
ck(L.loaded[C.STREAM_AB] == 200 and L.tx[1].m == 300 * 32 and L.ch[1].stats["txn_sent"] == 800, "idle_revolution_turns_without_sending")

# B-GTX-R1-01: the link refuses to start without provisioned keys; key material never comes from the channel seed
good = test_keys(0)
for bad in (None, {}, {C.STREAM_AB: good[C.STREAM_AB]}, {C.STREAM_BA: good[C.STREAM_BA]},
            {C.STREAM_AB: good[C.STREAM_AB], C.STREAM_BA: b"short"},
            {C.STREAM_AB: "x" * 48, C.STREAM_BA: good[C.STREAM_BA]},
            {**good, 3: bytes(48)}):
    try:
        T.Link(Ep("A"), Ep("B"), seed=1, keys=bad, link_id=test_link_id(1), **test_o6(test_link_id(1)))
        ck(False, "link_refuses_missing_or_bad_keys")
    except ValueError:
        ck(True, "link_refuses_missing_or_bad_keys")
for s in range(4):  # same seed, different keys: the gate key is whatever was provisioned, not seed-derived
    k1, k2 = test_keys(100 + s), test_keys(200 + s)
    L1 = T.Link(Ep("A"), Ep("B"), seed=s, keys=k1, link_id=test_link_id(s), **test_o6(test_link_id(s)))
    L2 = T.Link(Ep("A"), Ep("B"), seed=s, keys=k2, link_id=test_link_id(s), **test_o6(test_link_id(s)))
    ck(L1.tx[1].gate._key == k1[1] and L2.tx[1].gate._key == k2[1] and L1.signers[2]._key == k1[2],
       "link_uses_provisioned_keys_only")
# Link id required (Human Gate 2026-12-11): it names the link in every gate tag; no shared default
for bad in (None, b"", bytes(47), bytes(49), "x" * 48, bytearray(48)):
    try:
        T.Link(Ep("A"), Ep("B"), seed=1, keys=test_keys(1), link_id=bad, **test_o6(test_link_id(1)))
        ck(False, "link_refuses_missing_or_bad_link_id")
    except ValueError:
        ck(True, "link_refuses_missing_or_bad_link_id")
for s in range(4):
    lid = test_link_id(300 + s)
    L1 = T.Link(Ep("A"), Ep("B"), seed=s, keys=test_keys(s), link_id=lid, **test_o6(lid))
    ck(L1.link_id == lid and all(L1.tx[x].gate.trusted_link_id == lid and L1.signers[x].link_id == lid
                                 for x in C.STREAMS), "link_uses_provisioned_link_id")
# Two links with the same keys but different ids: an honest signer's tag made on one is denied IDENTITY on the other
kk = test_keys(7)
LA = T.Link(Ep("A"), Ep("B"), seed=7, keys=kk, link_id=test_link_id(70), **test_o6(test_link_id(70)))
LB = T.Link(Ep("A"), Ep("B"), seed=7, keys=kk, link_id=test_link_id(71), **test_o6(test_link_id(71)))
envx = E.pack(bytes(127), bytes(381), bytes(4))
LB.tx[1].load(envx)
reqA = LA.signers[1].sign(LB.tx[1].revolution, LB.tx[1].phase, LB.tx[1].env_hash)
dB = LB.tx[1].gate.decide(LB.tx[1].revolution, LB.tx[1].phase, LB.tx[1].env_hash, reqA)
ck(not dB.allowed and dB.reason == "IDENTITY", "cross_link_honest_tag_denied_identity")
# ...but a holder of the SHARED key can sign link B's id: separation needs distinct keys per link (provisioning rule)
forged = test_sign(kk[1], LB.link_id, 1, LB.tx[1].revolution, LB.tx[1].phase, 9, LB.tx[1].env_hash)
dF = LB.tx[1].gate.decide(LB.tx[1].revolution, LB.tx[1].phase, LB.tx[1].env_hash, forged)
ck(dF.allowed, "shared_keys_do_not_separate_links_precondition_documented")
# The production signer cannot be told to use another stream, link id or declared hash
import inspect
ck(list(inspect.signature(Signer.sign).parameters) == ["self", "revolution", "phase", "env_hash", "nonce"],
   "signer_has_no_identity_override")
# Gate validity windows are validated at construction
for vf, vu in ((5, 4), (-1, 3), (0, 1 << 64), (True, 9), (0, "9"), (1.0, 2)):
    try:
        Gate(test_link_id(1), test_keys(1)[1], 1, valid_from=vf, valid_until=vu)
        ck(False, "gate_window_validated")
    except ValueError:
        ck(True, "gate_window_validated")
# Bounded memory on a long-running stream: replay window, trace, audit, delay map, delivery log
from gtx import gate as G
key1, lid1 = test_keys(5)[1], test_link_id(5)
stm, sgm = T.Stream(1, Gate(lid1, key1, 1)), Signer(key1, lid1, 1)
envm = E.pack(bytes(127), bytes(381), bytes(4))
for r in range(400):  # 12,800 committed movements > 3 x REPLAY_WINDOW
    stm.load(envm)
    for _ in range(32):
        d, mv, em = stm.move(sgm.sign(stm.revolution, stm.phase, stm.env_hash))
        assert d.allowed
ck(len(stm.gate.used_nonces) <= 2 * G.REPLAY_WINDOW and len(stm.trace) <= T.TRACE_KEEP and
   len(stm.gate.audit) <= G.AUDIT_KEEP, "long_run_memory_bounded")
stm.load(envm)
old = sgm.sign(stm.revolution, stm.phase, stm.env_hash, nonce=5)       # long-pruned nonce: still REPLAY
recent = sgm.sign(stm.revolution, stm.phase, stm.env_hash, nonce=400 * 32 - 3)  # in window: REPLAY
ck(stm.gate.decide(stm.revolution, stm.phase, stm.env_hash, old).reason == "REPLAY" and
   stm.gate.decide(stm.revolution, stm.phase, stm.env_hash, recent).reason == "REPLAY", "replay_caught_after_pruning")
a, b, L = run(5000, 23, max_delay=2)
ck(len(L.ch[1].delay_of) <= 9 and len(L.delivery_log[1]) <= T.DELIVERY_LOG_KEEP, "link_histories_bounded")
ck("bytes(range(48))" not in open(os.path.join(ROOT, "gtx", "transport.py")).read(), "no_default_link_id_in_library")
# R3: a Link exists only with confirmed O-6 admissions for exactly its link id (gtx/o6.py)
lid = test_link_id(500)
good = test_o6(lid)
(adm_a, st_a), (adm_b, st_b) = good["admissions"]
def refused(name, **kw):
    try:
        T.Link(Ep("A"), Ep("B"), seed=1, keys=test_keys(1), link_id=kw.pop("link_id", lid), **kw)
        ck(False, name)
    except ValueError:
        ck(True, name)
for bad in (None, (), ((adm_a, st_a),), "admitted", True):
    refused("link_refuses_missing_admission", admissions=bad, now=T_NOW)
refused("link_refuses_missing_time", admissions=good["admissions"], now=None)
refused("link_refuses_admission_for_another_link_id", link_id=test_link_id(501), **good)
refused("link_refuses_admission_confirmed_against_wrong_store", admissions=((adm_a, st_b), (adm_b, st_b)), now=T_NOW)
refused("link_refuses_ends_not_naming_each_other", admissions=((adm_a, st_a), (adm_a, st_a)), now=T_NOW)
class FakeAdmission:  # duck-typed evidence carries no authority
    link_id = lid
    def confirm(self, store, now): return b"x" * 48
refused("link_refuses_substitute_admission_object", admissions=((FakeAdmission(), st_a), (FakeAdmission(), st_b)), now=T_NOW)
Lok = T.Link(Ep("A"), Ep("B"), seed=1, keys=test_keys(1), link_id=lid, **good)
ck(Lok.o6_binding == adm_a.binding == adm_b.binding, "link_records_o6_binding")
c = o6_ctx()
blk = c["gate"].next_addition(T_NOW, blocked=[lid])
for st in c["stores"]:
    st.accept_addition(blk, T_NOW)
refused("link_refuses_stale_admission_after_block", **good)
ck("o6.require(link_id, admissions, now)" in open(os.path.join(ROOT, "gtx", "transport.py")).read(),
   "link_constructor_calls_o6_require")
import ast
for fn in sorted(os.listdir(os.path.join(ROOT, "gtx"))):
    if fn.endswith(".py"):
        src = open(os.path.join(ROOT, "gtx", fn)).read()
        tree = ast.parse(src)
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        mods = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
        ck("randbytes" not in names and "getrandbits" not in names, "no_key_material_from_simulation_rng")
        ck("testkeys" not in mods and "test_keys" not in src, "library_never_imports_test_keys")

print(json.dumps({"suite": "transport", "status": "PASS", "checks": checks, "families": len(families),
                  "family_names": sorted(families)}, indent=2))
