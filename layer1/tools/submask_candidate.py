"""Compiled, full-return submask operation; not the recovered native modulus.

Positions are LSB-indexed. This preserves the legacy remask() interface and
result keys. Compile a layout once to avoid validating and sorting unchanged
mask metadata for every raw word. No raw input or output field is discarded.
"""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Iterable, Iterator

from tools.scoped_state_math import unsigned


class FrozenPositions(tuple):
    """Immutable JSON-array-compatible positions with legacy list equality."""

    __slots__ = ()

    def __eq__(self, other):
        if isinstance(other, (list, tuple)):
            return tuple.__eq__(self, tuple(other))
        return NotImplemented

    def __ne__(self, other):
        equal = self.__eq__(other)
        return NotImplemented if equal is NotImplemented else not equal

    __hash__ = tuple.__hash__


def _freeze_value(value):
    if isinstance(value, FrozenPositions):
        return value
    if isinstance(value, list):
        return FrozenPositions(_freeze_value(item) for item in value)
    if isinstance(value, tuple):
        return FrozenPositions(_freeze_value(item) for item in value)
    if isinstance(value, dict):
        return FrozenRecord(value)
    return value


def _thaw_value(value):
    if isinstance(value, FrozenRecord):
        return value.to_dict()
    if isinstance(value, Mapping):
        return {key: _thaw_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw_value(item) for item in value]
    return value


def _canonical_bytes(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _validate_return_payload(payload):
    required = {
        "standing", "baseline_units", "source_ref", "raw", "raw_width",
        "old_positions", "removed_positions", "exposed_positions", "new_positions",
        "old_selected", "new_selected", "old_active_width", "new_active_width",
        "active_width_change", "removed_value", "exposed_value", "created_raw_bits",
        "recovered_original_modulus",
    }
    if type(payload) is not dict or set(payload) != required:
        raise ValueError("invalid complete return payload fields")
    if payload["standing"] != "DEVELOPMENTAL_BRANCH_ONLY":
        raise ValueError("invalid return standing")
    if type(payload["baseline_units"]) is not int or payload["baseline_units"] != 124:
        raise ValueError("invalid baseline units")
    if type(payload["source_ref"]) is not str or not payload["source_ref"].strip():
        raise ValueError("raw source attribution required")
    raw, width = payload["raw"], payload["raw_width"]
    if type(raw) is not int or raw < 0 or type(width) is not int or width <= 0 or raw.bit_length() > width:
        raise ValueError("invalid raw word or width")
    position_keys = ("old_positions", "removed_positions", "exposed_positions", "new_positions")
    positions = {}
    for key in position_keys:
        values = payload[key]
        if not isinstance(values, (list, tuple)):
            raise ValueError("positions must be immutable or JSON-array values")
        if any(type(i) is not int or i < 0 or i >= width for i in values):
            raise ValueError("position outside raw input")
        if list(values) != sorted(set(values)):
            raise ValueError("positions must be unique and ascending")
        positions[key] = set(values)
    old = positions["old_positions"]
    removed = positions["removed_positions"]
    exposed = positions["exposed_positions"]
    new = positions["new_positions"]
    if len(removed) != 4 or len(exposed) != 8 or not removed <= old or exposed & old:
        raise ValueError("invalid four-out/eight-exposed layout")
    if new != (old - removed) | exposed:
        raise ValueError("new positions do not match the declared mask transform")
    expected_widths = (len(old), len(new), len(new) - len(old))
    actual_widths = (payload["old_active_width"], payload["new_active_width"],
                     payload["active_width_change"])
    if any(type(value) is not int for value in actual_widths) or actual_widths != expected_widths:
        raise ValueError("active width metadata mismatch")
    expected_values = (_packed(raw, tuple(sorted(old)),), _packed(raw, tuple(sorted(new))),
                       _packed(raw, tuple(sorted(removed))), _packed(raw, tuple(sorted(exposed))))
    actual_values = (payload["old_selected"], payload["new_selected"],
                     payload["removed_value"], payload["exposed_value"])
    if any(type(value) is not int for value in actual_values) or actual_values != expected_values:
        raise ValueError("selected value does not match raw word and positions")
    if type(payload["created_raw_bits"]) is not int or payload["created_raw_bits"] != 0:
        raise ValueError("raw bits may not be reported as created")
    if type(payload["recovered_original_modulus"]) is not bool or payload["recovered_original_modulus"]:
        raise ValueError("original modulus recovery is not established")


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


class FrozenRecord(Mapping):
    """Immutable return mapping with a tamper-evident portable envelope.

    All stored values are immutable. Nested arrays remain JSON arrays through
    FrozenPositions. to_dict() returns a detached editable copy; to_envelope()
    produces bytes with a SHA-256 payload digest for controlled handoff.
    """

    __slots__ = ("__data",)

    def __init__(self, fields):
        if type(fields) is not dict:
            raise TypeError("return fields must be a dict")
        frozen = {key: _freeze_value(value) for key, value in fields.items()}
        object.__setattr__(self, "_FrozenRecord__data", MappingProxyType(frozen))

    def __setattr__(self, name, value):
        raise TypeError("frozen return record")

    def __delattr__(self, name):
        raise TypeError("frozen return record")

    def __getitem__(self, key):
        return self.__data[key]

    def __iter__(self):
        return iter(self.__data)

    def __len__(self):
        return len(self.__data)

    def __eq__(self, other):
        if isinstance(other, Mapping):
            return self.to_dict() == _thaw_value(other)
        return NotImplemented

    def __ne__(self, other):
        equal = self.__eq__(other)
        return NotImplemented if equal is NotImplemented else not equal

    def to_dict(self):
        """Return a detached mutable copy; edits cannot alter this record."""
        return {key: _thaw_value(value) for key, value in self.__data.items()}

    def canonical_bytes(self):
        """Canonical payload bytes for hashing, logging, or controlled handoff."""
        return _canonical_bytes(self.to_dict())

    @property
    def sha256(self):
        """SHA-256 digest of the current immutable payload."""
        return hashlib.sha256(self.canonical_bytes()).hexdigest()

    @property
    def sha512(self):
        """SHA-512 digest of the current immutable payload."""
        return hashlib.sha512(self.canonical_bytes()).hexdigest()

    def to_envelope(self):
        """Export immutable bytes with SHA-256 and SHA-512 payload digests."""
        payload = self.to_dict()
        _validate_return_payload(payload)
        canonical_payload = _canonical_bytes(payload)
        return _canonical_bytes({"schema": "zervan-return-record/v1",
                                 "sha256": hashlib.sha256(canonical_payload).hexdigest(),
                                 "sha512": hashlib.sha512(canonical_payload).hexdigest(),
                                 "payload": payload})

    @classmethod
    def from_envelope(cls, envelope):
        """Verify a portable envelope before rehydrating a frozen record."""
        if type(envelope) is not bytes or len(envelope) > 1_048_576:
            raise ValueError("bounded byte envelope required")
        try:
            parsed = json.loads(envelope.decode("utf-8"), object_pairs_hook=_unique_object)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("invalid return envelope") from exc
        if (type(parsed) is not dict or set(parsed) != {"schema", "sha256", "sha512", "payload"}
                or parsed["schema"] != "zervan-return-record/v1"
                or type(parsed["sha256"]) is not str or type(parsed["sha512"]) is not str
                or type(parsed["payload"]) is not dict):
            raise ValueError("invalid return envelope shape")
        canonical_payload = _canonical_bytes(parsed["payload"])
        actual256 = hashlib.sha256(canonical_payload).hexdigest()
        actual512 = hashlib.sha512(canonical_payload).hexdigest()
        if actual256 != parsed["sha256"] or actual512 != parsed["sha512"]:
            raise ValueError("return envelope digest mismatch")
        _validate_return_payload(parsed["payload"])
        return cls(parsed["payload"])


def indices(values, width):
    if type(values) not in (list, tuple):
        raise ValueError("explicit bit positions required")
    if any(type(i) is not int or i < 0 or i >= width for i in values):
        raise ValueError("position outside raw input")
    result = set(values)
    if len(result) != len(values):
        raise ValueError("duplicate bit position")
    return result


def _packed(raw: int, ordered_positions: tuple[int, ...]) -> int:
    """Gather selected source bits, using a shift for contiguous positions."""
    if not ordered_positions:
        return 0
    start = ordered_positions[0]
    if ordered_positions == tuple(range(start, start + len(ordered_positions))):
        return (raw >> start) & ((1 << len(ordered_positions)) - 1)
    value = 0
    for output, source in enumerate(ordered_positions):
        value |= ((raw >> source) & 1) << output
    return value


def selected_value(raw, positions):
    """Return selected bits packed in ascending source-position order."""
    return _packed(raw, tuple(sorted(positions)))


@dataclass(frozen=True, slots=True)
class SubmaskLayout:
    width: int
    baseline: int
    active: tuple[int, ...]
    removed: tuple[int, ...]
    exposed: tuple[int, ...]
    new: tuple[int, ...]

    def apply(self, raw, source_ref):
        raw = unsigned(raw)
        if self.width == 0 or raw.bit_length() > self.width:
            raise ValueError("positive width and representable value required")
        if type(source_ref) is not str or not source_ref.strip():
            raise ValueError("raw source attribution required")
        old_selected = _packed(raw, self.active)
        new_selected = _packed(raw, self.new)
        removed_value = _packed(raw, self.removed)
        exposed_value = _packed(raw, self.exposed)
        return FrozenRecord(dict(
            standing="DEVELOPMENTAL_BRANCH_ONLY",
            baseline_units=self.baseline,
            source_ref=source_ref,
            raw=raw,
            raw_width=self.width,
            old_positions=FrozenPositions(self.active),
            removed_positions=FrozenPositions(self.removed),
            exposed_positions=FrozenPositions(self.exposed),
            new_positions=FrozenPositions(self.new),
            old_selected=old_selected,
            new_selected=new_selected,
            old_active_width=len(self.active),
            new_active_width=len(self.new),
            active_width_change=len(self.new) - len(self.active),
            removed_value=removed_value,
            exposed_value=exposed_value,
            created_raw_bits=0,
            recovered_original_modulus=False,
        ))


def compile_layout(width, active, remove, expose, baseline=124) -> SubmaskLayout:
    """Validate immutable mask metadata once for repeated processing."""
    if type(baseline) is not int or baseline != 124:
        raise ValueError("this developmental branch fixes baseline at 124 units")
    width = unsigned(width)
    active_set, remove_set, expose_set = (
        indices(value, width) for value in (active, remove, expose)
    )
    if len(remove_set) != 4 or len(expose_set) != 8:
        raise ValueError("exactly four removed and eight exposed positions required")
    if not remove_set <= active_set:
        raise ValueError("removed positions must currently be active")
    if expose_set & active_set:
        raise ValueError("exposed positions must currently be masked out")
    active_tuple = tuple(sorted(active_set))
    remove_tuple = tuple(sorted(remove_set))
    expose_tuple = tuple(sorted(expose_set))
    new_tuple = tuple(sorted((active_set - remove_set) | expose_set))
    return SubmaskLayout(width, baseline, active_tuple, remove_tuple,
                         expose_tuple, new_tuple)


def remask(raw, width, active, remove, expose, source_ref, baseline=124):
    """Compatibility entry point; returns the complete legacy result record."""
    # Preserve legacy validation order for callers using the original API.
    if type(baseline) is not int or baseline != 124:
        raise ValueError("this developmental branch fixes baseline at 124 units")
    raw, width = unsigned(raw), unsigned(width)
    if width == 0 or raw.bit_length() > width:
        raise ValueError("positive width and representable value required")
    return compile_layout(width, active, remove, expose, baseline).apply(raw, source_ref)


def iter_remask(raw_values: Iterable[int], layout: SubmaskLayout,
                source_ref: str) -> Iterator[dict]:
    """Yield every complete result in input order; no compression or filtering."""
    for raw in raw_values:
        yield layout.apply(raw, source_ref)
