#!/usr/bin/env python3
"""Check the proposed 121 m ceiling arithmetic, not runtime enforcement."""
from decimal import Decimal

base = Decimal("91.5")
delta = Decimal("30.0")
cap = Decimal("121.0")
expanded = base + delta
compressed = base - delta
allowed = min(expanded, cap)
clipped = expanded - allowed

assert expanded == Decimal("121.5")
assert compressed == Decimal("61.5")
assert allowed == Decimal("121.0")
assert clipped == Decimal("0.5")
assert allowed <= cap
print("PASS: 91.5 + 30 = 121.5 m; the 121 m cap clips 0.5 m.")
print("PASS: 91.5 - 30 = 61.5 m, within the cap.")
print("LIMIT: arithmetic only; no runtime, physical, cube-map, or variance test.")
