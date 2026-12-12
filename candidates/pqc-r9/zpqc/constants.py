"""ZERVAN PQC R3 — constants. Single suite, no negotiation, no classical elliptic-curve algorithms (R3 A1, R3.1, R3.2)."""

VERSION = 0x0004  # R7: M1 carries the O-6 link binding (0x0003 = R3..R6)
SUITE = 0x0001  # ML-KEM-768 / ML-DSA-65 / AES-256-GCM / HKDF-SHA-384 / SHA-384
REGISTERED_SUITES = (SUITE,)  # exactly one entry (A1.7 runtime enforcement)

LABEL = "ZERVAN-PQC-R3 "

# Primitive sizes (FIPS 203 / FIPS 204)
MLDSA65_PK = 1952
MLDSA65_SIG = 3309
MLKEM768_EK = 1184
MLKEM768_CT = 1088
MLKEM_SS = 32
KID = 48
LINK_BIND = 48  # R7 / O-6: SHA-384(label 'link bind', lp(ISSUE hash), lp(link_id), u32(epoch))
NONCE = 32
FIN = 48
SESSION_ID = 16
TAG = 16

# Frozen Genesis Rev-B full fill (read-only; never changed by this package)
ENVELOPE = 512
TRANSACTIONS = 4
TRANSACTION_BYTES = 128
SLOTS = 128
SLOT_BYTES = 4
TURNOVER_SLOT = 127
IDENTITY = 127
PAYLOAD = 381
TURNOVER = 4
MOVEMENT_HZ = 1542.0
REVOLUTION_HZ = 48.1875
SLOT_SECONDS = 1.0 / REVOLUTION_HZ

# Profile E data envelope (R3 A1.3, R3.1 C1)
WIRE_SEQ = 8
CIPHERTEXT_E = PAYLOAD - WIRE_SEQ - TAG  # 357
INNER_HDR = 3
USABLE_E = CIPHERTEXT_E - INNER_HDR  # 354
FRAG_HDR_IN = 9  # msg_type u8, epoch u32, frag_idx u16, frag_cnt u16 (R3.3 E1)
FRAG_CHUNK_IN = USABLE_E - FRAG_HDR_IN  # 345
PROFILE_I_ENABLED = False  # disabled in code until I-1..I-5 pass and Human Gate approves

# Pre-session control envelope
CTL_TYPE = 0xC1
HS_ID = 8
CTL_HDR = 16  # ctl_type, msg_type, hs_id 8, frag_idx, frag_cnt, chunk_len (R3.3 E1)
CTL_CHUNK = PAYLOAD - CTL_HDR  # 365
MAX_MSG = 8192
MAX_FRAGS = 22

# Record types (inner plaintext)
REC_DATA = 0x01
REC_REKEY = 0x02
REC_CLOSE = 0x03
REC_AUTH_REFRESH = 0x04
REC_READY = 0x05
REC_READY_ACK = 0x06
REC_TIMING = 0x07  # R9: Chronos inter-node timing probe (W1); carried inside the AEAD payload like any record
TIMING_MAX = 96  # bytes of TIMING data; one record, no fragmentation needed (USABLE_E = 354)

# Handshake / rekey message types
M1, M2, M3 = 0x01, 0x02, 0x03
RK1, RK2, RK3 = 0x11, 0x12, 0x13

# Limits and timers (proposals; R3.2 C7 — Human Gate sets final values after measurement)
REKEY_TRIGGER_SEQ = 2 ** 20
HARD_STOP_SEQ = 2 ** 21
REKEY_TRIGGER_SECONDS = 3600.0
REPLAY_WINDOW = 64
DESYNC_FAILURES = 48
POLL_ENVELOPES = 48
POLL_SECONDS = 1.0
T_MSG = 5.0
T_HS = 15.0
T_RK = 15.0
T_RK_TOTAL = 3 * T_RK  # R3.4 F8-B whole-rekey deadline
RK_RETRY_BACKOFF = T_RK  # implementation choice: retry only after the peer's own D2 bound can have expired
MAX_PARTIAL_M1 = 4
T_SUSPEND = 5.0
T_SKEW = 30.0
REPLAY_CACHE_SECONDS = 60.0
T_READY_I = 5.0
T_READY_R = 10.0
BEACON_EVERY = 4
DRAIN_ENVELOPES = 64
DRAIN_SECONDS = 1.0
MAX_REKEY_FAILS = 3
HS_RATE_LIMIT = 4
HS_RATE_WINDOW = 60.0
MAX_AUTH_REF = 256
MAX_SCOPE = 256
