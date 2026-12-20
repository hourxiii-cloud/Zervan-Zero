"""Handshake (R3 A1.1/A1.2) and rekey (R3.1 C2) message codecs and key schedule. Pure functions."""
from dataclasses import dataclass

from . import constants as C
from .crypto import (CryptoFailure, Secret, expand, extract, finmac, label, session_id, sha384)
from .vault import K_KEY, K_PFX, K_REKEY
from .enc import Reader, ParseError, lp, u8, u16, u32, u64


class HandshakeError(Exception):
    pass


# ------------------------------ M1 / M2 / M3 ------------------------------
def m1_body(hs_id, kid_i, kid_r, nonce_i, time_ms, auth_ref, scope, link_bind, ek):
    if len(auth_ref) > C.MAX_AUTH_REF or len(scope) > C.MAX_SCOPE:
        raise HandshakeError("auth_ref/scope too long")
    if len(hs_id) != C.HS_ID:
        raise HandshakeError("hs_id length")
    if len(link_bind) != C.LINK_BIND:
        raise HandshakeError("link_bind length")
    return (u16(C.VERSION) + u16(C.SUITE) + u8(C.M1) + hs_id + kid_i + kid_r + nonce_i + u64(time_ms)
            + lp(auth_ref) + lp(scope) + link_bind + ek)


@dataclass
class M1:
    body: bytes
    hs_id: bytes
    kid_i: bytes
    kid_r: bytes
    nonce_i: bytes
    time_ms: int
    auth_ref: bytes
    scope: bytes
    link_bind: bytes
    ek: bytes
    sig: bytes

    @property
    def wire(self):
        return self.body + self.sig


def _hdr(r: Reader, mtype):
    if r.u16() != C.VERSION:
        raise HandshakeError("version")
    if r.u16() != C.SUITE:
        raise HandshakeError("suite")
    if r.u8() != mtype:
        raise HandshakeError("msg_type")


def parse_m1(wire: bytes) -> M1:
    try:
        r = Reader(wire)
        _hdr(r, C.M1)
        hs_id = r.take(C.HS_ID)
        kid_i, kid_r, nonce_i = r.take(C.KID), r.take(C.KID), r.take(C.NONCE)
        t = r.u64()
        auth_ref, scope = r.lp(C.MAX_AUTH_REF), r.lp(C.MAX_SCOPE)
        link_bind = r.take(C.LINK_BIND)
        ek = r.take(C.MLKEM768_EK)
        body_len = r.i
        sig = r.take(C.MLDSA65_SIG)
        r.end()
    except ParseError as e:
        raise HandshakeError("M1 parse: %s" % e)
    return M1(wire[:body_len], hs_id, kid_i, kid_r, nonce_i, t, auth_ref, scope, link_bind, ek, sig)


def m2_body(hs_id, kid_r, kid_i, nonce_r, ct):
    return u16(C.VERSION) + u16(C.SUITE) + u8(C.M2) + hs_id + kid_r + kid_i + nonce_r + ct


@dataclass
class M2:
    body: bytes
    hs_id: bytes
    kid_r: bytes
    kid_i: bytes
    nonce_r: bytes
    ct: bytes
    sig: bytes
    fin: bytes

    @property
    def wire(self):
        return self.body + self.sig + self.fin


def parse_m2(wire: bytes) -> M2:
    try:
        r = Reader(wire)
        _hdr(r, C.M2)
        hs_id = r.take(C.HS_ID)
        kid_r, kid_i, nonce_r, ct = r.take(C.KID), r.take(C.KID), r.take(C.NONCE), r.take(C.MLKEM768_CT)
        bl = r.i
        sig, fin = r.take(C.MLDSA65_SIG), r.take(C.FIN)
        r.end()
    except ParseError as e:
        raise HandshakeError("M2 parse: %s" % e)
    return M2(wire[:bl], hs_id, kid_r, kid_i, nonce_r, ct, sig, fin)


def m3_body(hs_id, kid_i, kid_r):
    return u16(C.VERSION) + u16(C.SUITE) + u8(C.M3) + hs_id + kid_i + kid_r


@dataclass
class M3:
    body: bytes
    hs_id: bytes
    kid_i: bytes
    kid_r: bytes
    sig: bytes
    fin: bytes

    @property
    def wire(self):
        return self.body + self.sig + self.fin


def parse_m3(wire: bytes) -> M3:
    try:
        r = Reader(wire)
        _hdr(r, C.M3)
        hs_id = r.take(C.HS_ID)
        kid_i, kid_r = r.take(C.KID), r.take(C.KID)
        bl = r.i
        sig, fin = r.take(C.MLDSA65_SIG), r.take(C.FIN)
        r.end()
    except ParseError as e:
        raise HandshakeError("M3 parse: %s" % e)
    return M3(wire[:bl], hs_id, kid_i, kid_r, sig, fin)


# ------------------------------ RK1 / RK2 / RK3 ------------------------------
def rk1_body(epoch, sid, kid_a, kid_b, nonce_a, ek):
    return u8(C.RK1) + u32(epoch) + sid + kid_a + kid_b + nonce_a + ek


def rk2_body(epoch, sid, kid_b, kid_a, nonce_b, ct):
    return u8(C.RK2) + u32(epoch) + sid + kid_b + kid_a + nonce_b + ct


def rk3_body(epoch, sid, kid_a, kid_b):
    return u8(C.RK3) + u32(epoch) + sid + kid_a + kid_b


@dataclass
class RK:
    kind: int
    body: bytes
    epoch: int
    sid: bytes
    kid_x: bytes  # sender kid
    kid_y: bytes  # receiver kid
    nonce: bytes = b""
    kem: bytes = b""  # ek (RK1) or ct (RK2)
    sig: bytes = b""
    fin: bytes = b""

    @property
    def wire(self):
        return self.body + self.sig + self.fin


def parse_rk(wire: bytes) -> RK:
    try:
        r = Reader(wire)
        kind = r.u8()
        epoch = r.u32()
        sid = r.take(C.SESSION_ID)
        kx, ky = r.take(C.KID), r.take(C.KID)
        if kind == C.RK1:
            nonce, kem = r.take(C.NONCE), r.take(C.MLKEM768_EK)
            bl = r.i
            sig, fin = r.take(C.MLDSA65_SIG), b""
        elif kind == C.RK2:
            nonce, kem = r.take(C.NONCE), r.take(C.MLKEM768_CT)
            bl = r.i
            sig, fin = r.take(C.MLDSA65_SIG), r.take(C.FIN)
        elif kind == C.RK3:
            nonce, kem = b"", b""
            bl = r.i
            sig, fin = r.take(C.MLDSA65_SIG), r.take(C.FIN)
        else:
            raise HandshakeError("rk_type")
        r.end()
    except ParseError as e:
        raise HandshakeError("RK parse: %s" % e)
    return RK(kind, wire[:bl], epoch, sid, kx, ky, nonce, kem, sig, fin)


# ------------------------------ key schedule ------------------------------
@dataclass
class EpochKeys:
    epoch: int
    key_i2r: Secret
    key_r2i: Secret
    pfx_i2r: Secret
    pfx_r2i: Secret
    rekey_secret: Secret

    def zeroize(self, keep_rekey=False):
        for s in (self.key_i2r, self.key_r2i, self.pfx_i2r, self.pfx_r2i):
            s.zeroize()
        if not keep_rekey:
            self.rekey_secret.zeroize()


def auth_hash(auth_ref: bytes, scope: bytes) -> bytes:
    return sha384(lp(auth_ref), lp(scope))


def ctx(sid, kid_i, kid_r, ahash, epoch):
    return lp(sid) + lp(kid_i) + lp(kid_r) + lp(ahash) + u32(epoch)


def derive_epoch(prk_app, sid, kid_i, kid_r, ahash, epoch) -> EpochKeys:
    """Traffic keys, IV prefixes and the rekey secret are derived inside the vault; only handles come back."""
    c = ctx(sid, kid_i, kid_r, ahash, epoch)
    return EpochKeys(
        epoch,
        expand(prk_app, label("key i2r") + c, K_KEY),
        expand(prk_app, label("key r2i") + c, K_KEY),
        expand(prk_app, label("iv i2r") + c, K_PFX),
        expand(prk_app, label("iv r2i") + c, K_PFX),
        expand(prk_app, label("rekey") + c, K_REKEY),
    )


def prk_hs(ss, nonce_i: bytes, nonce_r: bytes):
    """PRK_hs = HKDF-Extract(lp(nonce_i) || lp(nonce_r), ss). Consumes ss: it is zeroized here."""
    try:
        return extract(lp(nonce_i) + lp(nonce_r), ss)
    finally:
        ss.zeroize()


def fin_r(prk, th2s: bytes, data: bytes) -> bytes:
    return finmac(prk, label("finished R") + lp(th2s), data)


def fin_i(prk, th3s: bytes, data: bytes) -> bytes:
    return finmac(prk, label("finished I") + lp(th3s), data)


def epoch0(prk, m1w: bytes, m2w: bytes, m3w: bytes, kid_i, kid_r, ahash):
    th_full = sha384(m1w, m2w, m3w)
    prk_app = extract(th_full, prk)
    try:
        sid = session_id(prk_app, label("session id") + lp(th_full))
        return sid, derive_epoch(prk_app, sid, kid_i, kid_r, ahash, 0)
    finally:
        prk_app.zeroize()


def prk_rk(ss, rekey_prev, nonce_a: bytes, nonce_b: bytes):
    """PRK_rk = HKDF-Extract(lp(nonce_a) || lp(nonce_b), lp(ss) || lp(rekey_prev)). Consumes ss (zeroized here);
    rekey_prev stays owned by its epoch."""
    try:
        return extract(lp(nonce_a) + lp(nonce_b), ss, rekey_prev)
    finally:
        ss.zeroize()


def fin_b_rk(prk, thr2s: bytes, epoch: int, data: bytes) -> bytes:
    return finmac(prk, label("rk finished B") + lp(thr2s) + u32(epoch), data)


def fin_a_rk(prk, thr3s: bytes, epoch: int, data: bytes) -> bytes:
    return finmac(prk, label("rk finished A") + lp(thr3s) + u32(epoch), data)


def epoch_rk(prk, rk1w, rk2w, rk3w, sid, kid_i, kid_r, ahash, epoch):
    th = sha384(rk1w, rk2w, rk3w)
    prk_app = extract(th, prk)
    try:
        return derive_epoch(prk_app, sid, kid_i, kid_r, ahash, epoch)
    finally:
        prk_app.zeroize()
