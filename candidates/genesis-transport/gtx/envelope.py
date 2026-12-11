"""Rev-B envelope: 128 slots x 4 B. Slots 0..126 = [1 B identity][3 B payload]; slot 127 = 4 B turnover word.
Carried as four 128 B transactions T1..T4 (32 slots each; T4 holds the turnover slot)."""
from . import constants as C


def pack(identity: bytes, payload: bytes, turnover: bytes) -> bytes:
    for v, n in ((identity, C.IDENTITY_BYTES), (payload, C.PAYLOAD_BYTES), (turnover, C.TURNOVER_BYTES)):
        if not isinstance(v, (bytes, bytearray)) or len(v) != n:
            raise ValueError("allocation violated")
    out = bytearray(C.ENVELOPE_BYTES)
    for s in range(C.TURNOVER_SLOT):
        o = s * C.SLOT_BYTES
        out[o] = identity[s]
        out[o + 1:o + 4] = payload[3 * s:3 * s + 3]
    o = C.TURNOVER_SLOT * C.SLOT_BYTES
    out[o:o + 4] = turnover
    return bytes(out)


def unpack(env: bytes):
    if not isinstance(env, (bytes, bytearray)) or len(env) != C.ENVELOPE_BYTES:
        raise ValueError("envelope size")
    ident, pay = bytearray(C.IDENTITY_BYTES), bytearray(C.PAYLOAD_BYTES)
    for s in range(C.TURNOVER_SLOT):
        o = s * C.SLOT_BYTES
        ident[s] = env[o]
        pay[3 * s:3 * s + 3] = env[o + 1:o + 4]
    o = C.TURNOVER_SLOT * C.SLOT_BYTES
    return bytes(ident), bytes(pay), bytes(env[o:o + 4])


def split(env: bytes):
    if not isinstance(env, (bytes, bytearray)) or len(env) != C.ENVELOPE_BYTES:
        raise ValueError("envelope size")
    return {t: bytes(env[i * C.TRANSACTION_BYTES:(i + 1) * C.TRANSACTION_BYTES])
            for i, t in enumerate(C.TRANSACTION_ORDER)}


def join(parts: dict) -> bytes:
    if set(parts) != set(C.TRANSACTION_ORDER) or any(len(parts[t]) != C.TRANSACTION_BYTES for t in parts):
        raise ValueError("incomplete or malformed transactions")
    return b"".join(parts[t] for t in C.TRANSACTION_ORDER)


def budget():
    """Bits per transaction implied by this serialization (compared with frozen REV_B layouts)."""
    res = {}
    for i, t in enumerate(C.TRANSACTION_ORDER):
        slots = range(i * 32, (i + 1) * 32)
        res[t] = {"identity_bits": sum(8 for s in slots if s != C.TURNOVER_SLOT),
                  "payload_bits": sum(24 for s in slots if s != C.TURNOVER_SLOT),
                  "turnover_bits": sum(32 for s in slots if s == C.TURNOVER_SLOT)}
    return res
