# Zervan hostile-code Clean Room boundary — candidate freeze

Freeze: CLEAN_FULL_FREEZE of this candidate evidence package.
Baseline: `vTemporal.42.5.4`, canonical main commit `bf8c82dfb911ba4eac4b984c77ace741c4e81c6f`.
Canonical: FALSE. Authority: NONE. Promotion: NONE. Human Gate: ACTIVE.
No Compression Out: ACTIVE (ZIP members use ZIP_STORED).
Runtime boundary qualification: NOT QUALIFIED.

This snapshot records a proposed OS-enforced worker boundary and its evidence. The Python wrapper and v46.1 handoff checks do not confine hostile code. Bubblewrap was present, but the environment denied network namespace setup. No hostile payload ran in a qualified sandbox. The candidate preserves the canonical Clean Room lifecycle without modifying it.

Included: exact baseline references, candidate change request/specification/qualification record, prior v46.1 freeze and receipt, and bounded adversarial/probe records. The manifest enumerates payload files except the manifest, receipt, and verifier. The internal receipt binds the manifest digest; the detached receipt binds the completed ZIP.

No commit, push, or Canon promotion is represented by this freeze.
