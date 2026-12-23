"""Read-only byte intake. Hashes prove byte identity, not source authenticity."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from hashlib import sha256, sha512
from io import BytesIO
import mimetypes
from pathlib import Path
import re
import tempfile
from types import MappingProxyType
from typing import BinaryIO, Iterator, Mapping

CHUNK_BYTES = 1024 * 1024
SPOOL_MEMORY_BYTES = 8 * 1024 * 1024


class IntakeError(ValueError):
    pass


class SourceChangedError(IntakeError):
    pass


def _freeze(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    raise IntakeError(f"control input is not immutable JSON-like data: {type(value).__name__}")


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

    def __post_init__(self):
        if (type(self.byte_length) is not int or self.byte_length < 0
                or not isinstance(self.sha256_hex, str)
                or not re.fullmatch(r"[0-9a-f]{64}", self.sha256_hex)
                or not isinstance(self.sha512_hex, str)
                or not re.fullmatch(r"[0-9a-f]{128}", self.sha512_hex)):
            raise IntakeError("invalid captured length or digest format")
        if self.object_id != f"sha256:{self.sha256_hex}":
            raise IntakeError("object identity must equal captured SHA-256")
        if (self._payload is None) == (self._path is None):
            raise IntakeError("exactly one immutable payload or captured path is required")
        object.__setattr__(self, "control_inputs", _freeze(dict(self.control_inputs)))
        if self._payload is not None and not isinstance(self._payload, bytes):
            raise IntakeError("payload must be immutable bytes")

    @classmethod
    def from_bytes(cls, payload: bytes, *, display_name: str,
                   source_ref: str | None = None, source_system: str | None = None,
                   media_type: str | None = None, control_inputs=None):
        if not isinstance(payload, bytes):
            raise IntakeError("payload must be bytes")
        h256, h512 = sha256(payload).hexdigest(), sha512(payload).hexdigest()
        return cls(f"sha256:{h256}", display_name, source_ref, source_system,
                   media_type or mimetypes.guess_type(display_name)[0] or "application/octet-stream",
                   len(payload), h256, h512, control_inputs or {}, _payload=payload)

    @classmethod
    def from_path(cls, path: str | Path, *, source_system: str | None = None,
                  control_inputs=None):
        path = Path(path).resolve(strict=True)
        if not path.is_file():
            raise IntakeError("source must be a regular file")
        h256, h512, length = sha256(), sha512(), 0
        with path.open("rb") as stream:
            while chunk := stream.read(CHUNK_BYTES):
                length += len(chunk); h256.update(chunk); h512.update(chunk)
        d256, d512 = h256.hexdigest(), h512.hexdigest()
        return cls(f"sha256:{d256}", path.name, path.as_uri(), source_system,
                   mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                   length, d256, d512, control_inputs or {}, _path=path)

    @contextmanager
    def verified_stream(self) -> Iterator[BinaryIO]:
        """Verify the entire captured object before releasing any bytes."""
        h256, h512, length = sha256(), sha512(), 0
        with tempfile.SpooledTemporaryFile(max_size=SPOOL_MEMORY_BYTES, mode="w+b") as spool:
            source = BytesIO(self._payload) if self._payload is not None else self._path.open("rb")
            with source:
                while chunk := source.read(CHUNK_BYTES):
                    length += len(chunk); h256.update(chunk); h512.update(chunk); spool.write(chunk)
            if (length != self.byte_length or h256.hexdigest() != self.sha256_hex
                    or h512.hexdigest() != self.sha512_hex):
                raise SourceChangedError("captured source length or digest changed")
            spool.seek(0)
            yield spool
