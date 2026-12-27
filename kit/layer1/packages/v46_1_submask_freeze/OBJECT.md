# Zervan v46.1 — immutable submask return boundary

**Standing:** CLEAN_FULL_FREEZE; developmental staged object. **Canonical:** false. **Authority:** none. **Human gate:** active. **Promotion:** none. **No Compression Out:** active.

## Frozen 124 fixture

Input `raw = 124 = 0x007C`, width 16, active positions 0–7, removed positions 0–3, exposed positions 8–15 (LSB-indexed):

```text
old projection       = 124
removed low quartet  = 12
exposed upper eight  = 0
new projection X     = 124 >> 4 = 7
reconstruction       = (7 << 4) | 12 = 124
```

The 124-unit baseline is metadata, separate from the 16-bit fixture width. All legacy return fields remain. The return container is now an immutable `Mapping`; call `.to_dict()` to obtain an explicitly detached mutable dict.

## Return boundary

The handoff envelope includes canonical JSON plus SHA-256 and SHA-512. Rehydration verifies both digests, exact field schema, mask transform, widths, and projected values against the included raw input. A forged payload with freshly recomputed public digests but inconsistent projection is rejected. Digests are unkeyed and do not authenticate a sender. Retain an expected digest independently or use a signature where sender authenticity is required.

## Qualification and scope

Thirteen tests pass and all 65,536 raw states match the preserved reference field-for-field; the full return stream SHA-256 is `2618af22922874e4630057c251ccbb78d827960d7c68992061b2502ab9e94406`. A local microbenchmark measures 1.70× median speedup for the synthetic workload; it excludes handoff serialization and is not a production claim.

This package freezes the bounded submask computation and its return-integrity boundary. It is not a self-mutating Zervan runtime or Clean Room runtime and does not establish native modulus, sensor/Drone mapping, or canon promotion. Human approval remains required for any promotion.
