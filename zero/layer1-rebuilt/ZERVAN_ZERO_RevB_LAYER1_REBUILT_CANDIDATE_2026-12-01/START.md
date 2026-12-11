# ZERVAN ZERO — Layer 1 Rebuilt Candidate

**Baseline:** Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline  
**Human Gate:** AJ (sole authority)  
**Base:** exact frozen Zero `c2658a1fbea43caf8c9c585b46f61ea80e7dcca9cbbf3633844e4a15a30fdc48`  
**Status:** REBUILT CANDIDATE — pending Human Gate freeze  
**Canon promotion:** None

## Purpose

This rebuild replaces the earlier Layer 1 candidate so Layer 1 is complete in one package. It preserves the already-qualified observer/module/middleware spine and resolves the prior middleware-admission / relational-flow admission exclusion without modifying frozen Zero.

## Provenance components

1. `01_Consolidated_Through_INK_R2.zip` — exact frozen INK R2 bytes.
2. External frozen dependency `Zervan_Flow_Submask_Worktree_Clean_Full_Freeze_2026-10-10.zip` (`b7f4fd98…6b07`) — provenance anchor for the inherited admission/flow-math family. It is hash-pinned and required by the verifier, but not duplicated inside Layer 1.

## Integration rule

The active spine remains **vTemporal.48.1.3**. Inherited component identities remain distinct:
- Middleware source release: **vTemporal.42.5.4**
- Relational flow-math source release: **vTemporal.47.8.0**, retaining its recorded v42.5.4 originating-candidate lineage

No inherited component is relabeled as v48.1.3. The v48.1.3 canonical entry and component registry explicitly bind those inherited surfaces.

## Verification

Run:

`python -I -B verify_layer1.py --zero <exact frozen Zero zip> --flow-source <exact frozen Flow/Submask zip>`

The verifier checks package integrity, exact component pins, the frozen Zero and Zero verifier, INK R2, the Flow/Submask source freeze, observer/module/middleware harnesses, middleware admission, flow-math admission, and the qualified regression set.

## Exclusions

Only git-history-dependent and historical/dependent-version tests remain excluded. The former admission/flow-math exclusion is resolved in this rebuild.

No packaging, verification, transport, or seat agreement confers Human Gate authority.
