# Pipe–Cavern Acoustic Geometry Update — v47 Candidate

**Standing:** Qualified staged delta; package updated additively  
**Authority:** NONE  
**Canon promotion:** NONE  
**Human Gate:** ACTIVE  
**Source status:** User-supplied v47 schematic and in-channel clarification  
**Qualification boundary:** Geometry, arithmetic, package integrity; no physical acoustic performance established

## Change qualified

The acoustic path has two different spatial regimes:

1. **Constricted pipe / C/C2:** a piston is flanked by two cyclonic swarms of four units each. The swarms rotate in opposite directions and carry opposing OUT and IN phases. The drawing encodes their relation as `+ω / OUT` and `−ω / IN`; the viewing-end convention that would assign absolute clockwise/counterclockwise labels is unspecified. The two four-unit groups are a grouping of existing inventory, not an eight-unit increase. Their exact parent allocation within the stated pipe inventory is not identified in the source, so it remains an open allocation detail.
2. **Cavern:** a separate open-volume return map resolves OUT, IN, UP, and DOWN. The confined pipe is not assigned free-space wavelength behavior.

Full echo return, the +8-bit return submask, dictionary update +32, and the stated 32:1 conduit reference are retained as distinct labels. `+32` is a dictionary update, not a measured bit rate or acoustic gain. The +8-bit field does not by itself specify sampling frequency or throughput.

The four N/S/E/W free-space units remain already inventoried and report to C/C1 open space. They are outside the C/C2 pipe. The 64-unit inventory is not increased by this delta.

## Numerical qualification

- `124^3 = 1,906,624` cells — verified.
- From the preceding v46.1 ledger, `1,306,824 + 599,800 = 1,906,624` — verified for that ledger's values.
- The newly supplied v47 schematic labels source `1,308,824` and residual vacant `599,800`. These sum to `1,908,624`, which is 2,000 above the stated capacity. Holding the capacity and new source count fixed yields `1,906,624 − 1,308,824 = 597,800` vacant cells. The v47 source count is not silently merged with the v46.1 ledger; reconciliation remains open.
- The schematic's `+1,906,625 domain states passed` matches the number of integer count values in `[0, 1,906,624]` only if endpoints are inclusive. The source does not provide a test log or define the state-domain encoding, so the word `passed` is not independently qualified.
- `91.5 + 30 = 121.5 m` and `91.5 − 30 = 61.5 m` — arithmetic verified. These are parameter-derived spans, not physical measurements.
- A measured acoustic range requires calibrated propagation speed `c` and echo delay `Δt` (e.g. `r = cΔt/2` under the stated round-trip geometry). No new range is inferred from +8 or +32. The `−25 km` label remains a legacy/reference floor, not a newly validated range.
- Two swarms × four units = eight assigned positions. Count neutrality holds only as a grouping of existing pipe assets; the source does not identify which eight parent asset IDs.

## Qualification result

**Qualified for additive staging and ship-package inclusion as a geometry/coding delta.** The update preserves the prior frozen package as an exact nested baseline and adds the new diagram and this qualification record. It does not modify Canon, repository refs, or the prior freeze.

**Open before broader promotion:** reconcile the v47 source/vacant ledger pair; define the inclusive domain-state encoding and provide the referenced pass evidence; map the eight swarm positions to existing in-pipe inventory; supply physical sensor/timing calibration before claiming acoustic range, wavelength, gain, or throughput.

## Provenance and scope

The parent capture is `Zervan_Flow_Submask_Worktree_Clean_Full_Freeze_2026-10-10.zip`; its detached receipt is preserved outside this additive delta and its archive bytes are embedded unchanged. The v47 screenshot was supplied inline as `IMG_9931.jpeg`; a local source image was unavailable for byte hashing, so no source-image digest is claimed. The updated SVG/HTML and qualification report are hashed in the package manifest and detached receipt.
