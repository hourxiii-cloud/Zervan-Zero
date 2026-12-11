"""Authentication-first movement gate (rebased from the Nov 21 Genesis-Sextant AUTH-FIRST candidate).
HMAC-SHA-384 over a domain label, stream, link id, revolution, phase, nonce, the SHA-384 of the envelope actually
loaded in the stream, and the request's declared envelope hash (both bound, as in the Nov 21 candidate: tampering
with the envelope or with the declared hash fails authentication). The tag is checked FIRST; a malformed or unauthenticated request returns AUTHENTICATION and nothing more.
Only authenticated requests receive a specific reason. A denial changes no state.
Key: a provisioned per-stream link key (>= 32 B). It cannot come from the PQC session, because the PQC handshake
itself travels over this transport before any session key exists. Key custody is Human Gate item O-6.
Provisioning rule (R2 correction 2): every link has its own keys AND its own link id. The link id names the link in
every tag; it separates links only because their keys differ (a holder of a shared key can sign any id).
Replay (R2 correction 2): a sliding window of REPLAY_WINDOW nonces above the highest committed nonce; anything at or
below (highest - REPLAY_WINDOW) is REPLAY. Within the window every reuse is caught as before. Storage bound: the
used-nonce set holds at most 2 * REPLAY_WINDOW entries (pruned back to the window when it exceeds that)."""
import collections
import hashlib
import hmac
import struct
from dataclasses import dataclass

from . import constants as C

DOMAIN = b"ZERVAN-GTX-REVB-GATE-v1\x00"
LINK_ID_BYTES = 48
ENV_HASH_BYTES = 48
TAG_BYTES = 48
U64 = 1 << 64
REPLAY_WINDOW = 4096
AUDIT_KEEP = 4096  # bounded diagnostic history


@dataclass(frozen=True)
class Request:
    stream: int
    link_id: bytes
    revolution: int
    phase: int
    nonce: int
    env_hash: bytes
    tag: bytes


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str


def _uint(v, bound):
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < bound


def signed_bytes(stream, link_id, revolution, phase, nonce, actual_hash, env_hash) -> bytes:
    if stream not in C.STREAMS:
        raise ValueError("stream")
    if not isinstance(link_id, bytes) or len(link_id) != LINK_ID_BYTES:
        raise ValueError("link id")
    if not _uint(revolution, U64) or not _uint(nonce, U64):
        raise ValueError("unsigned field")
    if not _uint(phase, 33) or phase < 1:
        raise ValueError("phase must be P01..P32")
    for h in (actual_hash, env_hash):
        if not isinstance(h, bytes) or len(h) != ENV_HASH_BYTES:
            raise ValueError("digest format")
    return (DOMAIN + bytes([stream]) + link_id + struct.pack("!QBQ", revolution, phase, nonce) + actual_hash +
            env_hash)


def envelope_hash(env: bytes) -> bytes:
    return hashlib.sha384(env).digest()


class Signer:
    def __init__(self, key: bytes, link_id: bytes, stream: int):
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("key must be >= 32 bytes")
        self._key, self.link_id, self.stream = key, link_id, stream
        self.next_nonce = 0

    def sign(self, revolution, phase, env_hash, nonce=None) -> Request:
        """env_hash: SHA-384 of the envelope the signer is sending. The signer always uses its own stream and link id
        (R2 correction 2: no override; attack tests build their own requests with tests/testkeys.py)."""
        if nonce is None:
            nonce, self.next_nonce = self.next_nonce, self.next_nonce + 1
        msg = signed_bytes(self.stream, self.link_id, revolution, phase, nonce, env_hash, env_hash)
        return Request(self.stream, self.link_id, revolution, phase, nonce, env_hash,
                       hmac.digest(self._key, msg, "sha384"))


class Gate:
    def __init__(self, trusted_link_id: bytes, key: bytes, stream: int, valid_from: int = 0, valid_until: int = U64 - 1):
        if not isinstance(trusted_link_id, bytes) or len(trusted_link_id) != LINK_ID_BYTES:
            raise ValueError("trusted link id")
        if not isinstance(key, bytes) or len(key) < 32:
            raise ValueError("key length")
        if stream not in C.STREAMS:
            raise ValueError("stream")
        if not (_uint(valid_from, U64) and _uint(valid_until, U64)) or valid_from > valid_until:
            raise ValueError("validity window must be integers 0 <= valid_from <= valid_until < 2^64")
        self.trusted_link_id, self._key, self.stream = trusted_link_id, key, stream
        self.valid_from, self.valid_until = valid_from, valid_until
        self.used_nonces = set()
        self.highest = -1
        self.audit = collections.deque(maxlen=AUDIT_KEEP)

    def decide(self, revolution: int, phase: int, env_hash, req: Request) -> Decision:
        """revolution/phase: the stream's live position. env_hash: SHA-384 of the envelope loaded in the stream."""
        # 1. Authentication first. Nothing else is evaluated or revealed before it.
        try:
            expected = hmac.digest(self._key, signed_bytes(req.stream, req.link_id, req.revolution, req.phase,
                                                           req.nonce, env_hash, req.env_hash), "sha384")
            if not isinstance(req.tag, bytes) or not hmac.compare_digest(expected, req.tag):
                return Decision(False, "AUTHENTICATION")
        except (ValueError, TypeError, OverflowError, AttributeError, struct.error):
            return Decision(False, "AUTHENTICATION")
        # 2. Authenticated policy.
        if req.revolution != revolution or req.phase != phase:
            return Decision(False, "PHASE_MISMATCH")
        if req.link_id != self.trusted_link_id:
            return Decision(False, "IDENTITY")
        if env_hash is None or req.env_hash != env_hash:
            return Decision(False, "INTEGRITY")
        if req.stream != self.stream:
            return Decision(False, "DIRECTION")
        if not self.valid_from <= revolution <= self.valid_until:
            return Decision(False, "TIME")
        if req.nonce in self.used_nonces or req.nonce <= self.highest - REPLAY_WINDOW:
            return Decision(False, "REPLAY")
        return Decision(True, "ALLOW")

    def commit(self, req: Request):
        self.used_nonces.add(req.nonce)
        if req.nonce > self.highest:
            self.highest = req.nonce
        if len(self.used_nonces) > 2 * REPLAY_WINDOW:  # amortised pruning keeps memory bounded
            floor = self.highest - REPLAY_WINDOW
            self.used_nonces = {n for n in self.used_nonces if n > floor}
