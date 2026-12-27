#!/usr/bin/env python3
"""Check only the integer arithmetic cited in the v47.2 source claim."""
capacity = 124 ** 3
occupied = 1_306_824
vacant = 599_800
assert capacity == 1_906_624
assert occupied + vacant == capacity
assert capacity + 1 == 1_906_625
assert 32 + 14 + 14 + 2 + 2 == 64
for n in (0, occupied, capacity):
    assert n + (capacity - n) == capacity
print("PASS: 124^3 = 1,906,624; occupied + vacant equals capacity.")
print("PASS: inclusive count domain has 1,906,625 possible integers.")
print("PASS: staged inventory equation sums to 64 units.")
print("LIMIT: the identity check does not qualify spatial placement or physical telemetry.")
