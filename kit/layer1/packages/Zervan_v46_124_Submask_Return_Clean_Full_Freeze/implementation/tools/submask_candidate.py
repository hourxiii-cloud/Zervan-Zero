"""Compiled, full-return submask operation; not the recovered native modulus.

Positions are LSB-indexed. This preserves the legacy remask() interface and
result keys. Compile a layout once to avoid validating and sorting unchanged
mask metadata for every raw word. No raw input or output field is discarded.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator

from tools.scoped_state_math import unsigned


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
        return dict(
            standing="DEVELOPMENTAL_BRANCH_ONLY",
            baseline_units=self.baseline,
            source_ref=source_ref,
            raw=raw,
            raw_width=self.width,
            old_positions=list(self.active),
            removed_positions=list(self.removed),
            exposed_positions=list(self.exposed),
            new_positions=list(self.new),
            old_selected=old_selected,
            new_selected=new_selected,
            old_active_width=len(self.active),
            new_active_width=len(self.new),
            active_width_change=len(self.new) - len(self.active),
            removed_value=removed_value,
            exposed_value=exposed_value,
            created_raw_bits=0,
            recovered_original_modulus=False,
        )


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
