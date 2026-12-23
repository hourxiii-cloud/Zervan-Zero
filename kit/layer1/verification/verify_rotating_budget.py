#!/usr/bin/env python3
"""Verify the abstract 16-unit buffer rotation; no hardware is exercised."""
from collections import Counter

VIEWS = ("O", "OS", "DS")
BUFFER_POSITIONS = tuple(range(16))
PASSES = tuple(range(3))
SUBNET_RESERVE = 16

def owner(position: int, pass_index: int) -> str:
    return VIEWS[(position + pass_index) % len(VIEWS)]

counts = {}
for p in PASSES:
    assigned = [owner(i, p) for i in BUFFER_POSITIONS]
    c = Counter(assigned)
    assert sum(c.values()) == 16
    assert sorted(c[v] for v in VIEWS) == [5, 5, 6]
    counts[p] = {v: c[v] for v in VIEWS}

extra_view = [max(counts[p], key=counts[p].get) for p in PASSES]
assert extra_view == ["O", "OS", "DS"]

for i in BUFFER_POSITIONS:
    assert {owner(i, p) for p in PASSES} == set(VIEWS)

assert SUBNET_RESERVE == 16  # independent account; not consumed by the rotation
assert sum(sum(row.values()) for row in counts.values()) == 48

print("PASS: 16 buffer positions; each pass distributes 6/5/5.")
print("PASS: extra position rotates O -> OS -> DS.")
print("PASS: every buffer position visits all 3 views over 3 passes.")
print("PASS: independent subnet reserve remains 16.")
