# Pipe–Cavern Acoustic Geometry Update — v47.2

**Standing:** Qualified additive delta for ship-package review; inventory allocation remains unresolved  
**Authority:** NONE  
**Canon promotion:** NONE  
**Human Gate:** ACTIVE  
**Mutation lock:** ACTIVE  
**Source:** Latest user-provided v47.1 / v47.2 schematic and direct clarification  
**Qualification boundary:** Integer arithmetic, stated geometry relationships, and package integrity. No physical sensor performance is established.

## Latest model captured

- **Constricted pipe, C/C2:** piston-mode interaction. No free-space wavelength model is applied inside the constriction.
- **Two flanking swarms:** 32 units per flank (64 swarm allocations in total), operated as symmetric pairs with a 180° offset. Left flank is clockwise / OUT; right flank is counter-clockwise / IN. The drawing shows the two groups on opposite sides of the piston and labels direction relative to the displayed view.
- **Cavern:** a separate open-volume map. Non-sight return axes are OUT, IN, UP, and DOWN. This is distinct from in-pipe piston motion.
- **Existing cardinal units:** four existing units occupy the N/S/E/W free-space parameter and report to C/C1 open space. They are not added by this change.
- **Signal/coding labels retained:** full return, shared dictionary update +32, +8-bit submask, Intel/Counter, and mirror coupling. `+32` is a dictionary delta, not a bitrate or acoustic gain. An 8-bit submask does not establish sample rate or throughput.
- **Conduit reference:** 32:1 is preserved as a labeled model ratio; physical meaning/measurement basis is not supplied here.
- **Axial shift parameters:** 91.5 m baseline with ±30 m gives 121.5 m expanded and 61.5 m compressed. These are arithmetic outputs from stated inputs, not physical measurements.
- **−25 km:** retained only as a source/model label from the schematic. It is not a newly qualified acoustic range.

## Arithmetic checks

- `124 × 124 × 124 = 1,906,624` grid cells — passes.
- `1,306,824 + 599,800 = 1,906,624` — source plus residual equals capacity exactly.
- Inclusive integer domain `[0, 1,906,624]` has `1,906,625` values — passes as a count. This arithmetic does not substantiate a claim that a software test ran or passed.
- `91.5 + 30 = 121.5` and `91.5 − 30 = 61.5` — passes.
- Inventory count is **not** reconciled: 32 units × 2 flanks = 64 swarm allocations. The schematic also reports four existing cardinal units and a conserved total inventory of 64. If those are distinct simultaneous assignments, the total is 68; if they overlap, are time-shared, or are included by a different allocation rule, that rule and unit identities are absent. This package records the collision and does not add units or invent a resolution.
- `+32` and `+8 bits` do not determine a physical bit rate. No acoustic range, propagation velocity, echo-delay calibration, or sensor accuracy follows from the supplied counts alone.

## Qualification decision

**Qualified for additive ship-package inclusion as a geometry and accounting delta, with a blocking open item for inventory reconciliation before any claim of a fully allocated 64-unit model.** The prior v47 candidate is embedded byte-for-byte as the direct parent, and its own frozen parent remains nested within it. The v47.2 diagram and records are new files in a separate delta directory; prior package contents are preserved unchanged.

This is not Canon promotion, repository mutation, sensor execution, or validation of physical acoustic performance. The image is an illustrative schematic, not measurement telemetry.

## Provenance / chain of custody

The direct parent is `Zervan_Flow_Submask_Acoustic_v47_Qualified_Update_Candidate.zip`; this v47.2 package nests that exact archive and records its SHA-256. The previous v47 package in turn contains its exact frozen parent archive. The inline image was not accessible as a local file, so no digest of the image is claimed. The generated v47.2 diagram, qualification, manifest, and validation record are hashed in the detached package receipt.
