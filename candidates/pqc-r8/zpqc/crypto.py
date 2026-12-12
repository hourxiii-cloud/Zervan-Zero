"""Primitive wrappers (R5). Every primitive that touches a secret runs inside the native vault (zpqc/vault.py,
native/zvault): ML-KEM-768 (FIPS 203), ML-DSA-65 (FIPS 204, hedged), HKDF-SHA-384, the finished MACs and
AES-256-GCM. Secrets are handles (vault.Secret), never bytes. Only public-data hashing stays here (hashlib/hmac).
No elliptic-curve module is imported anywhere in this package."""
import ctypes
import hashlib
import hmac as _hmac
import os

from . import constants as C
from . import vault as V
from .enc import lp
from .vault import Secret  # noqa: F401  (re-exported for callers)

HASH_LEN = 48


class CryptoFailure(Exception):
    pass


def sha384(*parts: bytes) -> bytes:
    h = hashlib.sha384()
    for p in parts:
        h.update(p)
    return h.digest()


def hmac384(key: bytes, msg: bytes) -> bytes:
    """Public-data MAC helper (no secret key passes through here in the protocol)."""
    return _hmac.new(key, msg, hashlib.sha384).digest()


def ct_equal(a: bytes, b: bytes) -> bool:
    return _hmac.compare_digest(a, b)


def label(s: str) -> bytes:
    return lp(C.LABEL + s)


def kid_of(pk: bytes) -> bytes:
    return sha384(label("kid"), lp(pk))


def random_bytes(n: int) -> bytes:
    """Public randomness only (nonces, handshake ids). Secret randomness is drawn inside the vault."""
    return os.urandom(n)


def _call(fn, what, *args):
    rc = fn(*args)
    if rc == V.E_CRYPTO:
        raise CryptoFailure(what)
    V.check(rc, what)


# ---- ML-DSA-65 (FIPS 204; hedged: rnd drawn inside the vault for every signature) ----
def dsa_generate():
    h, pk = V.new_handle(), ctypes.create_string_buffer(V.PK_LEN)
    _call(V.lib().zv_dsa_generate, "dsa keygen", ctypes.byref(h), pk, V.PK_LEN)
    return Secret(h.value, V.K_DSASEED), pk.raw


def dsa_sign(sk, msg: bytes, ctx: str) -> bytes:
    c = ctx.encode("ascii")
    if len(c) > 255:
        raise ValueError("context too long")
    sig = ctypes.create_string_buffer(V.SIG_LEN)
    _call(V.lib().zv_dsa_sign, "dsa sign", V.handle(sk, V.K_DSASEED), msg, len(msg), c, len(c), sig, V.SIG_LEN)
    if len(sig.raw) != C.MLDSA65_SIG:
        raise CryptoFailure("unexpected signature length")
    return sig.raw


def dsa_verify(pk: bytes, sig: bytes, msg: bytes, ctx: str) -> None:
    if len(pk) != C.MLDSA65_PK or len(sig) != C.MLDSA65_SIG:
        raise CryptoFailure("bad length")
    c = ctx.encode("ascii")
    rc = V.lib().zv_dsa_verify(pk, len(pk), sig, len(sig), msg, len(msg), c, len(c))
    if rc != V.OK:
        raise CryptoFailure("signature invalid")


def dsa_public(sk) -> bytes:
    pk = ctypes.create_string_buffer(V.PK_LEN)
    _call(V.lib().zv_dsa_public, "dsa public", V.handle(sk, V.K_DSASEED), pk, V.PK_LEN)
    return pk.raw


# ---- R7 / O-6: trust-state MAC and ZGK1 sealing (gate root key, H-1) ----
def state_mac(sk, data: bytes) -> bytes:
    """HMAC-SHA-384 over a node's persisted trust state, keyed inside the vault from the node's K1 seed."""
    out = ctypes.create_string_buffer(48)
    _call(V.lib().zv_state_mac, "state mac", V.handle(sk, V.K_DSASEED), data, len(data), out, 48)
    return out.raw


ENV_CODE = {"prod": 1, "test": 2}


def zgk1_seal(sk, passphrase: bytes, copy_index: int, copy_total: int, env: str) -> bytes:
    out = ctypes.create_string_buffer(V.ZGK1_LEN)
    _call(V.lib().zv_zgk1_seal, "zgk1 seal", V.handle(sk, V.K_DSASEED), passphrase, len(passphrase), copy_index,
          copy_total, ENV_CODE[env], out, V.ZGK1_LEN)
    return out.raw


def zgk1_open(blob: bytes, passphrase: bytes):
    """Returns (Secret K_DSASEED, public key). Wrong passphrase, damage or a fingerprint mismatch -> CryptoFailure."""
    h, pk = V.new_handle(), ctypes.create_string_buffer(V.PK_LEN)
    _call(V.lib().zv_zgk1_open, "zgk1 open", blob, len(blob), passphrase, len(passphrase), ctypes.byref(h), pk,
          V.PK_LEN)
    return Secret(h.value, V.K_DSASEED), pk.raw


# ---- ML-KEM-768 (FIPS 203) ----
def kem_generate():
    h, ek = V.new_handle(), ctypes.create_string_buffer(V.EK_LEN)
    _call(V.lib().zv_kem_generate, "kem keygen", ctypes.byref(h), ek, V.EK_LEN)
    return Secret(h.value, V.K_KEMSEED), ek.raw


def kem_encaps(ek: bytes):
    """FIPS 203 encapsulation-key input check is performed in the vault before encapsulating."""
    if len(ek) != C.MLKEM768_EK:
        raise CryptoFailure("bad ek length")
    h, ct = V.new_handle(), ctypes.create_string_buffer(V.CT_LEN)
    rc = V.lib().zv_kem_encaps(ek, len(ek), ctypes.byref(h), ct, V.CT_LEN)
    if rc == V.E_CRYPTO:
        raise CryptoFailure("ek input check failed")
    V.check(rc, "kem encaps")
    return Secret(h.value, V.K_SS), ct.raw


def kem_decaps(dk, ct: bytes):
    if len(ct) != C.MLKEM768_CT:
        raise CryptoFailure("bad ct length")
    h = V.new_handle()
    _call(V.lib().zv_kem_decaps, "kem decaps", V.handle(dk, V.K_KEMSEED), ct, len(ct), ctypes.byref(h))
    return Secret(h.value, V.K_SS)  # invalid ct -> implicit-rejection secret (FIPS 203)


# ---- HKDF-SHA-384 (RFC 5869) inside the vault ----
def extract(salt: bytes, ikm, rekey_prev=None):
    """PRK = HKDF-Extract(salt, ikm). ikm is one secret (shared secret or PRK), or, with rekey_prev,
    lp(shared secret) || lp(rekey secret)."""
    h = V.new_handle()
    if rekey_prev is None:
        _call(V.lib().zv_extract, "hkdf extract", salt, len(salt), 0, V.handle(ikm, ikm.kind), 0, ctypes.byref(h))
    else:
        _call(V.lib().zv_extract, "hkdf extract", salt, len(salt), 1, V.handle(ikm, V.K_SS),
              V.handle(rekey_prev, V.K_REKEY), ctypes.byref(h))
    return Secret(h.value, V.K_PRK)


def expand(prk, info: bytes, kind: int):
    """Secret = HKDF-Expand(prk, info, len(kind)); the vault checks that info carries the label for that kind."""
    h = V.new_handle()
    _call(V.lib().zv_expand, "hkdf expand", V.handle(prk, V.K_PRK), info, len(info), kind, ctypes.byref(h))
    return Secret(h.value, kind)


def finmac(prk, info: bytes, data: bytes) -> bytes:
    """HMAC-SHA-384(HKDF-Expand(prk, info, 48), data); the finished key never leaves the vault."""
    out = ctypes.create_string_buffer(HASH_LEN)
    _call(V.lib().zv_finmac, "finished mac", V.handle(prk, V.K_PRK), info, len(info), data, len(data), out, HASH_LEN)
    return out.raw


def session_id(prk_app, info: bytes) -> bytes:
    out = ctypes.create_string_buffer(16)
    _call(V.lib().zv_sid, "session id", V.handle(prk_app, V.K_PRK), info, len(info), out, 16)
    return out.raw


# ---- AES-256-GCM inside the vault; nonce = prefix(4) || u64(seq) is built in the vault ----
def aead_seal(key, pfx, seq: int, pt: bytes, aad: bytes) -> bytes:
    out = ctypes.create_string_buffer(len(pt) + 16)
    _call(V.lib().zv_seal, "aead seal", V.handle(key, V.K_KEY), V.handle(pfx, V.K_PFX), seq, pt, len(pt), aad,
          len(aad), out, len(pt) + 16)
    return out.raw


def aead_open(key, pfx, seq: int, ct_tag: bytes, aad: bytes) -> bytes:
    if len(ct_tag) < 16:
        raise CryptoFailure("tag invalid")
    out = ctypes.create_string_buffer(max(len(ct_tag) - 16, 1))
    rc = V.lib().zv_open(V.handle(key, V.K_KEY), V.handle(pfx, V.K_PFX), seq, ct_tag, len(ct_tag), aad, len(aad),
                         out, len(ct_tag) - 16)
    if rc == V.E_CRYPTO:
        raise CryptoFailure("tag invalid")
    V.check(rc, "aead open")
    return out.raw[:len(ct_tag) - 16]
