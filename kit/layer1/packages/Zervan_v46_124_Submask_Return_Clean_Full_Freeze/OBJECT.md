# Zervan v46 — 124 Submask Return

**Standing:** CLEAN_FULL_FREEZE; developmental staged object. **Canonical:** false. **Authority:** none. **Human gate:** active. **No Compression Out:** active.

## Frozen computation

Input raw word: `124` (16-bit fixture). The declared fixture keeps baseline `124` units and uses active positions 0–7, removes positions 0–3, exposes positions 8–15, and yields new active positions 4–15. Positions are LSB-indexed.

```text
raw                         = 124 = 0x007C
old 8-bit projection        = 124
removed low quartet         = 12
exposed upper eight bits    = 0
new 12-bit projection X     = 124 >> 4 = 7
reconstruction              = (7 << 4) | 12 = 124
created raw bits            = 0
```

**Return:** `X = 7` for the new projection; the removed value `12` remains in the complete return so the original raw word reconstructs exactly.

## Qualification boundary

This return is mathematically correct for the declared synthetic 16-bit layout and raw input 124. It does not claim the native modulus, a physical sensor/Drone mapping, a fluid-unit encoding, canon promotion, or system-wide performance. The 124-unit lattice baseline is distinct from register width. The preserved source package and test results are included for replay.
