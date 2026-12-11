"""Frozen Genesis vTemporal.51.1.0 Rev-B figures (read-only use). Cross-checked against the frozen Skyfall R2
model REV_B by tests/test_reference.py (parsed, never executed)."""
from fractions import Fraction

ENVELOPE_BYTES = 512
ENVELOPE_BITS = 4096
TRANSACTIONS = 4
TRANSACTION_BYTES = 128
SLOTS = 128
SLOTS_PER_TRANSACTION = 32
SLOT_BYTES = 4
TURNOVER_SLOT = 127
IDENTITY_BYTES = 127   # one per data slot 0..126
PAYLOAD_BYTES = 381    # three per data slot 0..126
TURNOVER_BYTES = 4

MOVEMENTS_PER_REVOLUTION = 32
MOVEMENT_HZ = Fraction(1542)
REVOLUTION_HZ = MOVEMENT_HZ / MOVEMENTS_PER_REVOLUTION      # 48.1875
STROKE_HZ = REVOLUTION_HZ * 2                               # 96.375
TRANSACTION_HZ = REVOLUTION_HZ * TRANSACTIONS               # 192.75
PHASE_DEGREES = Fraction(360, MOVEMENTS_PER_REVOLUTION)     # 11.25

# Phase P01..P32. Quarters and anchors from the frozen REV_B transaction layouts.
QUARTERS = {"N": (1, 8), "E": (9, 16), "S": (17, 24), "W": (25, 32)}
CARDINALS = {"N": 1, "E": 9, "S": 17, "W": 25}
TRANSACTION_OF_QUARTER = {"N": "T1", "E": "T2", "S": "T3", "W": "T4"}
TRANSACTION_ORDER = ("T1", "T2", "T3", "T4")

# Stream identifiers (one envelope stream per direction; Human Gate decision 2026-12-11)
STREAM_AB = 0x01
STREAM_BA = 0x02
STREAMS = (STREAM_AB, STREAM_BA)
