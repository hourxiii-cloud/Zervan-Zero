# v47.5 Canon Preparation — Complete Review Map

**Status:** candidate for current Canon review · **Authority:** NONE · **Human Gate:** ACTIVE  
**Canon mutation / Git stage / commit / push:** NONE

This handoff joins the existing v47.3 review candidate, its v47.4 pipe/cavern clarification, and v47.5's separated bit-budget and rotating-buffer update. Parent archives are included byte-for-byte in `EVIDENCE/`; the staging deltas are additive and reviewable. The package does not claim that this candidate is already canon or that unresolved bindings have passed.

## Current allocation map

| Account / region | Allocation | Current interpretation |
|---|---:|---|
| Full unit inventory | 64 | Conserved total |
| Pipe conduit | 32 | Includes the two opposing four-unit cyclonic operating groups; eight positions are not additional units |
| Outside loops | 14 + 14 | Existing two-loop allocation |
| Free-space cardinal pair units | 2 E/W + 2 N/S | Four already-inventoried units; opposing travel per axis; report to `C/C1-Open Space` |
| Pipe reference | C/C2 | Constrained in/out piston exchange returns to the central negative-space reference and reverses outward on the next phase |
| Cavern map | XYZ / six directions | E/W, N/S, up/down echo returns; measured envelope and comparison with the last pass remain open |

Inventory check: `32 + 14 + 14 + 2 + 2 = 64`.

The old “32 per flank” schematic caption conflicts with the direct two-groups-of-four specification. This candidate follows the direct four-unit group instruction and keeps the caption discrepancy visible for Human Gate resolution.

## Current bit-accounting map

| Account | Amount | Treatment |
|---|---:|---|
| Synthetic submask projection | 8 exposed positions | Full return retained; not newly created payload bits |
| Dictionary/recompute overhead | +16 bit-equivalent units | Dedicated overhead credit, rotated across Objects, Objects-in-Space, and Data-as-Space; hash/ECC performance benchmark still open |
| Subnet reserve | +16 bits | Independent subnet allocation, never consumed by the overhead rotation |

For every pass, each of the 16 overhead positions is assigned once using `owner(i,p)=(i+p) mod 3`. Counts are 6/5/5 and the six-count share rotates O → OS → DS. Over three passes every position visits all three views. No single aggregate “+32 throughput” or `+24` mixed-unit claim is made.

## Canon-review gates still open

1. Bind all 64 existing unit IDs to roles and coordinates; explicitly bind the eight pipe operating positions inside the 32 conduit inventory.
2. Resolve or replace the stale “32 per flank” diagram caption before promotion.
3. Bind the 16 subnet-reserve bits to concrete fields and demonstrate the submask/full-return mapping in its implementation.
4. Benchmark hash/ECC reuse against recomputation, including changed-input invalidation and full-result equality.
5. Specify acoustic ping/return timing and coordinate extraction, then compare measured cavern XYZ coverage with the previous fast pass. Existing `−25 km` labels are source labels, not measurements.
6. Refresh the current Canon head in Codespaces/Bash, run the selected integration checks, and present the exact diff to the Human Gate.

The arithmetic test in `verification/verify_rotating_budget.py` validates only the allocation schedule. It does not establish sensor performance, acoustic range, a physical pump, or production bit-rate improvement.
