"""Rev-B Genesis transport, candidate R3 (NONCANONICAL, virtual). R3: a Link is constructed only from confirmed O-6
admissions (gtx/o6.py) and its link id is the gate-issued O-6 link id. Single-threaded by contract: one caller drives a
Link; concurrent calls into the same Stream are not supported.

Contract under qualification (Human Gate 2026-12-11: full 512 B per direction):
- One envelope stream per direction. Each stream turns at 1,542 movements/s, 32 movements per revolution
  (48.1875 Hz). One 512 B envelope per revolution per direction, loaded at P01.
- Phases P01..P32. Quarters N(P01-08) E(P09-16) S(P17-24) W(P25-32) carry T1..T4 (128 B each); a transaction is
  emitted when its quarter completes (192.75 Hz). CONVERGE = P01-16, DISCHARGE = P17-32 inside each stream.
- Every movement that carries an envelope is authorized by the gate (gtx/gate.py) before it executes.
  A denied movement does not execute; the clock still turns (idle), and that revolution's envelope is withdrawn.
- Delivery: at a revolution boundary, an envelope is delivered only if all four transactions arrived
  (fail-closed, no partial envelope); at most once and in order per stream (an envelope older than or equal to the
  last delivered revolution is dropped). Latency is one revolution plus any injected delay.
- Nothing is added to the 512 B envelope: the revolution index used for assembly comes from the shared clock.
Impairments (loss per transaction, duplication, delay, restart) are injected into the virtual link for
qualification."""
import collections
import random
from dataclasses import dataclass
from fractions import Fraction

from . import constants as C
from . import envelope as E
from . import o6
from .gate import Decision, Gate, Signer, envelope_hash

TRACE_KEEP = 4096        # bounded diagnostic histories (R2 correction 2): long-running links do not grow memory
DELIVERY_LOG_KEEP = 4096


def phase_info(p: int):
    if not isinstance(p, int) or isinstance(p, bool) or not 1 <= p <= 32:
        raise ValueError("phase must be P01..P32")
    quarter = next(q for q, (lo, hi) in C.QUARTERS.items() if lo <= p <= hi)
    cardinal = next((k for k, v in C.CARDINALS.items() if v == p), None)
    stroke = "CONVERGE" if p <= 16 else "DISCHARGE"
    return quarter, cardinal, stroke, C.TRANSACTION_OF_QUARTER[quarter]


@dataclass(frozen=True)
class Movement:
    index: int          # movement count since start (clock)
    revolution: int
    phase: int          # 1..32
    quarter: str
    cardinal: str | None
    stroke: str
    transaction: str
    env_hash: str | None
    executed: bool      # True = authorized movement carrying the envelope; False = idle
    t: Fraction         # seconds = index / 1542, exact


class Stream:
    """Sender side of one direction."""
    def __init__(self, sid: int, gate: Gate):
        if sid not in C.STREAMS:
            raise ValueError("stream")
        self.sid, self.gate = sid, gate
        self.m = 0
        self.env = self.env_hash = None
        self.parts = None
        self.broken = False
        self.trace = collections.deque(maxlen=TRACE_KEEP)

    @property
    def revolution(self):
        return self.m // C.MOVEMENTS_PER_REVOLUTION

    @property
    def phase(self):
        return self.m % C.MOVEMENTS_PER_REVOLUTION + 1

    def load(self, env: bytes):
        if self.phase != 1:
            raise ValueError("envelope can only be loaded at P01")
        if self.env is not None:
            raise ValueError("envelope already loaded for this revolution")
        self.parts = E.split(env)
        self.env, self.env_hash, self.broken = bytes(env), envelope_hash(env), False

    def _record(self, executed):
        q, c, s, tid = phase_info(self.phase)
        mv = Movement(self.m, self.revolution, self.phase, q, c, s, tid,
                      self.env_hash.hex() if (executed and self.env_hash) else None, executed,
                      Fraction(self.m) / C.MOVEMENT_HZ)
        self.trace.append(mv)
        emitted = None
        if executed and self.phase % 8 == 0:
            emitted = (self.revolution, tid, self.parts[tid])
        self.m += 1
        if self.phase == 1:  # revolution complete
            self.env = self.env_hash = self.parts = None
            self.broken = False
        return mv, emitted

    def move(self, req):
        """Authorize, then execute the current movement. A denial changes nothing."""
        if self.env is None or self.broken:
            return Decision(False, "NO_ENVELOPE"), None, None
        d = self.gate.decide(self.revolution, self.phase, self.env_hash, req)
        if not d.allowed:  # a malformed request may lack fields: record what is there, never raise
            self.gate.audit.append((self.revolution, self.phase, getattr(req, "nonce", None), False, d.reason))
            return d, None, None
        self.gate.commit(req)
        self.gate.audit.append((self.revolution, self.phase, req.nonce, True, "ALLOW"))
        mv, emitted = self._record(True)
        return d, mv, emitted

    def idle(self):
        """The clock turns without an authorized movement: this revolution's envelope is withdrawn."""
        if self.env is not None:
            self.broken = True
        mv, _ = self._record(False)
        return mv

    def restart(self):
        """Transport restart: the loaded envelope is dropped; the clock keeps turning."""
        if self.env is not None:
            self.broken = True


class Receiver:
    """Receiver side of one direction: assembles T1..T4 per revolution; in-order, at-most-once, fail-closed."""
    def __init__(self):
        self.buf = {}           # sent revolution -> {tid: bytes}
        self.due = {}           # sent revolution -> delivery revolution
        self.last = -1
        self.stats = {"delivered": 0, "incomplete": 0, "duplicate_or_late": 0, "restart_dropped": 0}

    def arrive(self, sent_rev, tid, part, deliver_rev):
        if part is None:
            return
        b = self.buf.setdefault(sent_rev, {})
        b.setdefault(tid, part)  # first copy wins; a duplicate transaction is ignored
        self.due[sent_rev] = max(self.due.get(sent_rev, deliver_rev), deliver_rev)

    def take(self, rev):
        out = []
        for r in sorted(k for k, v in self.due.items() if v <= rev):
            parts = self.buf.pop(r, {})
            del self.due[r]
            if r <= self.last:
                self.stats["duplicate_or_late"] += 1
                continue
            if len(parts) != C.TRANSACTIONS:
                self.stats["incomplete"] += 1
                continue
            self.last = r
            self.stats["delivered"] += 1
            out.append(E.join(parts))
        return out

    def restart(self):
        self.stats["restart_dropped"] += len(self.buf)
        self.buf.clear()
        self.due.clear()


class Channel:
    """Injected link behaviour per transaction."""
    def __init__(self, rng, txn_loss=0.0, dup=0.0, max_delay=0):
        self.rng, self.txn_loss, self.dup, self.max_delay = rng, txn_loss, dup, max_delay
        self.delay_of = {}
        self.stats = {"txn_sent": 0, "txn_lost": 0, "txn_dup": 0}

    def carry(self, rx: Receiver, sent_rev, tid, part):
        self.stats["txn_sent"] += 1
        if sent_rev not in self.delay_of and len(self.delay_of) > 8:  # only the current revolution is needed; holds <= 9
            self.delay_of = {r: v for r, v in self.delay_of.items() if r >= sent_rev}
        d = self.delay_of.setdefault(sent_rev, self.rng.randint(0, self.max_delay) if self.max_delay else 0)
        if self.rng.random() < self.txn_loss:
            self.stats["txn_lost"] += 1
            return
        rx.arrive(sent_rev, tid, part, sent_rev + 1 + d)
        if self.rng.random() < self.dup:
            self.stats["txn_dup"] += 1
            rx.arrive(sent_rev, tid, part, sent_rev + 1 + d)


class Link:
    """Duplex Genesis link: two clock-locked streams (A->B on STREAM_AB, B->A on STREAM_BA).
    Endpoints provide tick() -> (identity, payload, turnover) | None and receive(identity, payload, turnover).
    step() runs one revolution (32 movements). clock (optional) gets .slot = revolution.
    keys: REQUIRED provisioned per-stream gate keys {STREAM_AB: bytes, STREAM_BA: bytes}, each >= 32 bytes
    (B-GTX-R1-01: R1 silently made predictable keys from the simulation seed when none were given; R2 refuses).
    link_id: REQUIRED provisioned 48-byte link identity, bound into every gate tag and checked by the gate (IDENTITY).
    R1 defaulted it to a fixed placeholder, which made every unnamed link look the same; R2 refuses.
    seed drives only the simulated channel (loss, duplication, delay), never key material or identity.
    admissions, now: REQUIRED (R3). ((Admission, TrustStore) for end A, (Admission, TrustStore) for end B) and the
    current UTC time in seconds; confirmed by gtx/o6.require before anything else is built (fail closed)."""
    def __init__(self, a, b, clock=None, seed=1, keys=None, link_id=None, admissions=None, now=None, **chan):
        if not isinstance(keys, dict) or set(keys) != set(C.STREAMS):
            raise ValueError("Link requires provisioned keys for exactly both streams (no default keys)")
        for s in C.STREAMS:
            if not isinstance(keys[s], bytes) or len(keys[s]) < 32:
                raise ValueError("Link key for stream %d must be bytes, >= 32 bytes" % s)
        if not isinstance(link_id, bytes) or len(link_id) != 48:
            raise ValueError("Link requires a provisioned 48-byte link id (no default id)")
        self.o6_binding = o6.require(link_id, admissions, now)  # R3: no Link object without confirmed O-6 admission
        rng = random.Random(seed)
        self.a, self.b, self.clock = a, b, clock
        self.link_id = link_id
        self.tx = {s: Stream(s, Gate(link_id, keys[s], s)) for s in C.STREAMS}
        self.signers = {s: Signer(keys[s], link_id, s) for s in C.STREAMS}
        self.rx = {s: Receiver() for s in C.STREAMS}
        ab = {k[3:]: v for k, v in chan.items() if k.startswith("ab_")}
        ba = {k[3:]: v for k, v in chan.items() if k.startswith("ba_")}
        common = {k: v for k, v in chan.items() if not k.startswith(("ab_", "ba_"))}
        self.restarts = common.pop("restarts", {})  # {stream: set(movement indexes)}
        self.ch = {C.STREAM_AB: Channel(rng, **{**common, **ab}), C.STREAM_BA: Channel(rng, **{**common, **ba})}
        self.src = {C.STREAM_AB: a, C.STREAM_BA: b}
        self.dst = {C.STREAM_AB: b, C.STREAM_BA: a}
        self.rev = 0
        self.loaded = {s: 0 for s in C.STREAMS}
        self.denied = {s: 0 for s in C.STREAMS}
        self.delivery_log = {s: collections.deque(maxlen=DELIVERY_LOG_KEEP) for s in C.STREAMS}  # recent deliveries
        self.tamper = None  # optional fn(stream, req) -> req, for gate tests on a live link

    def step(self):
        r = self.rev
        if self.clock is not None:
            self.clock.slot = r
        for s in C.STREAMS:  # deliveries due at this revolution boundary
            for env in self.rx[s].take(r):
                self.delivery_log[s].append(r)
                self.dst[s].receive(*E.unpack(env))
        for s in C.STREAMS:
            out = self.src[s].tick()
            if out is not None:
                self.tx[s].load(E.pack(*out))
                self.loaded[s] += 1
        for _ in range(C.MOVEMENTS_PER_REVOLUTION):
            for s in C.STREAMS:
                st = self.tx[s]
                if st.m in self.restarts.get(s, ()):
                    st.restart()
                    self.rx[s].restart()
                if st.env is not None and not st.broken:
                    req = self.signers[s].sign(st.revolution, st.phase, st.env_hash)
                    if self.tamper:
                        req = self.tamper(s, req)
                    d, mv, emitted = st.move(req)
                    if not d.allowed:
                        self.denied[s] += 1
                        st.idle()
                    elif emitted:
                        self.ch[s].carry(self.rx[s], *emitted)
                else:
                    st.idle()
        assert self.tx[C.STREAM_AB].m == self.tx[C.STREAM_BA].m == (r + 1) * 32
        self.rev += 1
        if self.clock is not None:
            self.clock.slot = self.rev

    def run(self, n=None, until=None, limit=200000):
        k = 0
        while True:
            if n is not None and k >= n:
                return
            if until is not None and until():
                return
            if k >= limit:
                raise RuntimeError("transport run limit reached")
            self.step()
            k += 1
