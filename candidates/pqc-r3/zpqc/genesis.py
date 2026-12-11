"""Genesis Rev-B envelope serialization (read-only use of the frozen layout).
128 slots x 4 B. Slots 0..126: [1 B identity][3 B payload]. Slot 127: 4 B turnover word.
T1..T3 = 32 data slots each; T4 = 31 data slots + turnover slot 127 (frozen Skyfall R2 model REV_B layout)."""
from . import constants as C


def pack(identity: bytes, payload: bytes, turnover: bytes) -> bytes:
    if len(identity) != C.IDENTITY or len(payload) != C.PAYLOAD or len(turnover) != C.TURNOVER:
        raise ValueError("allocation violated")
    out = bytearray(C.ENVELOPE)
    for s in range(C.TURNOVER_SLOT):
        o = s * C.SLOT_BYTES
        out[o] = identity[s]
        out[o + 1:o + 4] = payload[3 * s:3 * s + 3]
    o = C.TURNOVER_SLOT * C.SLOT_BYTES
    out[o:o + 4] = turnover
    return bytes(out)


def unpack(env: bytes):
    if len(env) != C.ENVELOPE:
        raise ValueError("envelope size")
    ident = bytearray(C.IDENTITY)
    pay = bytearray(C.PAYLOAD)
    for s in range(C.TURNOVER_SLOT):
        o = s * C.SLOT_BYTES
        ident[s] = env[o]
        pay[3 * s:3 * s + 3] = env[o + 1:o + 4]
    o = C.TURNOVER_SLOT * C.SLOT_BYTES
    return bytes(ident), bytes(pay), bytes(env[o:o + 4])


def transactions(env: bytes):
    """Split into the 4 x 128 B transactions (T1..T4)."""
    return [env[i * C.TRANSACTION_BYTES:(i + 1) * C.TRANSACTION_BYTES] for i in range(C.TRANSACTIONS)]


def per_transaction_budget():
    """Bits per transaction implied by this serialization, for comparison with the frozen model."""
    res = []
    for t in range(C.TRANSACTIONS):
        slots = range(t * 32, (t + 1) * 32)
        ident = sum(8 for s in slots if s != C.TURNOVER_SLOT)
        pay = sum(24 for s in slots if s != C.TURNOVER_SLOT)
        turn = sum(32 for s in slots if s == C.TURNOVER_SLOT)
        res.append({"identity_bits": ident, "payload_bits": pay, "turnover_bits": turn})
    return res
