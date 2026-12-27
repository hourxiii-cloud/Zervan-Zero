"""Read-only intake and verified handoff helpers.
This module captures source identity claims and exact-byte integrity metadata.
It does not parse, normalize, smooth, classify, or otherwise transform data.
"""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256, sha512
from io import BytesIO
import mimetypes
from pathlib import Path
import tempfile
from types import MappingProxyType
from typing import BinaryIO, Iterator, Mapping
import json

CHUNK_BYTES = 1024 * 1024
SPOOL_MEMORY_BYTES = 8 * 1024 * 1024

class IntakeError(ValueError):
    """Raised when intake inputs are invalid or fail integrity checks."""

class SourceChangedError(IntakeError):
    """Raised when a file differs from its captured intake snapshot."""

@dataclass(frozen=True, slots=True)
class IntakeObject:
    object_id: str
    display_name: str
    source_ref: str | None
    source_system: str | None
    media_type: str
    byte_length: int
    sha256_hex: str
    sha512_hex: str
    control_inputs: Mapping[str, object] = field(default_factory=dict)
    _payload: bytes | None = field(default=None, repr=False, compare=False)
    _path: Path | None = field(default=None, repr=False, compare=False)

    @classmethod
    def from_bytes(cls, payload: bytes, *, display_name: str) -> "IntakeObject":
        if not isinstance(payload, bytes):
            raise IntakeError("payload must be bytes")
        h256 = sha256(payload).hexdigest()
        h512 = sha512(payload).hexdigest()
        return cls(
            object_id=f"sha256:{h256}", display_name=display_name,
            source_ref=None, source_system=None, media_type="application/octet-stream",
            byte_length=len(payload), sha256_hex=h256, sha512_hex=h512, _payload=payload
        )

    @contextmanager
    def verified_stream(self) -> Iterator[BinaryIO]:
        if self._payload is not None:
            if len(self._payload) != self.byte_length:
                raise SourceChangedError("In-memory payload length altered.")
            with BytesIO(self._payload) as stream:
                yield stream
