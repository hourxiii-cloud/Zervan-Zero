"""Primitive wrappers. Imports are limited to the allowlist checked by tools/p256_audit.py:
ML-KEM-768, ML-DSA-65, AES-256-GCM (cryptography / OpenSSL), SHA-384 and HMAC (hashlib/hmac).
No elliptic-curve module is imported anywhere in this package."""
import hashlib
import hmac as _hmac
import os

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric import mldsa, mlkem
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import constants as C
from .enc import lp

HASH_LEN = 48


class CryptoFailure(Exception):
    pass


def sha384(*parts: bytes) -> bytes:
    h = hashlib.sha384()
    for p in parts:
        h.update(p)
    return h.digest()


def hmac384(key: bytes, msg: bytes) -> bytes:
    return _hmac.new(key, msg, hashlib.sha384).digest()


def ct_equal(a: bytes, b: bytes) -> bool:
    return _hmac.compare_digest(a, b)


# HKDF-SHA-384, RFC 5869, implemented directly so every input byte is explicit.
def hkdf_extract(salt: bytes, ikm: bytes) -> bytes:
    if not salt:
        salt = b"\x00" * HASH_LEN
    return hmac384(salt, ikm)


def hkdf_expand(prk: bytes, info: bytes, length: int) -> bytes:
    if length > 255 * HASH_LEN:
        raise ValueError("HKDF length too large")
    out, t, i = b"", b"", 1
    while len(out) < length:
        t = hmac384(prk, t + info + bytes([i]))
        out += t
        i += 1
    return out[:length]


def label(s: str) -> bytes:
    return lp(C.LABEL + s)


def kid_of(pk: bytes) -> bytes:
    return sha384(label("kid"), lp(pk))


def random_bytes(n: int) -> bytes:
    return os.urandom(n)


# ---- ML-DSA-65 (FIPS 204; OpenSSL default signing is hedged/randomized) ----
def dsa_generate():
    sk = mldsa.MLDSA65PrivateKey.generate()
    return sk, sk.public_key().public_bytes_raw()


def dsa_sign(sk, msg: bytes, ctx: str) -> bytes:
    c = ctx.encode("ascii")
    if len(c) > 255:
        raise ValueError("context too long")
    sig = sk.sign(msg, c)
    if len(sig) != C.MLDSA65_SIG:
        raise CryptoFailure("unexpected signature length")
    return sig


def dsa_verify(pk: bytes, sig: bytes, msg: bytes, ctx: str) -> None:
    if len(pk) != C.MLDSA65_PK or len(sig) != C.MLDSA65_SIG:
        raise CryptoFailure("bad length")
    try:
        mldsa.MLDSA65PublicKey.from_public_bytes(pk).verify(sig, msg, ctx.encode("ascii"))
    except (InvalidSignature, ValueError) as e:
        raise CryptoFailure("signature invalid") from e


# ---- ML-KEM-768 (FIPS 203) ----
def kem_generate():
    dk = mlkem.MLKEM768PrivateKey.generate()
    return dk, dk.public_key().public_bytes_raw()


def kem_encaps(ek: bytes):
    """FIPS 203 encapsulation-key input check is performed by the library on import."""
    if len(ek) != C.MLKEM768_EK:
        raise CryptoFailure("bad ek length")
    try:
        pub = mlkem.MLKEM768PublicKey.from_public_bytes(ek)
    except ValueError as e:
        raise CryptoFailure("ek input check failed") from e
    ss, ct = pub.encapsulate()
    return ss, ct


def kem_decaps(dk, ct: bytes) -> bytes:
    if len(ct) != C.MLKEM768_CT:
        raise CryptoFailure("bad ct length")
    return dk.decapsulate(ct)  # invalid ct -> implicit-rejection secret (FIPS 203)


# ---- AES-256-GCM ----
def aead_seal(key: bytes, nonce: bytes, pt: bytes, aad: bytes) -> bytes:
    return AESGCM(key).encrypt(nonce, pt, aad)


def aead_open(key: bytes, nonce: bytes, ct_tag: bytes, aad: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(nonce, ct_tag, aad)
    except InvalidTag as e:
        raise CryptoFailure("tag invalid") from e


class Secret:
    """Best-effort zeroization holder. LIMITATION (Z2): the underlying library and the Python runtime
    may hold additional immutable copies that cannot be wiped. This is measured in T-FS-02, not assumed."""

    def __init__(self, b: bytes):
        self.buf = bytearray(b)

    def get(self) -> bytes:
        if self.buf is None:
            raise CryptoFailure("secret already zeroized")
        return bytes(self.buf)

    def zeroize(self):
        if self.buf is not None:
            for i in range(len(self.buf)):
                self.buf[i] = 0
            self.buf = None

    @property
    def alive(self):
        return self.buf is not None
