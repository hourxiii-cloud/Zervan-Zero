"""Session engine: handshake (R3 A1.1 + R3.4 F8-A), envelopes (A1.3 + R3.1 C1), nonce/replay (A1.4),
Bouncer state machine (A1.5 + R3.1 C4), rekey (R3.1 C2/C3), readiness recovery (R3.2 D1/D2),
fragment loss recovery by carousel (R3.3) with monotonic deadlines (R3.4 F8-B).
One envelope opportunity per tick (slot) per direction."""
from . import constants as C
from . import handshake as H
from .authority import PERMIT, VALID, REVOKED, EXPIRED, scope_ops, scope_bytes
from .crypto import (CryptoFailure, Secret, aead_open, aead_seal, ct_equal, dsa_sign, dsa_verify,
                     kem_decaps, kem_encaps, kem_generate, kid_of, random_bytes, sha384)
from .custody import TrustError
from .enc import Reader, ParseError, u8, u16, u32, u64

DIR_I2R, DIR_R2I = 0x01, 0x02
SEQ_MASK = (1 << 63) - 1


class Clock:
    def __init__(self, base_ms=1_765_000_000_000):
        self.slot = 0
        self.base_ms = base_ms

    def now(self):
        return self.slot * C.SLOT_SECONDS

    def now_ms(self):
        return self.base_ms + int(self.now() * 1000)


# ---------------- fragments (R3.3 E1) ----------------
def ctl_fragments(msg_type: int, hs_id: bytes, wire: bytes):
    n = (len(wire) + C.CTL_CHUNK - 1) // C.CTL_CHUNK
    if len(wire) > C.MAX_MSG or n > C.MAX_FRAGS:
        raise H.HandshakeError("message too large")
    out = []
    for i in range(n):
        ch = wire[i * C.CTL_CHUNK:(i + 1) * C.CTL_CHUNK]
        p = u8(C.CTL_TYPE) + u8(msg_type) + hs_id + u16(i) + u16(n) + u16(len(ch)) + ch
        out.append(p + b"\x00" * (C.PAYLOAD - len(p)))
    return out


def parse_ctl(payload: bytes):
    r = Reader(payload)
    if r.u8() != C.CTL_TYPE:
        raise H.HandshakeError("ctl_type")
    mt = r.u8()
    hs_id = r.take(C.HS_ID)
    idx, cnt, ln = r.u16(), r.u16(), r.u16()
    if not 1 <= ln <= C.CTL_CHUNK:
        raise H.HandshakeError("chunk_len")
    ch = r.take(ln)
    if any(r.take(C.CTL_CHUNK - ln)):
        raise H.HandshakeError("nonzero padding")
    return mt, hs_id, idx, cnt, ch


def in_fragments(msg_type: int, epoch: int, wire: bytes):
    n = (len(wire) + C.FRAG_CHUNK_IN - 1) // C.FRAG_CHUNK_IN
    if len(wire) > C.MAX_MSG or n > C.MAX_FRAGS:
        raise H.HandshakeError("message too large")
    return [u8(msg_type) + u32(epoch) + u16(i) + u16(n) + wire[i * C.FRAG_CHUNK_IN:(i + 1) * C.FRAG_CHUNK_IN]
            for i in range(n)]


class Reassembler:
    """R3.3 E3: first copy wins; conflicting copies discarded and counted; complete keys discard everything."""

    def __init__(self, max_partial=None):
        self.parts = {}
        self.complete = set()
        self.conflicts = 0
        self.discarded = 0
        self.max_partial = max_partial

    def add(self, key, idx, cnt, chunk):
        if key in self.complete:
            self.discarded += 1
            return None
        if cnt == 0 or cnt > C.MAX_FRAGS or idx >= cnt:
            self.discarded += 1
            return None
        st = self.parts.get(key)
        if st is None:
            if self.max_partial is not None and len(self.parts) >= self.max_partial:
                self.parts.pop(next(iter(self.parts)))
            st = self.parts[key] = {"cnt": cnt, "chunks": {}}
        if st["cnt"] != cnt:
            self.conflicts += 1
            return None
        if idx in st["chunks"]:
            if st["chunks"][idx] != chunk:
                self.conflicts += 1
            else:
                self.discarded += 1
            return None
        st["chunks"][idx] = chunk
        if sum(len(c) for c in st["chunks"].values()) > C.MAX_MSG:
            raise H.HandshakeError("message too large")
        if len(st["chunks"]) == cnt:
            del self.parts[key]
            self.complete.add(key)
            return b"".join(st["chunks"][i] for i in range(cnt))
        return None

    def forget(self, pred):
        self.parts = {k: v for k, v in self.parts.items() if not pred(k)}
        self.complete = {k for k in self.complete if not pred(k)}


class Carousel:
    """R3.3 E2 + R3.4 F8-B: cycles items; deadline set once at first transmission; never extended."""

    def __init__(self, kind, items, timeout):
        self.kind, self.items, self.timeout = kind, list(items), timeout
        self.i = 0
        self.start = None
        self.deadline = None
        self.sent = 0

    def next(self, now):
        if self.start is None:
            self.start = now
            self.deadline = now + self.timeout
        it = self.items[self.i]
        self.i = (self.i + 1) % len(self.items)
        self.sent += 1
        return it

    def expired(self, now):
        return self.deadline is not None and now > self.deadline


# ---------------- directional epoch state ----------------
class SendState:
    def __init__(self, epoch, key: Secret, pfx: Secret, started):
        self.epoch, self.key, self.pfx, self.seq, self.started = epoch, key, pfx, 0, started


class RecvState:
    def __init__(self, epoch, key: Secret, pfx: Secret):
        self.epoch, self.key, self.pfx = epoch, key, pfx
        self.highest = -1
        self.bitmap = 0

    def check(self, seq):
        if seq > self.highest:
            return True
        d = self.highest - seq
        if d >= C.REPLAY_WINDOW:
            return False
        return not (self.bitmap >> d) & 1

    def mark(self, seq):
        if seq > self.highest:
            shift = seq - self.highest
            self.bitmap = ((self.bitmap << shift) | 1) & ((1 << C.REPLAY_WINDOW) - 1) if self.highest >= 0 else 1
            self.highest = seq
        else:
            self.bitmap |= 1 << (self.highest - seq)


ERRORS = (H.HandshakeError, CryptoFailure, ParseError, ValueError)


class Endpoint:
    def __init__(self, name, role, sk, pk, ink, bouncer, clock, peer_kid=None, auth_ref=b"", ops=(),
                 profile="E", custody=None, link_id=None):
        if role not in ("I", "R"):
            raise ValueError("role")
        if custody is None:
            raise ValueError("O-6: an endpoint needs a trust store (no link without a gate-issued certificate)")
        if role == "I" and (link_id is None or len(link_id) != 48):
            raise ValueError("O-6: an initiator needs the 48-byte link id it is opening")
        if profile != "E":
            raise ValueError("Profile I is disabled in code (I-1..I-5 not met)")
        self.name, self.role, self.sk, self.pk = name, role, sk, pk
        self.kid = kid_of(pk)
        self.ink, self.bouncer, self.clock = ink, bouncer, clock
        self.custody, self.link_id = custody, link_id
        self.o6_bind = None  # the O-6 link binding this session was established under
        self.timing_q = []  # R9: queued TIMING record builders (called at seal time, so timestamps are current)
        self.timing_in = []  # R9: received TIMING data, in order
        self.on_timing = None  # R9: optional callback(data) run as each TIMING record is received
        self.peer_kid = peer_kid
        self.auth_ref, self.scope = auth_ref, None
        self.ops = set(ops)
        self.state = "PRE"
        self.reason = None
        self.events, self.delivered, self.metrics = [], [], {}
        self.ctl_car = None
        self.reasm = Reassembler(max_partial=C.MAX_PARTIAL_M1)
        self.rk_reasm = Reassembler()
        self.app_q, self.rec_q = [], []
        self.ack_q = 0
        self.sent_count = 0
        self.fail_run = 0
        self.fail_total = 0
        self.ctl_dropped_in_session = 0
        self.seen_m1 = {}
        self.dead_hs = {}  # hs_id -> time; fragments of an aborted handshake are discarded (replay-cache window)
        self.hs_attempts = []
        self.hs = {}
        self.hs_deadline = None
        self.sid = None
        self.kid_i = self.kid_r = None
        self.ahash = None
        self.send = None
        self.recv = {}
        self.epoch_keys = {}
        self.rk = None
        self.rk_car = None
        self.rk_toggle = False
        self.rk_held = None
        self.rk_fails = 0
        self.rk_abandoned_epoch = None
        self.rk_retry_after = 0.0
        self.beacon = None
        self.drain = None
        self.next_poll_t = None
        self.next_poll_n = None
        self.suspend_t = None
        self.auth_expiry = None
        self.final_close = None
        self.nonce_log = None
        bouncer.subscribe(self._on_push)

    # ---------- utils ----------
    def log(self, ev, **kw):
        self.events.append((round(self.clock.now(), 6), ev, kw))

    def identity_bytes(self):
        return (sha384(b"ident", self.name.encode(), u64(self.sent_count)) * 3)[:C.IDENTITY]

    def turnover_bytes(self):
        return u32(self.sent_count & 0xFFFFFFFF)

    @property
    def my_dir(self):
        return DIR_I2R if self.role == "I" else DIR_R2I

    @property
    def peer_dir(self):
        return DIR_R2I if self.role == "I" else DIR_I2R

    @property
    def presession(self):
        return self.send is None

    def _utc(self):
        return self.clock.now_ms() // 1000

    def _o6_admit(self, kid_peer, bind=None):
        """O-6 (O6-B-04): the link must be admitted by the trust store; returns (link_id, binding)."""
        try:
            if bind is None:
                return self.link_id, self.custody.admit(self.link_id, self.kid, kid_peer, self._utc())
            return self.custody.admit_bind(bind, self.kid, kid_peer, self._utc())
        except TrustError as e:
            raise H.HandshakeError("O-6: %s" % e)

    def _o6_readmit(self):
        """R8: re-admission at every rekey. The link must still be admitted by the current trust state (fresh,
        not revoked, blocked or expired) under the same certificate and epoch the session was established with."""
        bind = self._o6_admit(self.peer_kid)[1]
        if not ct_equal(bind, self.o6_bind):
            raise H.HandshakeError("O-6: link certificate changed (new epoch); a new handshake is required")

    def _keys_for(self, ek, direction):
        return (ek.key_i2r, ek.pfx_i2r) if direction == DIR_I2R else (ek.key_r2i, ek.pfx_r2i)

    def terminate(self, reason):
        if self.state == "TERMINATED":
            return
        self.log("terminate", reason=reason)
        self.metrics["terminated_at"] = self.clock.now()
        self.reason = reason
        self.state = "TERMINATED"
        for ek in self.epoch_keys.values():
            ek.zeroize()
        self.epoch_keys.clear()
        for st in (self.hs, self.rk or {}):
            for k in ("prk", "dk"):
                if st.get(k):
                    st[k].zeroize()
        self.send, self.recv, self.hs, self.rk = None, {}, {}, None
        self.beacon = self.ctl_car = self.rk_car = None

    # ---------- handshake: initiator ----------
    def start(self, ops):
        assert self.role == "I" and self.state == "PRE"
        self.scope = scope_bytes(ops)
        _, bind = self._o6_admit(self.peer_kid)  # fail closed before any key material is generated
        dk, ek = kem_generate()
        nonce_i, hs_id = random_bytes(C.NONCE), random_bytes(C.HS_ID)
        body = H.m1_body(hs_id, self.kid, self.peer_kid, nonce_i, self.clock.now_ms(), self.auth_ref, self.scope,
                         bind, ek)
        m1w = body + dsa_sign(self.sk, body, "ZERVAN-PQC-R3 hs1")
        self.hs = {"dk": dk, "nonce_i": nonce_i, "m1w": m1w, "hs_id": hs_id, "stage": "WAIT_M2", "bind": bind}
        self.ctl_car = Carousel("M1", ctl_fragments(C.M1, hs_id, m1w), C.T_MSG)
        self.state = "HS"
        self.log("M1_carousel", size=len(m1w), frags=len(self.ctl_car.items))

    def _i_on_m2(self, wire, hdr_hs_id):
        m2 = H.parse_m2(wire)
        if m2.hs_id != hdr_hs_id or m2.hs_id != self.hs["hs_id"]:
            raise H.HandshakeError("hs_id mismatch (H1/H2)")
        if m2.kid_r != self.peer_kid or m2.kid_i != self.kid:
            raise H.HandshakeError("kid mismatch")
        pk_r = self.ink.resolve(self.peer_kid)
        if pk_r is None:
            raise H.HandshakeError("responder key not resolvable")
        m1w = self.hs["m1w"]
        th2s = sha384(m1w, m2.body)
        dsa_verify(pk_r, m2.sig, th2s, "ZERVAN-PQC-R3 hs2")
        if not ct_equal(self._o6_admit(self.peer_kid)[1], self.hs["bind"]):  # trust state may have moved on
            raise H.HandshakeError("O-6: link binding changed during the handshake")
        ss = kem_decaps(self.hs["dk"], m2.ct)
        self.hs["dk"].zeroize()
        self.hs["dk"] = None
        prk = H.prk_hs(ss, self.hs["nonce_i"], m2.nonce_r)  # ss zeroized inside
        self.hs["prk"] = prk  # owned by hs until epoch 0 is derived (zeroized on any abort)
        if not ct_equal(H.fin_r(prk, th2s, sha384(m1w, m2.body, m2.sig)), m2.fin):
            raise H.HandshakeError("fin_R invalid")
        body3 = H.m3_body(self.hs["hs_id"], self.kid, self.peer_kid)
        m2w = m2.wire
        th3s = sha384(m1w, m2w, body3)
        sig3 = dsa_sign(self.sk, th3s, "ZERVAN-PQC-R3 hs3")
        m3w = body3 + sig3 + H.fin_i(prk, th3s, sha384(m1w, m2w, body3, sig3))
        self.kid_i, self.kid_r = self.kid, self.peer_kid
        self.o6_bind = self.hs["bind"]
        self.ahash = H.auth_hash(self.auth_ref, self.scope)
        self.sid, ek0 = H.epoch0(prk, m1w, m2w, m3w, self.kid_i, self.kid_r, self.ahash)
        prk.zeroize()
        self._install_epoch(ek0, send=True)  # sending gated by READY_WAIT until R's first envelope
        self.ctl_car = Carousel("M3", ctl_fragments(C.M3, self.hs["hs_id"], m3w), C.T_MSG)  # M1 carousel stops
        self.hs = {"stage": "WAIT_READY", "hs_id": self.hs["hs_id"]}
        self.state = "READY_WAIT"
        self.auth_expiry = self.bouncer.expiry(self.auth_ref)
        self.log("M3_carousel", size=len(m3w))

    # ---------- handshake: responder ----------
    def _r_on_m1(self, wire, hdr_hs_id):
        now = self.clock.now()
        self.hs_attempts = [t for t in self.hs_attempts if now - t < C.HS_RATE_WINDOW]
        m1 = H.parse_m1(wire)
        if m1.hs_id != hdr_hs_id:
            raise H.HandshakeError("hs_id mismatch (H1)")
        if m1.kid_r != self.kid:
            raise H.HandshakeError("kid_R mismatch")
        if abs(m1.time_ms - self.clock.now_ms()) > C.T_SKEW * 1000:
            raise H.HandshakeError("clock skew")
        self.seen_m1 = {k: t for k, t in self.seen_m1.items() if now - t < C.REPLAY_CACHE_SECONDS}
        key = (m1.kid_i, m1.nonce_i)
        if key in self.seen_m1:
            raise H.HandshakeError("M1 replay")
        if len(self.hs_attempts) >= C.HS_RATE_LIMIT:
            raise H.HandshakeError("rate limited")
        self.hs_attempts.append(now)
        self.seen_m1[key] = now
        pk_i = self.ink.resolve(m1.kid_i)
        if pk_i is None:
            raise H.HandshakeError("initiator key not resolvable")
        dsa_verify(pk_i, m1.sig, m1.body, "ZERVAN-PQC-R3 hs1")
        link_id, _ = self._o6_admit(m1.kid_i, bind=m1.link_bind)  # signed by I inside M1; R signs it in th2s
        if self.bouncer.admit(m1.kid_i, m1.auth_ref, m1.scope) != PERMIT:
            raise H.HandshakeError("Bouncer DENY")
        ss, ct = kem_encaps(m1.ek)
        nonce_r = random_bytes(C.NONCE)
        body = H.m2_body(m1.hs_id, self.kid, m1.kid_i, nonce_r, ct)
        m1w = m1.wire
        th2s = sha384(m1w, body)
        sig = dsa_sign(self.sk, th2s, "ZERVAN-PQC-R3 hs2")
        prk = H.prk_hs(ss, m1.nonce_i, nonce_r)  # ss zeroized inside
        m2w = body + sig + H.fin_r(prk, th2s, sha384(m1w, body, sig))
        self.peer_kid = m1.kid_i
        self.link_id = link_id
        self.o6_bind = m1.link_bind
        self.auth_ref, self.scope = m1.auth_ref, m1.scope
        self.hs = {"stage": "WAIT_M3", "m1w": m1w, "m2w": m2w, "prk": prk, "pk_i": pk_i,
                   "hs_id": m1.hs_id}
        self.hs_deadline = now + C.T_HS  # R3.4: R's whole-handshake deadline starts at M1 completion
        self.ctl_car = Carousel("M2", ctl_fragments(C.M2, m1.hs_id, m2w), C.T_MSG)
        self.state = "HS"
        self.log("M2_carousel", size=len(m2w))

    def _r_on_m3(self, wire, hdr_hs_id):
        m3 = H.parse_m3(wire)
        if m3.hs_id != hdr_hs_id or m3.hs_id != self.hs["hs_id"]:
            raise H.HandshakeError("hs_id mismatch (H1/H2)")
        if m3.kid_i != self.peer_kid or m3.kid_r != self.kid:
            raise H.HandshakeError("kid mismatch")
        m1w, m2w = self.hs["m1w"], self.hs["m2w"]
        th3s = sha384(m1w, m2w, m3.body)
        dsa_verify(self.hs["pk_i"], m3.sig, th3s, "ZERVAN-PQC-R3 hs3")
        prk = self.hs["prk"]
        if not ct_equal(H.fin_i(prk, th3s, sha384(m1w, m2w, m3.body, m3.sig)), m3.fin):
            raise H.HandshakeError("fin_I invalid")
        self.kid_i, self.kid_r = self.peer_kid, self.kid
        self.ahash = H.auth_hash(self.auth_ref, self.scope)
        self.ops = scope_ops(self.scope)
        self.sid, ek0 = H.epoch0(prk, m1w, m2w, m3.wire, self.kid_i, self.kid_r, self.ahash)
        self.hs["prk"].zeroize()
        self.hs, self.ctl_car, self.hs_deadline = {}, None, None  # M2 carousel stops (R3.3 E4)
        self._install_epoch(ek0, send=True)
        self.state = "ADMITTED"
        self.auth_expiry = self.bouncer.expiry(self.auth_ref)
        self._schedule_poll()
        self._start_beacon(0, C.T_READY_R)
        self.log("admitted", epoch=0)

    def _reset_listener(self, why):
        if self.hs.get("hs_id") is not None:
            self.dead_hs[self.hs["hs_id"]] = self.clock.now()
        if self.hs.get("prk"):
            self.hs["prk"].zeroize()
        self.hs, self.ctl_car, self.hs_deadline = {}, None, None
        self.reasm = Reassembler(max_partial=C.MAX_PARTIAL_M1)
        self.state, self.reason = "PRE", why
        self.log("listener_reset", why=why)

    def _hs_fail(self, why):
        self.log("hs_abort", why=why)
        if self.role == "R":
            self._reset_listener("hs_abort: %s" % why)
        else:
            self.terminate("hs_abort: %s" % why)

    # ---------- epoch management ----------
    def _install_epoch(self, ek, send):
        self.epoch_keys[ek.epoch] = ek
        k, p = self._keys_for(ek, self.peer_dir)
        self.recv[ek.epoch % 2] = RecvState(ek.epoch, k, p)
        if send:
            self._switch_send(ek.epoch)

    def _switch_send(self, epoch):
        if self.send is not None:
            old = self.epoch_keys.get(self.send.epoch)
            if old is not None:
                k, p = self._keys_for(old, self.my_dir)
                k.zeroize()
                p.zeroize()  # T4
        k, p = self._keys_for(self.epoch_keys[epoch], self.my_dir)
        self.send = SendState(epoch, k, p, self.clock.now())
        self.log("send_epoch", epoch=epoch)

    def current_rekey_secret(self):
        return self.epoch_keys[self.send.epoch].rekey_secret

    def _start_beacon(self, epoch, timeout):
        self.beacon = {"epoch": epoch, "since": C.BEACON_EVERY, "deadline": self.clock.now() + timeout}

    # ---------- envelopes ----------
    def _aad(self, direction, epoch, wire_seq, identity, turnover):
        return (u16(C.VERSION) + u16(C.SUITE) + self.sid + u8(direction) + u32(epoch) + u64(wire_seq)
                + identity + turnover)

    def _seal(self, rec_type, data, identity, turnover):
        s = self.send
        if s.seq >= C.HARD_STOP_SEQ:
            self.terminate("hard_stop")
            return None
        if len(data) > C.USABLE_E:
            raise ValueError("record too large")
        pt = u8(rec_type) + u16(len(data)) + data
        pt += b"\x00" * (C.CIPHERTEXT_E - len(pt))
        wire_seq = ((s.epoch % 2) << 63) | s.seq
        if self.nonce_log is not None:  # nonce = prefix(key) || u64(seq), built in the vault: log (key, seq)
            self.nonce_log.append((s.epoch, self.my_dir, s.key.h, s.seq))
        ct = aead_seal(s.key, s.pfx, s.seq, pt, self._aad(self.my_dir, s.epoch, wire_seq, identity, turnover))
        s.seq += 1
        return u64(wire_seq) + ct

    def tick(self):
        self._timers()
        if self.state == "TERMINATED":
            fc, self.final_close = self.final_close, None
            return fc
        identity, turnover = self.identity_bytes(), self.turnover_bytes()
        payload = None
        if self.ctl_car is not None:
            payload = self.ctl_car.next(self.clock.now())
            if self.ctl_car.kind == "M1" and self.hs_deadline is None:
                self.hs_deadline = self.ctl_car.start + C.T_HS  # R3.4: I's whole deadline from first M1 fragment
        elif self.send is not None and self.state in ("ADMITTED", "READY_WAIT"):
            payload = self._next_record(identity, turnover)
        if payload is None:
            return None
        self.sent_count += 1
        return identity, payload, turnover

    def _next_record(self, identity, turnover):
        if self.state == "READY_WAIT":
            return None  # I holds epoch 0 keys but sends nothing until R's first envelope (R3.2 D2)
        self._maybe_rekey()
        if self.state != "ADMITTED":
            return None
        if self.beacon is not None:
            self.beacon["since"] += 1
            has_data = bool(self.rec_q or self.app_q or self.ack_q or self.rk_car or self.timing_q)
            if not has_data or self.beacon["since"] >= C.BEACON_EVERY:
                self.beacon["since"] = 0
                return self._seal(C.REC_READY, u32(self.beacon["epoch"]), identity, turnover)
        rec = None
        if self.ack_q:
            self.ack_q -= 1
            rec = (C.REC_READY_ACK, u32(self.send.epoch))
        elif self.timing_q:  # R9: timing probes go first so their timestamps stay close to the wire
            data = self.timing_q.pop(0)()
            if not isinstance(data, bytes) or not 0 < len(data) <= C.TIMING_MAX:
                raise ValueError("TIMING data must be 1..%d bytes" % C.TIMING_MAX)
            rec = (C.REC_TIMING, data)
        elif self.rec_q:
            rec = self.rec_q.pop(0)
        elif self.rk_car is not None and (not self.app_q or self.rk_toggle):
            rec = (C.REC_REKEY, self.rk_car.next(self.clock.now()))  # C5: alternate with data
            if self.rk.get("total") is None:
                self.rk["total"] = self.rk_car.start + C.T_RK_TOTAL  # A's whole-rekey deadline
            self.rk_toggle = False
        elif self.app_q:
            rec = (C.REC_DATA, self.app_q.pop(0))
            self.rk_toggle = True
        if rec is None:
            return None
        p = self._seal(rec[0], rec[1], identity, turnover)
        self._count_poll()
        return p

    def send_timing(self, make):
        """R9: queue one TIMING record. `make()` is called when the record is sealed and returns its data (at most
        TIMING_MAX bytes), so a send timestamp can be taken at that moment. TIMING is not application data: it is
        outside the operation scope, and it flows whenever the session is admitted (before the W1 data plane is
        activated, and while it is suspended)."""
        if self.state != "ADMITTED":
            raise ValueError("TIMING needs an admitted session")
        if not callable(make):
            raise ValueError("TIMING builder must be callable")
        self.timing_q.append(make)

    def send_app(self, op, data):
        if op not in self.ops:
            raise PermissionError("operation outside scope")
        rec = bytes([op]) + data
        if len(rec) > C.USABLE_E:
            raise ValueError("data too large for one envelope")
        self.app_q.append(rec)

    # ---------- receive ----------
    def receive(self, identity, payload, turnover):
        if self.state == "TERMINATED" or len(payload) != C.PAYLOAD:
            return
        if payload[0] == C.CTL_TYPE:
            if self.presession and self.state in ("PRE", "HS"):
                self._receive_ctl(payload)
            else:
                self.ctl_dropped_in_session += 1  # R3.3 E6: dropped silently, no desync count
            return
        if not self.recv:
            return
        if self.state == "SUSPENDED":
            return
        self._receive_aead(identity, payload, turnover)

    def _receive_ctl(self, payload):
        try:
            mt, hs_id, idx, cnt, ch = parse_ctl(payload)
        except ERRORS:
            return  # malformed unauthenticated fragment: discard
        now = self.clock.now()
        self.dead_hs = {k: t for k, t in self.dead_hs.items() if now - t < C.REPLAY_CACHE_SECONDS}
        if hs_id in self.dead_hs:
            self.reasm.discarded += 1
            return
        cur = self.hs.get("hs_id")
        if cur is not None and hs_id != cur:
            self.reasm.discarded += 1  # R6: one handshake at a time
            return
        try:
            wire = self.reasm.add((hs_id, mt), idx, cnt, ch)
        except ERRORS as e:
            self._hs_fail(str(e))
            return
        if wire is None:
            return
        try:
            if self.role == "R" and mt == C.M1 and self.state == "PRE":
                self.hs = {"hs_id": hs_id, "stage": "M1_CHECK"}
                self._r_on_m1(wire, hs_id)
            elif self.role == "I" and mt == C.M2 and self.hs.get("stage") == "WAIT_M2":
                self._i_on_m2(wire, hs_id)
            elif self.role == "R" and mt == C.M3 and self.hs.get("stage") == "WAIT_M3":
                self._r_on_m3(wire, hs_id)
            else:
                return  # unexpected message type for this stage: discard
        except ERRORS as e:
            self._hs_fail(str(e))

    def _receive_aead(self, identity, payload, turnover):
        wire_seq = int.from_bytes(payload[:8], "big")
        phase, seq = wire_seq >> 63, wire_seq & SEQ_MASK
        rs = self.recv.get(phase)
        pt = None
        if rs is not None and rs.key.alive and rs.check(seq):
            try:
                pt = aead_open(rs.key, rs.pfx, seq, payload[8:],
                               self._aad(self.peer_dir, rs.epoch, wire_seq, identity, turnover))
            except CryptoFailure:
                pt = None
        if pt is None:
            self.fail_total += 1
            self.fail_run += 1
            if self.fail_run >= C.DESYNC_FAILURES:
                self.terminate("desync")
            return
        self.fail_run = 0
        rs.mark(seq)
        if self.auth_expiry is not None and self.clock.now() >= self.auth_expiry:
            self.terminate("auth expired (local check)")
            return
        r = Reader(pt)
        rtype, ln = r.u8(), r.u16()
        if ln > C.USABLE_E:
            self.terminate("bad record length")
            return
        data = r.take(ln)
        if any(r.take(C.CIPHERTEXT_E - C.INNER_HDR - ln)):
            self.terminate("nonzero padding")
            return
        self._on_valid_envelope(rs.epoch)
        if self.state == "TERMINATED":
            return
        self._on_record(rtype, data, rs.epoch)

    def _on_valid_envelope(self, epoch):
        now = self.clock.now()
        if self.state == "READY_WAIT" and epoch == 0:
            self.state = "ADMITTED"
            self.ctl_car = None  # M3 carousel stops (R3.3 E4)
            self.hs, self.hs_deadline = {}, None
            self.ops = scope_ops(self.scope)
            self._schedule_poll()
            self.metrics.setdefault("ready_at", now)
            self.log("admitted", epoch=0)
        if self.beacon is not None and epoch == self.beacon["epoch"]:
            self.beacon = None
            self.log("beacon_stop", epoch=epoch)
            self._begin_drain(epoch)
        rk = self.rk
        if rk and rk["role"] == "A" and rk["stage"] == "WAIT_B_E" and epoch == rk["e"]:
            self._switch_send(rk["e"])  # T2
            self.rk, self.rk_car = None, None  # RK3 carousel stops
            self.rk_fails = 0
            self._begin_drain(rk["e"])
        if self.drain is not None and epoch == self.drain["new"]:
            self.drain["count"] += 1
            if self.drain["count"] >= C.DRAIN_ENVELOPES or now >= self.drain["until"]:
                self._finish_drain()

    def _begin_drain(self, new_epoch):
        if new_epoch == 0 or (new_epoch - 1) not in self.epoch_keys:
            self.drain = None
            return
        self.drain = {"new": new_epoch, "count": 0, "until": self.clock.now() + C.DRAIN_SECONDS}

    def _finish_drain(self):
        d = self.drain
        old = self.epoch_keys.pop(d["new"] - 1, None)
        if old is not None:
            old.zeroize()  # T5
        self.rk_reasm.forget(lambda k: k[0] <= d["new"])
        self.drain = None
        self.log("drain_done", epoch=d["new"])
        if self.rk_held is not None:
            held, self.rk_held = self.rk_held, None
            try:
                self._on_rk_message(held)
            except ERRORS as e:
                self.terminate("rekey failure: %s" % e)

    def _on_record(self, rtype, data, epoch):
        if rtype == C.REC_DATA:
            if not data or data[0] not in self.ops:
                self.terminate("out-of-scope record")
                return
            self.delivered.append((epoch, data))
        elif rtype == C.REC_READY:
            if data != u32(epoch):
                self.terminate("ready epoch mismatch")
                return
            self.ack_q += 1
        elif rtype == C.REC_READY_ACK:
            if data != u32(epoch):
                self.terminate("ready-ack epoch mismatch")
        elif rtype == C.REC_CLOSE:
            self.terminate("peer close")
        elif rtype == C.REC_REKEY:
            self._on_rk_fragment(data)
        elif rtype == C.REC_TIMING:
            if not 0 < len(data) <= C.TIMING_MAX:
                self.terminate("TIMING record size")
                return
            self.timing_in.append(data)
            if self.on_timing is not None:
                self.on_timing(data)
        elif rtype == C.REC_AUTH_REFRESH:
            self.terminate("auth refresh not implemented in this candidate (narrowing requires new session)")
        else:
            self.terminate("unknown record type")

    # ---------- rekey ----------
    def _maybe_rekey(self):
        if self.state != "ADMITTED" or self.rk is not None or self.drain is not None or self.beacon is not None:
            return
        if self.clock.now() < self.rk_retry_after:
            return
        s = self.send
        if s.seq >= C.REKEY_TRIGGER_SEQ or self.clock.now() - s.started >= C.REKEY_TRIGGER_SECONDS:
            self.start_rekey()

    def start_rekey(self):
        if self.state != "ADMITTED" or self.rk is not None or self.drain is not None:
            return False
        try:
            self._o6_readmit()
        except ERRORS as e:
            self.terminate("O-6 re-admission failed at rekey: %s" % e)
            return False
        e = self.send.epoch + 1
        if (e - 1) != max(self.epoch_keys):
            return False
        dk, ek = kem_generate()
        nonce_a = random_bytes(C.NONCE)
        body = H.rk1_body(e, self.sid, self.kid, self.peer_kid, nonce_a, ek)
        rk1w = body + dsa_sign(self.sk, body, "ZERVAN-PQC-R3 rk1")
        self.rk = {"role": "A", "e": e, "dk": dk, "nonce_a": nonce_a, "rk1w": rk1w, "stage": "WAIT_RK2",
                   "total": None}
        self.rk_car = Carousel("RK1", in_fragments(C.RK1, e, rk1w), C.T_RK)
        self.log("RK1_carousel", epoch=e)
        return True

    def _on_rk_fragment(self, data):
        try:
            if len(data) < C.FRAG_HDR_IN:
                raise H.HandshakeError("short fragment")
            r = Reader(data[:C.FRAG_HDR_IN])
            mt, ep, idx, cnt = r.u8(), r.u32(), r.u16(), r.u16()
            if ep != self.send.epoch + 1:
                self.rk_reasm.discarded += 1  # R7: stale or future epoch, discarded silently
                return
            wire = self.rk_reasm.add((ep, mt), idx, cnt, data[C.FRAG_HDR_IN:])
            if wire is not None:
                if H.parse_rk(wire).epoch != ep:
                    raise H.HandshakeError("fragment epoch != body epoch (H3)")
                self._on_rk_message(wire)
        except ERRORS as e:
            self.terminate("rekey failure: %s" % e)

    def _on_rk_message(self, wire):
        msg = H.parse_rk(wire)
        cur = self.send.epoch
        if msg.sid != self.sid:
            raise H.HandshakeError("session_id")
        self._o6_readmit()  # R8: a rekey message is accepted only while the link is still admitted
        pk_peer = self.ink.resolve(self.peer_kid)
        if pk_peer is None:
            raise H.HandshakeError("peer key not resolvable")
        now = self.clock.now()
        if msg.kind == C.RK1:
            if self.drain is not None:
                self.rk_held = wire
                self.log("RK1_held")
                return
            if msg.epoch != cur + 1 or msg.kid_x != self.peer_kid or msg.kid_y != self.kid:
                raise H.HandshakeError("RK1 fields")
            if self.state != "ADMITTED":
                raise H.HandshakeError("not admitted")
            if self.rk is not None and self.rk["role"] == "A" and self.rk["e"] == msg.epoch:
                if self.kid < self.peer_kid:
                    self.log("RK1_tie_won")
                    return
                self.log("RK1_tie_lost")
                self.rk, self.rk_car = None, None
                self.rk_reasm.forget(lambda k: k == (msg.epoch, C.RK2))
            dsa_verify(pk_peer, msg.sig, msg.body, "ZERVAN-PQC-R3 rk1")
            ss, ct = kem_encaps(msg.kem)
            nonce_b = random_bytes(C.NONCE)
            body = H.rk2_body(msg.epoch, self.sid, self.kid, self.peer_kid, nonce_b, ct)
            rk1w = msg.wire
            thr2s = sha384(rk1w, body)
            sig = dsa_sign(self.sk, thr2s, "ZERVAN-PQC-R3 rk2")
            prk = H.prk_rk(ss, self.current_rekey_secret(), msg.nonce, nonce_b)  # ss zeroized inside
            rk2w = body + sig + H.fin_b_rk(prk, thr2s, msg.epoch, sha384(rk1w, body, sig))
            self.rk = {"role": "B", "e": msg.epoch, "rk1w": rk1w, "rk2w": rk2w, "prk": prk,
                       "stage": "WAIT_RK3", "total": now + C.T_RK_TOTAL}  # B's whole deadline: RK1 completion
            self.rk_car = Carousel("RK2", in_fragments(C.RK2, msg.epoch, rk2w), C.T_RK)
            self.log("RK2_carousel", epoch=msg.epoch)
        elif msg.kind == C.RK2:
            rk = self.rk
            if not rk or rk["role"] != "A" or rk["stage"] != "WAIT_RK2" or msg.epoch != rk["e"]:
                raise H.HandshakeError("unexpected RK2")
            if msg.kid_x != self.peer_kid or msg.kid_y != self.kid:
                raise H.HandshakeError("RK2 kids")
            thr2s = sha384(rk["rk1w"], msg.body)
            dsa_verify(pk_peer, msg.sig, thr2s, "ZERVAN-PQC-R3 rk2")
            ss = kem_decaps(rk["dk"], msg.kem)
            rk["dk"].zeroize()
            rk["dk"] = None
            prk = H.prk_rk(ss, self.current_rekey_secret(), rk["nonce_a"], msg.nonce)  # ss zeroized inside
            rk["prk"] = prk  # owned by rk until the new epoch is derived (zeroized on abandon/terminate)
            if not ct_equal(H.fin_b_rk(prk, thr2s, rk["e"], sha384(rk["rk1w"], msg.body, msg.sig)), msg.fin):
                raise H.HandshakeError("RK2 fin invalid")
            body3 = H.rk3_body(rk["e"], self.sid, self.kid, self.peer_kid)
            rk2w = msg.wire
            thr3s = sha384(rk["rk1w"], rk2w, body3)
            sig3 = dsa_sign(self.sk, thr3s, "ZERVAN-PQC-R3 rk3")
            rk3w = body3 + sig3 + H.fin_a_rk(prk, thr3s, rk["e"], sha384(rk["rk1w"], rk2w, body3, sig3))
            ek = H.epoch_rk(prk, rk["rk1w"], rk2w, rk3w, self.sid, self.kid_i, self.kid_r, self.ahash, rk["e"])
            prk.zeroize()
            rk["prk"] = None
            self._install_epoch(ek, send=False)  # T3 receive; keep sending e-1 (T2)
            self.rk_car = Carousel("RK3", in_fragments(C.RK3, rk["e"], rk3w), C.T_RK)  # RK1 carousel stops
            rk["stage"] = "WAIT_B_E"
            self.log("RK3_carousel", epoch=rk["e"])
        elif msg.kind == C.RK3:
            rk = self.rk
            if not rk or rk["role"] != "B" or rk["stage"] != "WAIT_RK3":
                if self.rk_abandoned_epoch == msg.epoch:
                    raise H.HandshakeError("RK3 after abandon (D4)")
                raise H.HandshakeError("unexpected RK3")
            if msg.epoch != rk["e"] or msg.kid_x != self.peer_kid or msg.kid_y != self.kid:
                raise H.HandshakeError("RK3 fields")
            thr3s = sha384(rk["rk1w"], rk["rk2w"], msg.body)
            dsa_verify(pk_peer, msg.sig, thr3s, "ZERVAN-PQC-R3 rk3")
            prk = rk["prk"]
            if not ct_equal(H.fin_a_rk(prk, thr3s, rk["e"], sha384(rk["rk1w"], rk["rk2w"], msg.body, msg.sig)),
                            msg.fin):
                raise H.HandshakeError("RK3 fin invalid")
            ek = H.epoch_rk(prk, rk["rk1w"], rk["rk2w"], msg.wire, self.sid, self.kid_i, self.kid_r, self.ahash,
                            rk["e"])
            rk["prk"].zeroize()
            self._install_epoch(ek, send=True)  # T1
            self._start_beacon(rk["e"], C.T_RK)
            self.rk, self.rk_car = None, None  # RK2 carousel stops
            self.rk_fails = 0
            self.log("rekey_B_switched", epoch=ek.epoch)

    def _abandon_rk(self, why):
        rk = self.rk
        self.log("rk_abandon", why=why, epoch=rk["e"])
        for k in ("prk", "dk"):
            if rk.get(k):
                rk[k].zeroize()
        self.rk_abandoned_epoch = rk["e"]
        self.rk, self.rk_car = None, None
        self.rk_reasm.forget(lambda k: k[0] == rk["e"])
        self.rk_retry_after = self.clock.now() + C.RK_RETRY_BACKOFF
        self.rk_fails += 1
        if self.rk_fails >= C.MAX_REKEY_FAILS:
            self.terminate("three abandoned rekeys (D6)")

    # ---------- timers, Bouncer ----------
    def _schedule_poll(self):
        self.next_poll_t = self.clock.now() + C.POLL_SECONDS
        self.next_poll_n = C.POLL_ENVELOPES

    def _count_poll(self):
        if self.next_poll_n is not None and self.state == "ADMITTED":
            self.next_poll_n -= 1
            if self.next_poll_n <= 0:
                self._poll()

    def _poll(self):
        st = self.bouncer.status(self.auth_ref)
        self.metrics["polls"] = self.metrics.get("polls", 0) + 1
        if st == VALID:
            if self.state == "SUSPENDED":
                self.state = "ADMITTED"
                self.suspend_t = None
                self.log("resumed")
            self._schedule_poll()
        elif st in (REVOKED, EXPIRED):
            self.metrics["detected_at"] = self.clock.now()
            self._close_and_terminate("authorization %s" % st)
        else:
            if self.state != "SUSPENDED":
                self.state = "SUSPENDED"
                self.suspend_t = self.clock.now()
                self.log("suspended")
            self.next_poll_t = self.clock.now()

    def _on_push(self, auth_ref):
        if auth_ref == self.auth_ref and self.state in ("ADMITTED", "SUSPENDED", "READY_WAIT"):
            self.metrics["detected_at"] = self.clock.now()
            self._close_and_terminate("authorization revoked (push)")

    def _close_and_terminate(self, reason):
        if self.send is not None and self.send.key.alive and self.state != "TERMINATED":
            ident, turn = self.identity_bytes(), self.turnover_bytes()
            try:
                p = self._seal(C.REC_CLOSE, b"", ident, turn)
                self.final_close = (ident, p, turn) if p is not None else None
            except ERRORS:
                self.final_close = None
        self.terminate(reason)

    def _timers(self):
        now = self.clock.now()
        if self.state == "TERMINATED":
            return
        car = self.ctl_car
        if car is not None and car.expired(now):
            self._hs_fail("%s carousel deadline (t_msg)" % car.kind)
            return
        if self.hs_deadline is not None and now > self.hs_deadline:
            self._hs_fail("whole-handshake deadline (t_hs)")
            return
        if self.beacon is not None and now > self.beacon["deadline"]:
            self.terminate("confirming side: no envelope from peer under epoch %d (RB4)" % self.beacon["epoch"])
            return
        if self.drain is not None and now >= self.drain["until"]:
            self._finish_drain()
        rk = self.rk
        if rk:
            over_total = rk.get("total") is not None and now > rk["total"]
            car_exp = self.rk_car is not None and self.rk_car.expired(now)
            if over_total or car_exp:
                if rk["role"] == "A" and rk["stage"] == "WAIT_B_E":
                    self.terminate("no epoch %d envelope from B (D3)" % rk["e"])
                    return
                self._abandon_rk(("RK2 not verified (D1)" if rk["role"] == "A" else "RK3 not verified (D2)") +
                                 (" [whole-rekey deadline]" if over_total and not car_exp else ""))
                if self.state == "TERMINATED":
                    return
        if self.state in ("ADMITTED", "SUSPENDED") and self.next_poll_t is not None and now >= self.next_poll_t:
            self._poll()
        if self.state == "SUSPENDED" and self.suspend_t is not None and now - self.suspend_t > C.T_SUSPEND:
            self.terminate("suspended beyond t_suspend")
