"""O-6 key custody (design REV 3, Seat B 6/6 PASS; Human Gate rulings H-1, H-2, H-3, H-4, H-4a).

Keys
  K1  node identity (ML-DSA-65 seed in the node's vault; never exported, never backed up -- P1, H-3)
  K3  gate root (ML-DSA-65; sealed offline as two ZGK1 copies held by the Human Gate -- H-1)
  K3-op operational signer, delegated by K3 for at most 90 days (H-4)
  Link traffic keys come only from the PQC handshake key schedule (O6-B-04): nothing long-lived is shared or exported.

Signed records (every field below is inside the signed bytes; the ML-DSA context names the type as well):
  tbs  = "ZO6R" | u8 version=2 | u8 type | u8 env (1 prod, 2 test) | issuer fingerprint (48) | body
  wire = lp(tbs) | ML-DSA-65 signature (3309)
  fingerprint(pk) = SHA-384(pk) (the same value as the ZGK1 header); node commitments are kid_of(pk).

  type      signer           body
  ISSUE     K3 only          link_id(48) u32 epoch u16 suite kid_a(48) kid_b(48) u64 not_before u64 not_after
  RENEW     K3-op (RENEW)    delegation hash(48) ISSUE hash(48) u64 not_before u64 not_after
  DELEGATE  K3 only          delegate pk(1952) u8 scopes u64 serial u64 not_before u64 not_after
  BASE_LIST K3 only          u64 seq u64 issued_at u64 expires_at lpset(revoked) lpset(retired link ids)
                             lifts: u32 n, n x (link_id(48) decision_ref(48)) sorted, unique link ids (R8, H-5)
  ADDITION  K3-op (ADDITION) delegation hash(48) u64 base_seq u64 add_seq prev hash(48) u64 issued_at u64 expires_at
                             lpset(revoked) lpset(blocked link ids)          -- deny-only
  AUTHZ     K3 or K3-op (AUTHZ) delegation hash(48 or zero) payload hash(48) u64 not_after

H-4a is enforced by the record types: K3-op may only sign RENEW / ADDITION / AUTHZ, within its delegated scopes.
A RENEW carries nothing but the hash of a K3-signed ISSUE and a validity window, so link id, endpoints, environment,
suite and epoch always come from the ISSUE. ISSUE, DELEGATE and BASE_LIST verify only against the pinned root.

R8 (H-5, Seat B/C converged): record format version 2; version 1 (R7) records are refused, never reinterpreted.
The gate root may lift a block through a BASE_LIST lift entry that carries a 48-byte decision reference (a SHA-384
commitment to the Human Gate's review record). A list is accepted atomically: every check, including every lift
(link currently blocked, not retired), passes before any state changes. K3-op stays deny-only; revoked keys are
never restored. TrustStore.admission() returns store-bound evidence that Admission.confirm() re-derives from a
fresh admit() (Genesis Transport R3 constructs a Link only from a confirmed Admission).

Every check fails closed (TrustError). Times are UTC seconds from the host clock, checked against a persisted
highest-trusted-time checkpoint; the revolution clock is never used as a calendar."""
import json
import os

from . import constants as C
from . import trust_root as TR
from .crypto import CryptoFailure, ct_equal, dsa_public, dsa_sign, dsa_verify, kid_of, label, sha384, state_mac
from .enc import ParseError, Reader, lp, u8, u16, u32, u64

ENVS = {"prod": 1, "test": 2}
ISSUE, RENEW, DELEGATE, BASE_LIST, ADDITION, AUTHZ = 1, 2, 3, 4, 5, 6
TYPE_NAME = {ISSUE: "ISSUE", RENEW: "RENEW", DELEGATE: "DELEGATE", BASE_LIST: "BASE_LIST", ADDITION: "ADDITION",
             AUTHZ: "AUTHZ"}
ROOT_ONLY = {ISSUE, DELEGATE, BASE_LIST}
S_RENEW, S_AUTHZ, S_ADDITION = 1, 2, 4
SCOPE_OF = {RENEW: S_RENEW, AUTHZ: S_AUTHZ, ADDITION: S_ADDITION}
DAY = 86400
CERT_MAX, DELEG_MAX, BASE_MAX, ADD_MAX = 30 * DAY, 90 * DAY, 30 * DAY, 7 * DAY
LINK_ID = 48
ZERO48 = bytes(48)
MAX_SET = 100_000
REC_VERSION = 2  # R8


class TrustError(Exception):
    pass


class NeedsReprovision(TrustError):
    """Persisted trust state is missing, damaged or inconsistent: the node must be re-provisioned (H-3)."""


def fingerprint(pk: bytes) -> bytes:
    return sha384(pk)


def record_hash(wire: bytes) -> bytes:
    return sha384(b"ZO6H", wire)


def _ctx(t):
    return "ZERVAN-O6 " + TYPE_NAME[t]


def _lpset(items):
    items = sorted(set(items))
    for x in items:
        if len(x) != 48:
            raise ValueError("set entry length")
    return u32(len(items)) + b"".join(items)


def _rset(r: Reader):
    n = r.u32()
    if n > MAX_SET:
        raise ParseError("set too large")
    out = [r.take(48) for _ in range(n)]
    if out != sorted(set(out)):
        raise ParseError("set not canonical")
    return frozenset(out)


# ------------------------------------------------------------------ signing (gate side) ------------------------
class Signer:
    """Wraps a K_DSASEED handle (K3 or K3-op) and produces signed records. It enforces nothing: nodes do."""

    def __init__(self, sk, env: str):
        self.sk, self.env = sk, env
        self.pk = dsa_public(sk)
        self.fp = fingerprint(self.pk)

    def _sign(self, t, body):
        tbs = b"ZO6R" + u8(REC_VERSION) + u8(t) + u8(ENVS[self.env]) + self.fp + body
        return lp(tbs) + dsa_sign(self.sk, tbs, _ctx(t))

    def issue(self, link_id, epoch, kid_a, kid_b, not_before, not_after, suite=C.SUITE):
        return self._sign(ISSUE, link_id + u32(epoch) + u16(suite) + kid_a + kid_b + u64(not_before) + u64(not_after))

    def renew(self, delegation_wire, issue_wire, not_before, not_after):
        return self._sign(RENEW, record_hash(delegation_wire) + record_hash(issue_wire) + u64(not_before)
                          + u64(not_after))

    def delegate(self, delegate_pk, scopes, serial, not_before, not_after):
        return self._sign(DELEGATE, delegate_pk + u8(scopes) + u64(serial) + u64(not_before) + u64(not_after))

    def base_list(self, seq, issued_at, expires_at, revoked=(), retired=(), lifts=()):
        """lifts: iterable of (link_id, decision_ref) -- H-5, gate root only."""
        lifts = sorted(lifts)
        for lid, ref in lifts:
            if len(lid) != 48 or len(ref) != 48:
                raise ValueError("lift entry length")
        body = u64(seq) + u64(issued_at) + u64(expires_at) + _lpset(revoked) + _lpset(retired)
        body += u32(len(lifts)) + b"".join(lid + ref for lid, ref in lifts)
        return self._sign(BASE_LIST, body)

    def addition(self, delegation_wire, base_seq, add_seq, prev_hash, issued_at, expires_at, revoked=(), blocked=()):
        return self._sign(ADDITION, record_hash(delegation_wire) + u64(base_seq) + u64(add_seq) + prev_hash
                          + u64(issued_at) + u64(expires_at) + _lpset(revoked) + _lpset(blocked))

    def authz(self, delegation_wire, payload_hash, not_after):
        dh = record_hash(delegation_wire) if delegation_wire else ZERO48
        return self._sign(AUTHZ, dh + payload_hash + u64(not_after))


def new_link_id(issued: set) -> bytes:
    """H-2: 48 random bytes, issued once, never reused. `issued` is the gate's registry of every id ever issued."""
    while True:
        x = os.urandom(LINK_ID)
        if x not in issued:
            issued.add(x)
            return x


# ------------------------------------------------------------------ parsing ------------------------------------
class Rec:
    __slots__ = ("wire", "tbs", "sig", "type", "env", "issuer", "f", "hash")


def parse(wire: bytes) -> Rec:
    try:
        r = Reader(wire)
        tbs = r.lp(1 << 20)
        sig = r.take(C.MLDSA65_SIG)
        r.end()
        q = Reader(tbs)
        if q.take(4) != b"ZO6R":
            raise ParseError("magic")
        if q.u8() != REC_VERSION:
            raise ParseError("record format version (R8 accepts version 2 only)")
        t, env, issuer = q.u8(), q.u8(), q.take(48)
        if t not in TYPE_NAME or env not in ENVS.values():
            raise ParseError("type/env")
        f = {}
        if t == ISSUE:
            f.update(link_id=q.take(48), epoch=q.u32(), suite=q.u16(), kid_a=q.take(48), kid_b=q.take(48),
                     nb=q.u64(), na=q.u64())
        elif t == RENEW:
            f.update(deleg=q.take(48), issue=q.take(48), nb=q.u64(), na=q.u64())
        elif t == DELEGATE:
            f.update(pk=q.take(C.MLDSA65_PK), scopes=q.u8(), serial=q.u64(), nb=q.u64(), na=q.u64())
        elif t == BASE_LIST:
            f.update(seq=q.u64(), issued=q.u64(), expires=q.u64(), revoked=_rset(q), retired=_rset(q))
            n = q.u32()
            if n > MAX_SET:
                raise ParseError("lift set too large")
            lifts = [(q.take(48), q.take(48)) for _ in range(n)]
            ids = [x[0] for x in lifts]
            if lifts != sorted(lifts) or len(set(ids)) != len(ids):
                raise ParseError("lift set not canonical (sorted, unique link ids)")
            f["lifts"] = tuple(lifts)
        elif t == ADDITION:
            f.update(deleg=q.take(48), base_seq=q.u64(), add_seq=q.u64(), prev=q.take(48), issued=q.u64(),
                     expires=q.u64(), revoked=_rset(q), blocked=_rset(q))
        elif t == AUTHZ:
            f.update(deleg=q.take(48), payload=q.take(48), na=q.u64())
        q.end()
    except ParseError as e:
        raise TrustError("record parse: %s" % e)
    rec = Rec()
    rec.wire, rec.tbs, rec.sig, rec.type, rec.env, rec.issuer, rec.f = wire, tbs, sig, t, env, issuer, f
    rec.hash = record_hash(wire)
    return rec


# ------------------------------------------------------------------ node trust store ---------------------------
class TrustStore:
    """A node's view of the gate: pinned root, delegations, revocation state, link certificates.

    env: "prod" or "test". The root public key must match the build-time pin for that env (trust_root.py); a prod store
    refuses every key listed in TEST_DENY in any role, and every record whose env field is not prod (and vice versa)."""

    def __init__(self, env: str, root_pk: bytes, node_sk, now: int):
        if env not in ENVS:
            raise TrustError("unknown environment")
        pin = TR.PROD_ROOT_FP if env == "prod" else TR.TEST_ROOT_FP
        if not pin:
            raise TrustError("no %s root pinned in this build (fail closed)" % env)
        fp = fingerprint(root_pk)
        if not ct_equal(fp, pin):
            raise TrustError("root does not match the build-time pin")
        if env == "prod" and fp in TR.TEST_DENY:
            raise TrustError("test root refused in production")
        self.env, self.env_code = env, ENVS[env]
        self.root_pk, self.root_fp = root_pk, fp
        self.node_sk = node_sk
        self.node_kid = kid_of(dsa_public(node_sk))
        self.ckpt = 0
        self.log = []  # accepted wires in order (persistence replays them)
        self.deleg = {}  # fp -> (rec, pk)
        self.base = None  # rec
        self.revoked, self.retired = frozenset(), frozenset()
        self.add_seq, self.add_hash, self.add_issued, self.add_expires = 0, None, None, None
        self.add_revoked, self.blocked = set(), set()
        self.lifts = []  # (base seq, link_id, decision_ref) -- H-5 audit trail
        self.links = {}  # link_id -> ISSUE rec (current epoch)
        self.renewals = {}  # ISSUE hash -> list of RENEW recs
        self._time(now)

    # ---------- time ----------
    def _time(self, now: int):
        if not isinstance(now, int) or now < self.ckpt:
            raise TrustError("clock behind the trusted-time checkpoint (untrusted time)")
        self.ckpt = now
        return now

    # ---------- signature / signer resolution ----------
    def _denied(self, fp):
        return self.env == "prod" and fp in TR.TEST_DENY

    def _verify(self, wire: bytes, want_type: int, now, replay=False):
        rec = parse(wire)
        if rec.type != want_type:
            raise TrustError("wrong record type")
        if rec.env != self.env_code:
            raise TrustError("record environment mismatch")
        if self._denied(rec.issuer):
            raise TrustError("test key refused in production")
        if rec.issuer == self.root_fp:
            pk = self.root_pk
        else:
            if rec.type in ROOT_ONLY:
                raise TrustError("%s must be signed by the gate root (K3)" % TYPE_NAME[rec.type])
            d = self._delegation(rec.issuer, now, replay)
            if not d[0].f["scopes"] & SCOPE_OF[rec.type]:
                raise TrustError("operational signer not delegated for %s" % TYPE_NAME[rec.type])
            if not ct_equal(rec.f["deleg"], d[0].hash):
                raise TrustError("record does not reference the signer's delegation")
            pk = d[1]
        try:
            dsa_verify(pk, rec.sig, rec.tbs, _ctx(rec.type))
        except CryptoFailure:
            raise TrustError("signature invalid")
        return rec

    def _delegation(self, fp, now, replay=False):
        d = self.deleg.get(fp)
        if d is None:
            raise TrustError("unknown signer (no K3 delegation)")
        if fp in self.revoked or fp in self.add_revoked:
            raise TrustError("operational signer revoked")
        if not replay and not (d[0].f["nb"] <= now < d[0].f["na"]):
            raise TrustError("delegation outside its validity window")
        return d

    # ---------- acceptance ----------
    def accept_delegation(self, wire, now, replay=False):
        now = self._time(now) if not replay else now
        rec = self._verify(wire, DELEGATE, now, replay)
        f = rec.f
        if f["scopes"] == 0 or f["scopes"] & ~(S_RENEW | S_AUTHZ | S_ADDITION):
            raise TrustError("delegation scope")
        if not 0 < f["na"] - f["nb"] <= DELEG_MAX:
            raise TrustError("delegation longer than 90 days")
        if not replay and not (f["nb"] <= now < f["na"]):
            raise TrustError("delegation outside its validity window")
        fp = fingerprint(f["pk"])
        if self._denied(fp):
            raise TrustError("test key refused in production")
        if fp == self.root_fp:
            raise TrustError("root cannot be delegated to itself")
        if fp in self.revoked or fp in self.add_revoked:
            raise TrustError("delegate revoked")
        cur = self.deleg.get(fp)
        if cur is not None and cur[0].f["serial"] >= f["serial"]:
            if cur[0].hash == rec.hash:
                return rec
            raise TrustError("delegation serial not increasing")
        self.deleg[fp] = (rec, f["pk"])
        self.log.append(wire)
        return rec

    def accept_base_list(self, wire, now, replay=False):
        now = self._time(now) if not replay else now
        rec = self._verify(wire, BASE_LIST, now, replay)
        f = rec.f
        if not 0 < f["expires"] - f["issued"] <= BASE_MAX:
            raise TrustError("base list validity longer than 30 days")
        if not replay and not (f["issued"] <= now < f["expires"]):
            raise TrustError("base list not current")
        if self.base is not None:
            if f["seq"] < self.base.f["seq"]:
                raise TrustError("base list older than the one held (rollback)")
            if f["seq"] == self.base.f["seq"]:
                if rec.hash == self.base.hash:
                    return rec
                raise TrustError("conflicting base list with the same sequence")
            if not self.retired <= f["retired"]:
                raise TrustError("a retired link id cannot be un-retired")
            # O6-R7-01 (R7 correction 1): revocation is monotonic. A new base list must carry every key revoked so
            # far, by the previous base list or by any addition; a transition that drops one is refused.
            if not (self.revoked | self.add_revoked) <= f["revoked"]:
                raise TrustError("base list drops a revoked key (revocation is monotonic)")
        # H-5: validate every lift before any state changes (atomic acceptance).
        for lid, _ref in f["lifts"]:
            if lid in self.retired or lid in f["retired"]:
                raise TrustError("a retired link id cannot be lifted")
            if lid not in self.blocked:
                raise TrustError("lift names a link that is not blocked")
        self.base = rec
        self.revoked, self.retired = f["revoked"], f["retired"]
        self.add_seq, self.add_hash, self.add_issued, self.add_expires = 0, rec.hash, None, None
        self.add_revoked = set()  # now carried by the base list itself (checked above)
        # Blocks persist across base lists; only a K3 lift (H-5) removes one. The decision references stay in the
        # trust log (self.log holds this record's wire) and in self.lifts.
        self.blocked -= {lid for lid, _ref in f["lifts"]}
        for lid, ref in f["lifts"]:
            self.lifts.append((f["seq"], lid, ref))
        self.log.append(wire)
        return rec

    def accept_addition(self, wire, now, replay=False):
        now = self._time(now) if not replay else now
        if self.base is None:
            raise TrustError("no base list")
        rec = self._verify(wire, ADDITION, now, replay)
        f = rec.f
        if f["base_seq"] != self.base.f["seq"]:
            raise TrustError("addition for a different base list")
        if f["add_seq"] != self.add_seq + 1:
            raise TrustError("addition sequence gap or replay")
        if not ct_equal(f["prev"], self.add_hash):
            raise TrustError("addition chain broken (predecessor hash)")
        if not 0 < f["expires"] - f["issued"] <= ADD_MAX:
            raise TrustError("addition validity longer than 7 days")
        if self.add_issued is not None and f["issued"] < self.add_issued:
            raise TrustError("addition issued before its predecessor")
        if not replay and not (f["issued"] <= now < f["expires"]):
            raise TrustError("addition not current")
        self.add_seq, self.add_hash, self.add_issued, self.add_expires = f["add_seq"], rec.hash, f["issued"], f["expires"]
        self.add_revoked |= f["revoked"]
        self.blocked |= f["blocked"]
        self.log.append(wire)
        return rec

    def accept_issue(self, wire, now, replay=False):
        now = self._time(now) if not replay else now
        rec = self._verify(wire, ISSUE, now, replay)
        f = rec.f
        if f["suite"] != C.SUITE:
            raise TrustError("suite not registered")
        if not 0 < f["na"] - f["nb"] <= CERT_MAX:
            raise TrustError("certificate validity longer than 30 days")
        if f["kid_a"] == f["kid_b"]:
            raise TrustError("link endpoints identical")
        if f["link_id"] in self.retired:
            raise TrustError("link id retired")
        cur = self.links.get(f["link_id"])
        if cur is not None:
            if f["epoch"] < cur.f["epoch"]:
                raise TrustError("epoch lower than current (rollback)")
            if f["epoch"] == cur.f["epoch"]:
                if rec.hash == cur.hash:
                    return rec  # equal epoch: the same certificate is accepted again (normal repeated verification)
                raise TrustError("a change to a link requires a strictly higher epoch")
        self.links[f["link_id"]] = rec
        self.log.append(wire)
        return rec

    def accept_renew(self, wire, now, replay=False):
        now = self._time(now) if not replay else now
        rec = self._verify(wire, RENEW, now, replay)
        f = rec.f
        issue = next((i for i in self.links.values() if i.hash == f["issue"]), None)
        if issue is None:
            raise TrustError("RENEW does not reference a held K3 ISSUE certificate of the current epoch")
        if not 0 < f["na"] - f["nb"] <= CERT_MAX:
            raise TrustError("renewal validity longer than 30 days")
        if rec.issuer != self.root_fp and f["na"] > self.deleg[rec.issuer][0].f["na"]:
            raise TrustError("renewal outlives its delegation")
        self.renewals.setdefault(issue.hash, []).append(rec)
        self.log.append(wire)
        return rec

    def verify_authz(self, wire, payload_hash, now):
        now = self._time(now)
        rec = parse(wire)
        if rec.type != AUTHZ:
            raise TrustError("wrong record type")
        if rec.issuer == self.root_fp:
            rec = self._verify_root_authz(wire, now)
        else:
            rec = self._verify(wire, AUTHZ, now)
        if not ct_equal(rec.f["payload"], payload_hash) or now >= rec.f["na"]:
            raise TrustError("authorization does not cover this payload or has expired")
        return rec

    def _verify_root_authz(self, wire, now):
        rec = parse(wire)
        if rec.f["deleg"] != ZERO48:
            raise TrustError("root authorization must not reference a delegation")
        if rec.env != self.env_code:
            raise TrustError("record environment mismatch")
        try:
            dsa_verify(self.root_pk, rec.sig, rec.tbs, _ctx(AUTHZ))
        except CryptoFailure:
            raise TrustError("signature invalid")
        return rec

    # ---------- freshness (B-05.2) ----------
    def fresh(self, now) -> bool:
        if self.base is None or not (self.base.f["issued"] <= now < self.base.f["expires"]):
            return False
        checkpoint = self.add_issued if self.add_seq else self.base.f["issued"]
        if now - checkpoint > ADD_MAX:
            return False
        if self.add_seq and now >= self.add_expires:
            return False
        return True

    # ---------- link admission (handshake) ----------
    def _valid_now(self, issue, now):
        if issue.f["nb"] <= now < issue.f["na"]:
            return True
        for r in self.renewals.get(issue.hash, ()):
            if r.issuer != self.root_fp and (r.issuer in self.revoked or r.issuer in self.add_revoked
                                             or r.issuer not in self.deleg):
                continue
            if r.f["nb"] <= now < r.f["na"]:
                return True
        return False

    def admit(self, link_id, kid_self, kid_peer, now):
        """Fail-closed admission of a link between kid_self and kid_peer. Returns the handshake link binding."""
        now = self._time(now)
        if not ct_equal(kid_self, self.node_kid):
            raise TrustError("this trust store belongs to another node")
        if not self.fresh(now):
            raise TrustError("revocation state not fresh (missing, stale or expired): no new links")
        issue = self.links.get(link_id)
        if issue is None:
            raise TrustError("no certificate for this link")
        if link_id in self.retired or link_id in self.blocked:
            raise TrustError("link retired or blocked")
        if {kid_self, kid_peer} != {issue.f["kid_a"], issue.f["kid_b"]}:
            raise TrustError("certificate does not name these endpoints")
        for k in (kid_self, kid_peer):
            if k in self.revoked or k in self.add_revoked:
                raise TrustError("endpoint key revoked")
        if not self._valid_now(issue, now):
            raise TrustError("certificate expired and not validly renewed")
        return binding(issue)

    def admission(self, link_id, kid_self, kid_peer, now):
        """Store-bound admission evidence for Genesis Transport R3. Not an authorization token: confirm() re-derives
        everything from this store's current state."""
        bind = self.admit(link_id, kid_self, kid_peer, now)
        issue = self.links[link_id]
        return Admission(_MINT, self, link_id, issue.f["epoch"], issue.hash, kid_self, kid_peer, bind)

    def admit_bind(self, bind, kid_self, kid_peer, now):
        for link_id, issue in self.links.items():
            if ct_equal(binding(issue), bind):
                return link_id, self.admit(link_id, kid_self, kid_peer, now)
        raise TrustError("link binding unknown")

    # ---------- persistence (trust-state durability) ----------
    def save(self) -> bytes:
        data = json.dumps({"v": 1, "env": self.env, "root": self.root_fp.hex(), "node": self.node_kid.hex(),
                           "ckpt": self.ckpt, "log": [w.hex() for w in self.log]}, sort_keys=True).encode()
        return lp(data) + state_mac(self.node_sk, data)

    @classmethod
    def load(cls, blob: bytes, env: str, root_pk: bytes, node_sk):
        try:
            r = Reader(blob)
            data, mac = r.lp(1 << 26), r.take(48)
            r.end()
        except ParseError:
            raise NeedsReprovision("trust state damaged")
        if not ct_equal(state_mac(node_sk, data), mac):
            raise NeedsReprovision("trust state MAC invalid (tampered, or another node's state)")
        try:
            d = json.loads(data)
            if d.get("v") != 1 or d["env"] != env or bytes.fromhex(d["root"]) != fingerprint(root_pk):
                raise NeedsReprovision("trust state does not match this build")
            st = cls(env, root_pk, node_sk, int(d["ckpt"]))
            for w in d["log"]:
                st._replay(bytes.fromhex(w))
        except NeedsReprovision:
            raise
        except (TrustError, KeyError, ValueError, TypeError) as e:
            raise NeedsReprovision("trust state inconsistent: %s" % e)
        return st

    def _replay(self, wire):
        t = parse(wire).type
        fn = {DELEGATE: self.accept_delegation, BASE_LIST: self.accept_base_list, ADDITION: self.accept_addition,
              ISSUE: self.accept_issue, RENEW: self.accept_renew}.get(t)
        if fn is None:
            raise TrustError("unexpected record in state")
        fn(wire, self.ckpt, replay=True)


_MINT = object()


class Admission:
    """Evidence that a link was admitted by one specific TrustStore. It carries no authority of its own."""
    __slots__ = ("_store", "link_id", "epoch", "issue_hash", "kid_self", "kid_peer", "binding")

    def __init__(self, mint, store, link_id, epoch, issue_hash, kid_self, kid_peer, binding):
        if mint is not _MINT:
            raise TrustError("an Admission is issued only by TrustStore.admission()")
        self._store, self.link_id, self.epoch, self.issue_hash = store, link_id, epoch, issue_hash
        self.kid_self, self.kid_peer, self.binding = kid_self, kid_peer, binding

    def confirm(self, store, now):
        """Fresh admit() against `store` (the same object that issued this Admission, compared by identity), then
        the current ISSUE hash, epoch, endpoints and binding must all equal what was admitted."""
        if store is not self._store or not isinstance(store, TrustStore):
            raise TrustError("admission belongs to another trust store")
        bind = store.admit(self.link_id, self.kid_self, self.kid_peer, now)
        issue = store.links.get(self.link_id)
        if (issue is None or issue.hash != self.issue_hash or issue.f["epoch"] != self.epoch
                or not ct_equal(bind, self.binding)):
            raise TrustError("admission is stale (certificate or epoch changed)")
        return bind


def binding(issue: Rec) -> bytes:
    """What each end signs in the handshake (O6-B-04): the ISSUE hash, the link id and the epoch."""
    return sha384(label("link bind"), lp(issue.hash), lp(issue.f["link_id"]), u32(issue.f["epoch"]))
