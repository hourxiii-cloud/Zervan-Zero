#!/usr/bin/env python3
"""Check only the staged cardinal inventory arithmetic and pair structure."""
from dataclasses import dataclass

@dataclass(frozen=True)
class Slot:
    axis: str
    direction: int
    destination: str
    inventoried: bool = True

slots = [
    Slot("EW", +1, "C/C1-Open Space"), Slot("EW", -1, "C/C1-Open Space"),
    Slot("NS", +1, "C/C1-Open Space"), Slot("NS", -1, "C/C1-Open Space"),
]
assert len(slots) == 4
assert all(s.inventoried for s in slots)
assert sum(1 for s in slots if s.axis == "EW") == 2
assert sum(1 for s in slots if s.axis == "NS") == 2
assert {s.direction for s in slots if s.axis == "EW"} == {-1, +1}
assert {s.direction for s in slots if s.axis == "NS"} == {-1, +1}
assert {s.destination for s in slots} == {"C/C1-Open Space"}
assert 32 + 14 + 14 + len(slots) == 64
assert 64 + 0 == 64
print("PASS: 64 total; four existing cardinal units; opposing pair on each axis; common C/C1-Open Space return")
print("LIMIT: symbolic slots only; no real unit IDs, geometry, movement, or runtime routing tested")
