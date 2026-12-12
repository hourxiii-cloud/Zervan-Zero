"""Chronos inter-node sync for wire test W1 (converged design, Seat B full concurrence; Human Gate rulings).

Two nodes, each with its own Chronos ring on its own clock. Node A runs the I phase and never steers its ring. Node B
runs the Q phase: its revolution r boundary is held exactly one quarter turn (8 movements, the 90-degree I/Q reference)
after A's revolution r boundary, in A's numbering. Nothing is added to the 512-byte Genesis envelope: timing travels
in TIMING records inside the established PQC session (R9), so it inherits AEAD authentication, replay protection and the
O-6 link binding.

TIMING data (61 bytes): u8 kind | u32 generation | 8 nonce | u64 t1 | u64 t2 | u64 t3 | u64 ref_rev | u64 ref_time |
u64 act_rev. Times are nanoseconds of the sender's local clock.
  REQ     t1 = send time                          RESP    echoes t1, nonce; t2 = arrival, t3 = send time,
                                                          ref_rev/ref_time = one of the sender's ring boundaries
  CONFIRM B proposes activation revolution act_rev (A numbering) with its ring reference
  ACK     A confirms the same generation and act_rev SUSPEND  the sender suspended; the peer suspends and realigns

Estimation (four-timestamp exchange): theta = ((t2 - t1) + (t3 - t4)) / 2 (peer clock minus mine), delta =
(t4 - t1) - (t3 - t2). Of the last 48 samples the least-queued half (lowest delta) is fitted as a line: offset and
frequency (ppm) together. Uncertainty u = asymmetry_bound / 2 + 2 x the standard error of the fitted offset. The
asymmetry bound is a stated W1 assumption (four timestamps cannot measure one-way delay). Alignment is proposed and
accepted only while u is below half a movement (ALIGN_TOL_NS); otherwise it fails closed and keeps measuring. Once
aligned, u reaching two movements suspends (the bound can no longer be proven).

Phase error e: each new sample's offset against the fitted prediction (its innovation); the median of the last K
innovations is the filtered phase error of the Q ring against the reference (A boundary + 90 degrees). Node A also
checks B's reported ring position directly.
|e| >= 1 movement: warning, correction applied. |e| >= 2 movements, or the bound cannot be proven: suspend fail-closed
(data plane closed), tell the peer, and realign under a new generation; data resumes only at a newly agreed future
revolution. Revolutions are never relabeled and a delayed envelope never acquires a new revolution identity: a
datagram's revolution is computed from its arrival time, the estimated one-way delay and the agreed ring, and the
transport delivers each revolution at most once and in order."""
import collections
import os
import statistics
import struct

from . import ring as R

REQ, RESP, CONFIRM, ACK, SUSPEND = 1, 2, 3, 4, 5
FMT = ">BI8sQQQQQQ"
SIZE = struct.calcsize(FMT)  # 61
K = 5
WINDOW = 48
MIN_SAMPLES = 16
PROBE_ALIGN, PROBE_STEADY, CONFIRM_EVERY = 2, 8, 8
ACT_LEAD = 16  # activation boundary: this many revolutions after the proposal
ALIGN_TOL_NS = 0.5 * R.MOVEMENT_NS  # alignment is proposed/accepted only when u is below half a movement
IDENT_TOL_NS = R.QUARTER_NS  # +-8 movements (one corner): under the half-revolution uniqueness limit with a quarter-turn margin


def enc(kind, gen, nonce=bytes(8), t1=0, t2=0, t3=0, ref_rev=0, ref_time=0, act_rev=0):
    return struct.pack(FMT, kind, gen, nonce, int(t1), int(t2), int(t3), int(ref_rev), int(ref_time), int(act_rev))


def dec(b):
    if len(b) != SIZE:
        raise ValueError("TIMING size")
    k, g, n, t1, t2, t3, rr, rt, ar = struct.unpack(FMT, b)
    if k not in (REQ, RESP, CONFIRM, ACK, SUSPEND):
        raise ValueError("TIMING kind")
    return {"kind": k, "gen": g, "nonce": n, "t1": t1, "t2": t2, "t3": t3, "ref_rev": rr, "ref_time": rt, "act_rev": ar}


class Estimator:
    """theta(t) = peer_clock - my_clock, from four-timestamp samples.

    Of the last WINDOW (48) samples, the lower half by delta (the least-queued) is kept; theta is fitted as a straight line
    over that set (offset and frequency together, least squares) and read at the newest sample time. Uncertainty u =
    asymmetry_bound / 2 + 2 x the standard error of the fitted theta at that time."""

    def __init__(self, asym_bound_ns):
        self.asym = float(asym_bound_ns)
        self.s = collections.deque(maxlen=WINDOW)  # (t_mine, theta, delta)

    def add(self, t1, t2, t3, t4):
        theta = ((t2 - t1) + (t3 - t4)) / 2.0
        delta = (t4 - t1) - (t3 - t2)
        if delta < 0:
            return None  # impossible under causality: refuse the sample
        self.s.append((float(t4), theta, float(delta)))
        return theta, delta

    def chosen(self):
        q = sorted(self.s, key=lambda x: x[2])
        return sorted(q[:max(4, len(q) // 2)])

    def ready(self):
        return len(self.s) >= MIN_SAMPLES

    def predict(self, t):
        """Reference prediction of theta at time t, fitted on the samples before the newest K (so a step in the newest
        samples cannot pull the reference toward itself). None until there are MIN_SAMPLES older samples."""
        if len(self.s) < MIN_SAMPLES + K:
            return None
        older = list(self.s)[:-K]
        q = sorted(sorted(older, key=lambda x: x[2])[:max(4, len(older) // 2)])
        ts, th = [x[0] for x in q], [x[1] for x in q]
        mt, mth = statistics.fmean(ts), statistics.fmean(th)
        sxx = sum((x - mt) ** 2 for x in ts)
        f = sum((x - mt) * (y - mth) for x, y in zip(ts, th)) / sxx if sxx > 0 else 0.0
        return mth + f * (t - mt)

    def delta_cut(self):
        """Largest round-trip delta of the least-queued half of the older samples (the set the reference fit uses).
        A newer sample above it was visibly queued or delayed in scheduling, so the fit would not use it either."""
        older = list(self.s)[:-K]
        q = sorted(older, key=lambda x: x[2])[:max(4, len(older) // 2)]
        return q[-1][2] if q else float("inf")

    def shift_history(self, m, keep_newest=3):
        """Phase-only correction after a warning: every sample except the newest few (which already show the new
        offset) is moved by m, so the fit takes the new offset at once while keeping its frequency estimate."""
        items = list(self.s)
        n = len(items) - keep_newest
        self.s.clear()
        self.s.extend([(t, th + m, d) for (t, th, d) in items[:n]] + items[n:])

    def estimate(self):
        q = self.chosen()
        n = len(q)
        ts, th = [x[0] for x in q], [x[1] for x in q]
        t_ref = self.s[-1][0]
        mt, mth = statistics.fmean(ts), statistics.fmean(th)
        sxx = sum((t - mt) ** 2 for t in ts)
        f = sum((t - mt) * (y - mth) for t, y in zip(ts, th)) / sxx if sxx > 0 else 0.0
        theta = mth + f * (t_ref - mt)
        if n > 2 and sxx > 0:
            sd = (sum((y - (mth + f * (t - mt))) ** 2 for t, y in zip(ts, th)) / (n - 2)) ** 0.5
            se = sd * (1.0 / n + (t_ref - mt) ** 2 / sxx) ** 0.5
        else:
            se = float("inf")
        one_way = statistics.median(x[2] for x in q) / 2.0
        return {"theta": theta, "t_ref": t_ref, "f": f, "one_way": one_way, "u": self.asym / 2.0 + 2.0 * se}

    def reset(self):
        self.s.clear()


class ChronosSync:
    def __init__(self, role, now_ns, asym_bound_ns):
        if role not in ("A", "B"):
            raise ValueError("role")
        self.role = role
        self.est = Estimator(asym_bound_ns)
        self.origin = float(now_ns)  # A: revolution 0 boundary; B: free-running ring until aligned
        self.gen = 1
        self.aligned = False
        self.suspended = False
        self.act_rev = None
        self.map = None  # B: committed (theta, f, t_ref, a0) defining the Q schedule
        self.peer_a0 = None  # B: A's ring origin in A-local time
        self.peer_ref = None  # A: latest B ring reference (ref_rev, ref_time in B-local)
        self.out = []  # builders for TIMING records to send
        self.pending = {}  # nonce -> t1
        self.last_probe = None
        self.last_confirm = None
        self.proposed = None
        self.innov = collections.deque(maxlen=K)  # newest samples' theta minus the fit's prediction
        self.m = {"warn": 0, "suspend": 0, "align": 0, "align_fail_unprovable": 0, "max_abs_e_ns": 0.0,
                  "last_e_ns": None, "u_ns": None, "ppm": None, "one_way_ns": None, "events": []}

    # ---------- the ring ----------
    def _b_target(self, r, mp):
        theta, f, t_ref, a0 = mp
        t_a = a0 + r * R.REVOLUTION_NS + R.QUARTER_NS  # A boundary + 90 degrees, A-local
        return (t_a - theta + f * t_ref) / (1.0 + f)    # mapped into B-local

    def boundary(self, r):
        if self.role == "B" and self.map is not None:
            return self._b_target(r, self.map)
        return self.origin + r * R.REVOLUTION_NS

    def next_boundary(self, now):
        if self.role == "B" and self.map is not None:
            theta, f, t_ref, a0 = self.map
            approx = int((now * (1 + f) + theta - f * t_ref - a0 - R.QUARTER_NS) // R.REVOLUTION_NS)
            r = max(approx - 1, 0)
            while self.boundary(r) <= now:
                r += 1
            return r, self.boundary(r)
        r = max(int((now - self.origin) // R.REVOLUTION_NS) + 1, 0)
        return r, self.boundary(r)

    def data_open(self, rev):
        return self.aligned and not self.suspended and self.act_rev is not None and rev >= self.act_rev

    # ---------- revolution identity of a received datagram ----------
    def peer_rev(self, arrival):
        """The peer revolution a datagram was sent in, from its arrival time. None until aligned, and None when the
        arrival is more than IDENT_TOL_NS from where revolution r's datagram is expected: such a datagram is ambiguous
        and is dropped, so a delayed envelope never acquires a later revolution's identity."""
        if not self.aligned or self.suspended:
            return None
        e = self.est.estimate()
        if self.role == "A":  # B sends at A boundary r + 90 degrees
            x = (arrival - e["one_way"] - R.QUARTER_NS - self.origin) / R.REVOLUTION_NS
        else:
            theta, f, t_ref, a0 = self.map  # A sends at its boundary r (A-local), arrival in B-local
            sent_a = arrival * (1 + f) + theta - f * t_ref - e["one_way"] * (1 + f)
            x = (sent_a - a0) / R.REVOLUTION_NS
        r = int(round(x))
        if abs(x - r) * R.REVOLUTION_NS > IDENT_TOL_NS:
            self.m.setdefault("identity_ambiguous", 0)
            self.m["identity_ambiguous"] = self.m["identity_ambiguous"] + 1
            return None
        return r

    def admit_app(self, r, last_rev):
        """Application delivery rule for one received datagram (B-W1-02). Application data is delivered only in
        established data operation (aligned, not suspended), with a proven revolution identity r that is newer than
        the last accepted one and at or after the agreed activation revolution. Everything else is withheld; the
        envelope still goes to the session so the handshake carousel, rekey and TIMING keep working for recovery."""
        if not self.aligned or self.suspended:
            return False, "not_established"
        if r is None:
            return False, "identity_none"
        if last_rev is not None and r <= last_rev:
            return False, "identity_conflict"
        if not self.data_open(r):
            return False, "before_activation"
        return True, None

    # ---------- per revolution ----------
    def on_boundary(self, rev, now):
        """TIMING builders to queue this revolution. Each builder is called as builder(now_ns) at the moment its record
        is sealed (one record per envelope), so every timestamp is taken when it actually goes on the wire."""
        builders, self.out = self.out, []
        every = PROBE_STEADY if (self.aligned and not self.suspended) else PROBE_ALIGN
        if self.last_probe is None or rev - self.last_probe >= every:
            self.last_probe = rev
            nonce = os.urandom(8)
            gen = self.gen

            def req(t):
                t1 = int(t)
                self.pending[nonce] = t1
                return enc(REQ, gen, nonce, t1=t1)
            builders.append(req)
        if self.role == "B" and not self.aligned and self.est.ready() and self.peer_a0 is not None:
            if self.last_confirm is None or rev - self.last_confirm >= CONFIRM_EVERY:
                b = self._propose(now)
                if b is not None:
                    self.last_confirm = rev
                    builders.append(b)
        return builders

    def _propose(self, now):
        e = self.est.estimate()
        self.m["u_ns"] = e["u"]
        if e["u"] >= ALIGN_TOL_NS:
            self.m["align_fail_unprovable"] += 1
            self._event("align_refused_unprovable", u_ns=e["u"])
            return None
        self.map = (e["theta"], e["f"], e["t_ref"], self.peer_a0)
        a_now = now * (1 + e["f"]) + e["theta"] - e["f"] * e["t_ref"]
        r_now = int((a_now - self.peer_a0) // R.REVOLUTION_NS)
        if self.proposed is None or self.proposed[0] != self.gen:
            self.proposed = (self.gen, r_now + ACT_LEAD)
        gen, act = self.proposed
        if act <= r_now + 2:
            self.proposed = (gen, r_now + ACT_LEAD)
            act = self.proposed[1]
        ref = act

        def confirm(t):
            return enc(CONFIRM, gen, ref_rev=ref, ref_time=self.boundary(ref), act_rev=act)
        return confirm

    # ---------- receive ----------
    def on_timing(self, data, arrival):
        try:
            m = dec(data)
        except ValueError:
            self._event("timing_malformed")
            return
        k = m["kind"]
        if k == REQ:
            gen, nonce, t1, t2 = m["gen"], m["nonce"], m["t1"], arrival

            def resp(t):
                t3 = int(t)
                rr, rt = self.next_boundary(t3)
                return enc(RESP, gen, nonce, t1=t1, t2=t2, t3=t3, ref_rev=rr, ref_time=rt)
            self.out.append(resp)
        elif k == RESP:
            t1 = self.pending.pop(m["nonce"], None)
            if t1 is None or t1 != m["t1"]:
                self._event("timing_unmatched")
                return
            pred = self.est.predict(arrival)
            got = self.est.add(t1, m["t2"], m["t3"], arrival)
            if got is None:
                return
            if pred is not None and self.aligned and not self.suspended and got[1] <= self.est.delta_cut():
                self.innov.append(got[0] - pred)  # innovations only from samples as clean as those in the fit
            if self.role == "B":
                if m["gen"] == self.gen and not self.aligned:
                    self.peer_a0 = m["ref_time"] - m["ref_rev"] * R.REVOLUTION_NS  # A never steers: exact ring
                self._track()
            else:
                self.peer_ref = (m["ref_rev"], m["ref_time"])
                self._check_a()
        elif k == CONFIRM and self.role == "A":
            if m["gen"] < self.gen:
                return
            if m["gen"] > self.gen:
                self._new_gen(m["gen"])
            self.peer_ref = (m["ref_rev"], m["ref_time"])
            if not self.est.ready():
                return
            e = self.est.estimate()
            self.m["u_ns"] = e["u"]
            if e["u"] >= ALIGN_TOL_NS:
                self.m["align_fail_unprovable"] += 1
                self._event("align_refused_unprovable", u_ns=e["u"])
                return
            err = self._a_error(e)
            if abs(err) >= R.WARN_NS:
                self._event("confirm_refused_phase", e_ns=err)
                return
            self.aligned, self.suspended, self.act_rev = True, False, m["act_rev"]
            gen, act = m["gen"], m["act_rev"]
            self.out.append(lambda t: enc(ACK, gen, act_rev=act))
            self._aligned_event(err)
        elif k == ACK and self.role == "B":
            if self.proposed and m["gen"] == self.gen and m["act_rev"] == self.proposed[1] and not self.aligned:
                self.aligned, self.suspended, self.act_rev = True, False, m["act_rev"]
                self._aligned_event(0.0)
        elif k == SUSPEND:
            if m["gen"] == self.gen and not self.suspended and self.aligned:
                self._suspend("peer_suspended", notify=False)

    # ---------- B: tracking and thresholds ----------
    def _track(self):
        if self.map is None or not self.est.ready():
            return
        e = self.est.estimate()
        self.m["u_ns"], self.m["ppm"], self.m["one_way_ns"] = e["u"], e["f"] * 1e6, e["one_way"]
        new = (e["theta"], e["f"], e["t_ref"], self.map[3])
        if not self.aligned:
            self.map = new
            return
        # theta = A - B: a sample below the fit means B's clock moved ahead, so B's ring is early by that much
        self._thresholds(self._innov_err(sign=1.0), e["u"])
        if not self.suspended:
            e = self.est.estimate()  # after a warning the estimator was re-anchored: use the new regime
            self.map = (e["theta"], e["f"], e["t_ref"], self.map[3])  # continuous reconciliation

    def _a_error(self, e):
        rr, rt = self.peer_ref
        t_a = rt - e["theta"]  # B-local -> A-local (theta = B - A)
        return R.wrap(t_a - (self.origin + rr * R.REVOLUTION_NS) - R.QUARTER_NS)

    def _check_a(self):
        if not self.aligned or self.suspended or self.peer_ref is None or not self.est.ready():
            return
        e = self.est.estimate()
        self.m["u_ns"], self.m["ppm"], self.m["one_way_ns"] = e["u"], e["f"] * 1e6, e["one_way"]
        err = self._innov_err(sign=-1.0)  # theta = B - A: a sample above the fit means B's ring moved early
        a_err = self._a_error(e)  # B's reported ring against A + 90 degrees (catches B schedule faults too)
        self._thresholds(err if abs(err) >= abs(a_err) else a_err, e["u"])

    def _innov_err(self, sign):
        if len(self.innov) < 3:
            return 0.0
        return sign * statistics.median(self.innov)

    def _thresholds(self, ef, u):
        if not self.aligned or self.suspended:
            return
        self.m["last_e_ns"] = ef
        self.m["max_abs_e_ns"] = max(self.m["max_abs_e_ns"], abs(ef))
        if u >= R.SUSPEND_NS:
            self._suspend("bound_unprovable", u_ns=u)
        elif abs(ef) + u >= R.SUSPEND_NS:  # the true error may be |ef| + u: suspend unless provably inside 2 movements
            self._suspend("phase_error", e_ns=ef, u_ns=u)
        elif abs(ef) >= R.WARN_NS:
            self.m["warn"] += 1
            self._event("warn_correct", e_ns=ef)
            if len(self.innov) >= 3:  # correction from this node's own measured innovations only
                self.est.shift_history(statistics.median(self.innov))  # applied to the reference fit
            # else the warning came from the peer's reported ring (node A's check of B): A never steers and has no
            # measured innovation to apply; the warning is counted and B's own innovation corrects B
            self.innov.clear()

    def _suspend(self, why, notify=True, **kw):
        self.suspended = True
        self.m["suspend"] += 1
        self._event("suspend", why=why, **kw)
        gen = self.gen
        if notify:
            self.out.append(lambda t: enc(SUSPEND, gen))
        self._new_gen(self.gen + 1)

    def _new_gen(self, g):
        self.gen = g
        self.aligned, self.act_rev, self.proposed, self.last_confirm = False, None, None, None
        self.suspended = True
        self.est.reset()
        self.innov.clear()
        self.pending.clear()
        if self.role == "B":
            self.peer_a0 = None  # keep self.map: the ring keeps turning on the last committed schedule

    def _aligned_event(self, err):
        self.m["align"] += 1
        self.suspended = False
        self._event("aligned", gen=self.gen, act_rev=self.act_rev, e_ns=err)

    def _event(self, what, **kw):
        self.m["events"].append({"what": what, **kw})
        if len(self.m["events"]) > 200:
            del self.m["events"][:100]
