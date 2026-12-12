"""W-01: Chronos inter-node sync, deterministic simulation (no sockets). Two ChronosSync instances, each on its own
simulated clock (offset, ppm, steps), exchanging TIMING data through a seeded delay/jitter/loss model, one TIMING
record per revolution per node (as the PQC session sends one record per envelope). Prints a JSON result; exit 0 only
if every check passes. Usage: test_chronos.py"""
import heapq
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from w1 import chronos as CH, ring as R  # noqa: E402

checks, families = 0, set()


def ck(ok, name, detail=""):
    global checks
    checks += 1
    families.add(name)
    if not ok:
        raise AssertionError("%s %s" % (name, detail))


class SimNode:
    def __init__(self, role, ppm, off_ns, asym):
        self.ppm, self.off = ppm * 1e-6, float(off_ns)
        self.sync = CH.ChronosSync(role, self.local(0.0), asym)
        self.queue = []
        self.rev = None

    def local(self, T):
        return T * (1 + self.ppm) + self.off

    def real(self, t_local):
        return (t_local - self.off) / (1 + self.ppm)


def run(seconds, ppm_b=80.0, off_b=123_456_789.0, delay_ns=3e6, jitter_ns=3e5, loss=0.0, asym=2e5, steps=(),
        late=None, queued=None, seed=1):
    """Returns (A, B, log). steps: ((real_time_ns, node 'A'|'B', step_ns), ...). queued: (probability, extra_ns) of a
    datagram being held up in a queue or by host scheduling (extra one-way delay, as on a loaded machine)."""
    rng = random.Random(seed)
    A = SimNode("A", 0.0, 0.0, asym)
    B = SimNode("B", ppm_b, off_b, asym)
    nodes = {"A": A, "B": B}
    peer = {"A": "B", "B": "A"}
    ev = []
    n = 0

    def push(T, kind, who, data=None, meta=None):
        nonlocal n
        n += 1
        heapq.heappush(ev, (T, n, kind, who, data, meta))

    for w, nd in nodes.items():
        r, t = nd.sync.next_boundary(nd.local(0.0))
        push(nd.real(t), "boundary", w, r)
    for T, w, s in steps:
        push(T, "step", w, s)
    log = {"datagrams": [], "boundaries": {"A": {}, "B": {}}, "open": {"A": [], "B": []}}
    end = seconds * 1e9
    while ev:
        T, _, kind, who, data, meta = heapq.heappop(ev)
        if T > end:
            break
        nd = nodes[who]
        if kind == "step":
            nd.off += data
            continue
        if kind == "boundary":
            rev = data
            sched = nd.sync.boundary(rev)
            if abs(nd.local(T) - sched) > 1.0:  # the schedule moved under us (realignment): re-plan
                r, t = nd.sync.next_boundary(nd.local(T))
                push(max(nd.real(t), T + 1), "boundary", who, r)
                continue
            log["boundaries"][who][rev] = T
            log["open"][who].append((rev, nd.sync.data_open(rev)))
            nd.queue.extend(nd.sync.on_boundary(rev, nd.local(T)))
            payload = nd.queue.pop(0)(nd.local(T)) if nd.queue else None  # one TIMING record per envelope
            if rng.random() >= loss:
                d = delay_ns + rng.uniform(-jitter_ns, jitter_ns)
                if late is not None and who == "A" and rev == late[0]:
                    d += late[1]
                if queued is not None and rng.random() < queued[0]:
                    d += rng.uniform(0.5, 1.0) * queued[1]
                push(T + d, "deliver", peer[who], payload, (who, rev))
            r, t = nd.sync.next_boundary(nd.local(T) + 1.0)
            push(nd.real(t), "boundary", who, r)
        elif kind == "deliver":
            arrival = nd.local(T)
            sender, srev = meta
            ident = nd.sync.peer_rev(arrival)
            log["datagrams"].append((who, sender, srev, ident, nodes[sender].sync.aligned))
            if data is not None:
                nd.sync.on_timing(data, arrival)
    return A, B, log


def phase_err(log, after_rev):
    """Real-time phase of B relative to A + 90 degrees, per common revolution number, after alignment."""
    a, b = log["boundaries"]["A"], log["boundaries"]["B"]
    return [b[r] - a[r] - R.QUARTER_NS for r in sorted(set(a) & set(b)) if r >= after_rev]


def ident_ok(log, who):
    """Every datagram labelled while aligned carries the revolution it was actually sent in (A numbering)."""
    lab = [(srev, ident) for (rcv, snd, srev, ident, al) in log["datagrams"] if rcv == who and ident is not None]
    return lab, all(s == i for s, i in lab)


# 1. Alignment with offset and frequency error
A, B, log = run(12)
ck(A.sync.aligned and B.sync.aligned and A.sync.m["suspend"] == 0 and B.sync.m["suspend"] == 0, "aligns_offset_and_ppm")
act = B.sync.act_rev
ck(act == A.sync.act_rev, "both_agree_activation_revolution")
pe = phase_err(log, act)
ck(len(pe) > 300 and max(abs(x) for x in pe) < 0.5 * R.MOVEMENT_NS, "q_boundary_held_90_degrees_after_A",
   max(abs(x) for x in pe) / R.MOVEMENT_NS)
_A, _B, _ = run(12, jitter_ns=5e4, seed=11)  # low jitter: the fitted frequency is accurate
ck(abs(_B.sync.m["ppm"] - (-80.0)) < 15 and abs(_A.sync.m["ppm"] - 80.0) < 15, "frequency_error_estimated_ppm",
   (_B.sync.m["ppm"], _A.sync.m["ppm"]))
oA = [r for r, o in log["open"]["A"] if o]
oB = [r for r, o in log["open"]["B"] if o]
ck(oA and oB and min(oA) == act and min(oB) == act, "data_plane_opens_at_agreed_revolution")
lab, ok = ident_ok(log, "B")
ck(len(lab) > 300 and ok, "datagram_identity_correct_B")
lab, ok = ident_ok(log, "A")
ck(len(lab) > 300 and ok, "datagram_identity_correct_A")

# 2. Delay longer than a revolution, opposite frequency error, more jitter
A, B, log = run(16, ppm_b=-120.0, delay_ns=35e6, jitter_ns=5e5, asym=2e5, seed=2)
ck(A.sync.aligned and B.sync.aligned, "aligns_with_delay_beyond_one_revolution")
pe = phase_err(log, B.sync.act_rev)
ck(max(abs(x) for x in pe) < 0.5 * R.MOVEMENT_NS, "phase_held_with_long_delay", max(abs(x) for x in pe) / R.MOVEMENT_NS)
for who in ("A", "B"):
    lab, ok = ident_ok(log, who)
    ck(len(lab) > 300 and ok, "identity_correct_with_long_delay")

# 3. Loss of timing records
A, B, log = run(16, loss=0.2, seed=3)
ck(A.sync.aligned and B.sync.aligned and max(abs(x) for x in phase_err(log, B.sync.act_rev)) < 0.5 * R.MOVEMENT_NS,
   "aligns_and_holds_under_20pct_loss")

# 4. A 0.8 ms clock step on B (1.23 movements; with u it is provably inside 2 movements, B-W1-01): warning and
#    correction, no suspension
A, B, log = run(24, steps=((9e9, "B", 0.8e6),), seed=4)
ck(B.sync.m["warn"] + A.sync.m["warn"] >= 1 and B.sync.m["suspend"] == 0 and A.sync.m["suspend"] == 0,
   "warn_band_step_warns_and_corrects", (B.sync.m["warn"], A.sync.m["warn"], B.sync.m["suspend"]))
late_pe = phase_err(log, max(log["boundaries"]["B"]) - 100)
ck(max(abs(x) for x in late_pe) < 0.5 * R.MOVEMENT_NS, "phase_recovers_after_correction",
   max(abs(x) for x in late_pe) / R.MOVEMENT_NS)

# 5. A 3.0 ms clock step on B (beyond 2 movements): suspend fail-closed, realign under a new generation, resume later
A, B, log = run(24, steps=((9e9, "B", 3.0e6),), seed=5)
sus = [e for e in B.sync.m["events"] + A.sync.m["events"] if e["what"] == "suspend"]
ck(len(sus) >= 1 and (B.sync.m["suspend"] >= 1 and A.sync.m["suspend"] >= 1), "three_ms_step_suspends_both")
ck(A.sync.aligned and B.sync.aligned and B.sync.gen >= 2 and A.sync.gen == B.sync.gen, "realigns_new_generation")
ck(B.sync.m["align"] >= 2 and A.sync.m["align"] >= 2, "data_plane_reactivated")
openB = log["open"]["B"]
gap = [r for r, o in openB if not o and r > openB[0][0] + 200]
ck(gap and B.sync.act_rev > max(gap), "resumes_only_at_new_future_activation")
pe = phase_err(log, B.sync.act_rev)
ck(max(abs(x) for x in pe) < 0.5 * R.MOVEMENT_NS, "phase_held_after_realignment")

# 6. Unprovable bound: a stated asymmetry bound wider than the tolerance -> alignment fails closed, data never opens
A, B, log = run(10, asym=4e6, seed=6)
ck(not A.sync.aligned and not B.sync.aligned and B.sync.m["align_fail_unprovable"] >= 1, "unprovable_alignment_fails_closed")
ck(not any(o for _, o in log["open"]["A"] + log["open"]["B"]), "data_never_opens_when_unprovable")

# 7. A datagram delayed beyond the identity tolerance is not given a revolution identity (it is ambiguous). A delay of
#    exactly whole revolutions cannot be told apart by timing; the node then detects the identity conflict and leaves
#    acceptance to the authenticated PQC sequence check (node scenario S1/S3).
A, B, log = run(10, late=(300, 0.5 * R.REVOLUTION_NS), seed=7)
hit = [x for x in log["datagrams"] if x[0] == "B" and x[1] == "A" and x[2] == 300]
ck(hit and hit[0][3] is None, "half_revolution_late_datagram_unlabelled", hit)
ck(B.sync.m.get("identity_ambiguous", 0) >= 1, "ambiguity_counted")
lab, ok = ident_ok(log, "B")
ck(ok, "no_mislabel_within_tolerance")

# 9. A suspension is propagated: a SUSPEND for the current generation suspends the receiver and starts a new one;
#    a SUSPEND for an older generation is ignored
A, B, log = run(8, seed=9)
g = A.sync.gen
A.sync.on_timing(CH.enc(CH.SUSPEND, g - 1), 0.0)
ck(A.sync.aligned and not A.sync.suspended, "stale_suspend_ignored")
A.sync.on_timing(CH.enc(CH.SUSPEND, g), 0.0)
ck(A.sync.suspended and not A.sync.aligned and A.sync.gen == g + 1 and not A.sync.data_open(10 ** 6),
   "peer_suspend_propagates")

# 8. Malformed and replayed TIMING are ignored
s = CH.ChronosSync("B", 0.0, 2e5)
s.on_timing(b"x" * 5, 1.0)
s.on_timing(CH.enc(CH.RESP, 1, b"n" * 8, t1=5, t2=6, t3=7), 10.0)
ck(len(s.est.s) == 0 and {e["what"] for e in s.m["events"]} == {"timing_malformed", "timing_unmatched"},
   "malformed_and_unmatched_ignored")
ck(CH.SIZE == 61 and CH.SIZE <= 96, "timing_record_fits_one_record")
ck(abs(R.QUARTER_NS - 8 * R.MOVEMENT_NS) < 1e-6 and abs(R.REVOLUTION_NS - 32 * R.MOVEMENT_NS) < 1e-6
   and abs(R.WARN_NS - 648508.43) < 0.01 and abs(R.SUSPEND_NS - 1297016.86) < 0.01, "frozen_ring_and_thresholds")

# 10. Node A's ring check of B's report can warn with no innovation of A's own (seen on the wire at 10%/20% loss):
#     it must count the warning, must not steer A's reference, and must not fault
A, B, log = run(8, seed=10)
A.sync.innov.clear()
e = A.sync.est.estimate()
before = list(A.sync.est.s)
rr = 1000
A.sync.peer_ref = (rr, e["theta"] + A.sync.origin + rr * R.REVOLUTION_NS + R.QUARTER_NS + 1.2 * R.MOVEMENT_NS)
w0 = A.sync.m["warn"]
A.sync._check_a()
ck(A.sync.m["warn"] == w0 + 1 and not A.sync.suspended and list(A.sync.est.s) == before,
   "a_check_warn_without_innovation_no_steer")
A.sync.peer_ref = (rr, e["theta"] + A.sync.origin + rr * R.REVOLUTION_NS + R.QUARTER_NS + 2.2 * R.MOVEMENT_NS)
A.sync._check_a()
ck(A.sync.suspended, "a_check_suspend_without_innovation")

# 11. Heavy loss (10% and 20% of TIMING records) runs to the end without a fault and without suspension
for q in (0.10, 0.20):
    A, B, log = run(20, loss=q, seed=11)
    ck(A.sync.aligned and B.sync.aligned and A.sync.m["suspend"] == 0 and B.sync.m["suspend"] == 0,
       "heavy_loss_stays_aligned", "loss %g" % q)

# 12. B-W1-01: suspension is decided on |e| + u, so the true error is provably inside 2 movements while running
M, S = R.MOVEMENT_NS, R.SUSPEND_NS


def fresh_aligned(seed):
    A, B, log = run(8, seed=seed)
    return B.sync


for ef, u, want in ((1.5 * M, 0.75 * M, "suspend"),     # Seat B's example: 1.5 + 0.75 > 2
                    (1.5 * M, 0.5 * M, "suspend"),      # exactly 2.0: suspend
                    (1.5 * M, 0.49 * M, "warn"),        # 1.99: warn only
                    (S - 1.0, 0.0, "warn"),             # just under 2 with no uncertainty
                    (S, 0.0, "suspend"),
                    (-1.5 * M, 0.6 * M, "suspend"),     # negative error, same rule
                    (0.9 * M, 0.3 * M, "none")):        # under 1 movement: neither
    sy = fresh_aligned(12)
    w0, s0 = sy.m["warn"], sy.m["suspend"]
    sy._thresholds(ef, u)
    got = "suspend" if sy.m["suspend"] > s0 else ("warn" if sy.m["warn"] > w0 else "none")
    ck(got == want, "suspend_on_error_plus_uncertainty", "ef %.2f u %.2f got %s" % (ef / M, u / M, got))

# 13. B-W1-02: application delivery only with a proven, fresh identity in established data operation
A, B, log = run(8, seed=13)
sy = B.sync
act = sy.act_rev
ok, why = sy.admit_app(act + 5, act + 4)
ck(ok and why is None, "app_delivered_with_proven_identity")
ok, why = sy.admit_app(None, act + 4)  # delayed envelope: identity outside tolerance
ck(not ok and why == "identity_none", "app_withheld_delayed_envelope")
ok, why = sy.admit_app(act + 4, act + 4)  # conflicting: same revolution again
ck(not ok and why == "identity_conflict", "app_withheld_conflicting_identity")
ok, why = sy.admit_app(act + 2, act + 4)  # conflicting: older revolution
ck(not ok and why == "identity_conflict", "app_withheld_conflicting_identity")
ok, why = sy.admit_app(act - 1, None)  # before the agreed activation revolution
ck(not ok and why == "before_activation", "app_withheld_before_activation")
# a delayed datagram's arrival time really gives no identity (half a revolution late)
t_exp = sy.next_boundary(B.local(8e9))[1]
r_late = sy.peer_rev(t_exp + 0.5 * R.REVOLUTION_NS + 2.9e6)
ck(r_late is None and not sy.admit_app(r_late, act)[0], "app_withheld_delayed_envelope")
# identity window = one corner (+-8 movements): a datagram 7.5 movements late keeps its identity, 8.5 late has none,
# and the window stays under the half-revolution uniqueness limit
step = R.MOVEMENT_NS / 10
lab_ = [sy.peer_rev(t_exp + k * step) for k in range(-320, 640)]
mid = next(i for i in range(320, 960) if lab_[i] is not None and lab_[i - 1] is None)  # a full labelled interval
end = next(i for i in range(mid, 960) if lab_[i] is None)
center = t_exp + ((mid + end - 1) / 2 - 320) * step  # expected arrival of that revolution's datagram
r_in = [sy.peer_rev(center + d * R.MOVEMENT_NS) for d in (-7.5, 7.5)]
r_out = [sy.peer_rev(center + d * R.MOVEMENT_NS) for d in (-8.5, 8.5)]
ck(r_in[0] is not None and r_in[0] == r_in[1] and r_out == [None, None]
   and CH.IDENT_TOL_NS == R.QUARTER_NS and CH.IDENT_TOL_NS < R.REVOLUTION_NS / 2, "identity_window_one_corner",
   (r_in, r_out))
# suspension transition: established -> suspended withholds; realigned (new generation) delivers again
sy.on_timing(CH.enc(CH.SUSPEND, sy.gen), 0.0)
ok, why = sy.admit_app(act + 50, act + 4)
ck(not ok and why == "not_established", "app_withheld_while_suspended")
s0 = CH.ChronosSync("B", 0.0, 2e5)
ok, why = s0.admit_app(3, None)
ck(not ok and why == "not_established", "app_withheld_pre_alignment")
A, B, log = run(30, steps=((12e9, "B", 3.0e6),), seed=13)
sy = B.sync
ck(sy.m["suspend"] >= 1 and sy.aligned and not sy.suspended and sy.admit_app(sy.act_rev + 1, sy.act_rev)[0],
   "app_delivered_after_realignment")

# 14. Samples visibly held up (large round-trip delta) are not used as innovations, as the fit does not use them:
#     scheduling stalls on a loaded host cause no phantom warning or suspension (seen in CI on the GitHub runner)
for sd in (14, 15, 16):
    A, B, log = run(40, queued=(0.25, 2.5e6), seed=sd)
    ck(A.sync.aligned and B.sync.aligned and A.sync.m["warn"] + B.sync.m["warn"] == 0
       and A.sync.m["suspend"] + B.sync.m["suspend"] == 0, "queued_samples_no_phantom_warning",
       (sd, A.sync.m["warn"], B.sync.m["warn"], A.sync.m["suspend"], B.sync.m["suspend"]))
# a real clock step under the same stalls is still caught (it moves the offset, not the delay)
A, B, log = run(30, queued=(0.25, 2.5e6), steps=((12e9, "B", 3.0e6),), seed=14)
ck(A.sync.m["suspend"] >= 1 and B.sync.m["suspend"] >= 1 and A.sync.aligned and B.sync.aligned,
   "step_still_caught_under_stalls")

print(json.dumps({"suite": "chronos", "status": "PASS", "checks": checks, "families": len(families),
                  "family_names": sorted(families)}, indent=2))
