# No Compression Out — code economy successor

This package optimizes the repeated-processing path for the supplied 124-unit developmental submask branch. The existing `remask(...)` call and every returned field remain available. Results are immutable `FrozenRecord` mappings; nested position arrays are immutable. `to_dict()` makes an explicitly detached, JSON-ready editable copy. `canonical_bytes()` and `to_envelope()` provide canonical byte output with SHA-256 and SHA-512 digests; `from_envelope()` verifies both before rehydrating an immutable record. The handoff also validates the complete field schema and recomputes projections from raw input, so a payload with freshly recomputed public hashes but inconsistent values is rejected. Damaged or duplicate-key envelopes are rejected. Hashing occurs at the handoff boundary, not on every compute call. These unkeyed digests detect payload disagreement when the expected digest is retained independently; they do not authenticate the sender or replace a signature.

`compile_layout(...)` validates and sorts fixed layout metadata once; `SubmaskLayout.apply(...)` reuses it, and contiguous selected positions use a shift-and-mask operation. `iter_remask(...)` yields every complete result in input order.

No input is discarded, no output field is removed, and no lossy compression or filtering is used. The exact prior implementation is retained in `reference/`; the parent arithmetic dependency is included unchanged. Original supplied packages are preserved under `source_artifacts/`.

## Verify

Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v` and `PYTHONDONTWRITEBYTECODE=1 python3 verify_equivalence.py`. The equivalence script compares every field of the full result for all 65,536 raw states in the declared 16-bit fixture and compares a canonical output-stream digest. Additional tests reject normal mutation, verify detached-copy isolation, replay the sealed handoff, and reject modified, semantically inconsistent, or malformed envelopes.

## Scope

The measured gain applies only to repeated processing of the supplied synthetic 16-bit layout with a precompiled mask. It does not establish system-wide speedup, the recovered native modulus, sensor/Drone-to-bit mapping, a new-fluid encoding, physical behavior, or the Spider interrelation tool. Those remain separate staged work.
