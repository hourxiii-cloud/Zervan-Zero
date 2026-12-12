"""R5/R7 binding to the native secret vault (native/zvault, Rust, RustCrypto crates pinned in Cargo.lock).

Secrets never exist as Python objects: the vault returns opaque handles and performs every operation that needs a
secret (ML-KEM-768, ML-DSA-65 signing, HKDF-SHA-384, the finished MACs, AES-256-GCM). The vault keeps secrets in
mlock'd, MADV_DONTDUMP, MADV_WIPEONFORK memory and runs on a dedicated thread whose stack is equally locked and is
overwritten after every operation (Z2/Z3).

Library path: environment variable ZPQC_VAULT_LIB, else native/zvault/target/release/libzvault.so. The vault refuses
to start (VaultError) if page locking is refused; there is no unlocked fallback."""
import ctypes
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_LIB = os.path.join(ROOT, "native", "zvault", "target", "release", "libzvault.so")

OK, E_INIT, E_HANDLE, E_KIND, E_LEN, E_CRYPTO, E_FULL, E_RNG, E_ARG, E_LOCK = 0, -1, -2, -3, -4, -5, -6, -7, -8, -9
ERRORS = {E_INIT: "init failed", E_HANDLE: "unknown or zeroized handle", E_KIND: "wrong secret kind",
          E_LEN: "bad length", E_CRYPTO: "cryptographic check failed", E_FULL: "vault full", E_RNG: "OS RNG failed",
          E_ARG: "bad argument", E_LOCK: "page locking (mlock) refused: Z3 cannot be met"}
K_SS, K_PRK, K_KEY, K_PFX, K_REKEY, K_KEMSEED, K_DSASEED = 1, 2, 3, 4, 5, 6, 7
EK_LEN, CT_LEN, PK_LEN, SIG_LEN = 1184, 1088, 1952, 3309

_u64, _sz, _p, _i32 = ctypes.c_uint64, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_int32
_SIGS = {
    "zv_init": [], "zv_free": [_u64], "zv_kind": [_u64], "zv_stats": [ctypes.POINTER(_u64), _sz],
    "zv_kem_generate": [ctypes.POINTER(_u64), _p, _sz],
    "zv_kem_encaps": [_p, _sz, ctypes.POINTER(_u64), _p, _sz],
    "zv_kem_decaps": [_u64, _p, _sz, ctypes.POINTER(_u64)],
    "zv_dsa_generate": [ctypes.POINTER(_u64), _p, _sz],
    "zv_dsa_sign": [_u64, _p, _sz, _p, _sz, _p, _sz],
    "zv_dsa_verify": [_p, _sz, _p, _sz, _p, _sz, _p, _sz],
    "zv_extract": [_p, _sz, _u64, _u64, _u64, ctypes.POINTER(_u64)],
    "zv_expand": [_u64, _p, _sz, _u64, ctypes.POINTER(_u64)],
    "zv_finmac": [_u64, _p, _sz, _p, _sz, _p, _sz],
    "zv_sid": [_u64, _p, _sz, _p, _sz],
    "zv_seal": [_u64, _u64, _u64, _p, _sz, _p, _sz, _p, _sz],
    "zv_open": [_u64, _u64, _u64, _p, _sz, _p, _sz, _p, _sz],
    # R7 (O-6 key custody)
    "zv_dsa_public": [_u64, _p, _sz],
    "zv_state_mac": [_u64, _p, _sz, _p, _sz],
    "zv_zgk1_seal": [_u64, _p, _sz, ctypes.c_uint8, ctypes.c_uint8, ctypes.c_uint8, _p, _sz],
    "zv_zgk1_open": [_p, _sz, _p, _sz, ctypes.POINTER(_u64), _p, _sz],
}
ZGK1_LEN = 161
_lib = None


class VaultError(RuntimeError):
    pass


def lib_path():
    return os.environ.get("ZPQC_VAULT_LIB") or DEFAULT_LIB


def lib():
    global _lib
    if _lib is None:
        p = lib_path()
        if not os.path.isfile(p):
            raise VaultError("vault library not found: %s (build native/zvault or set ZPQC_VAULT_LIB)" % p)
        L = ctypes.CDLL(p)
        for name, args in _SIGS.items():
            f = getattr(L, name)
            f.argtypes, f.restype = args, _i32
        rc = L.zv_init()
        if rc != OK:
            raise VaultError("vault init: %s (rc %d)" % (ERRORS.get(rc, "?"), rc))
        _lib = L
    return _lib


def check(rc, what):
    if rc != OK:
        raise VaultError("%s: %s (rc %d)" % (what, ERRORS.get(rc, "?"), rc))


def stats():
    out = (_u64 * 9)()
    check(lib().zv_stats(out, 9), "stats")
    keys = ("arena_addr", "arena_len", "stack_addr", "stack_len", "slots_in_use", "vault_thread_heap_allocs", "ops",
            "slot_capacity", "init_rc")
    return dict(zip(keys, list(out)))


class Secret:
    """Opaque handle to a secret held in the vault. There is no way to read the bytes back."""
    __slots__ = ("h", "kind")

    def __init__(self, h, kind):
        self.h, self.kind = h, kind

    def zeroize(self):
        if self.h:
            h, self.h = self.h, 0
            lib().zv_free(h)

    @property
    def alive(self):
        return bool(self.h)

    def __del__(self):  # safety net; protocol code zeroizes explicitly
        try:
            self.zeroize()
        except Exception:  # noqa: BLE001  (interpreter shutdown)
            pass

    def __repr__(self):
        return "<Secret kind=%d %s>" % (self.kind, "live" if self.h else "zeroized")


def handle(s, kind):
    if not isinstance(s, Secret) or not s.h:
        raise VaultError("secret already zeroized")
    if s.kind != kind:
        raise VaultError("wrong secret kind")
    return s.h


def new_handle():
    return _u64(0)
