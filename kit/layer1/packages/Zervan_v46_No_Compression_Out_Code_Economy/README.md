# No Compression Out — code economy successor

This package optimizes the repeated-processing path for the supplied 124-unit developmental submask branch. The existing `remask(...)` API and every returned field remain available. `compile_layout(...)` validates and sorts fixed layout metadata once; `SubmaskLayout.apply(...)` reuses it, and contiguous selected positions use a shift-and-mask operation. `iter_remask(...)` yields every complete result in input order.

No input is discarded, no output field is removed, and no lossy compression or filtering is used. The exact prior implementation is retained in `reference/`; the parent arithmetic dependency is included unchanged. Original supplied packages are preserved under `source_artifacts/`.

## Verify

Run `PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v` and `python3 verify_equivalence.py`. The equivalence script compares every field of the full result for all 65,536 raw states in the declared 16-bit fixture and compares a canonical output-stream digest.

## Scope

The measured gain applies only to repeated processing of the supplied synthetic 16-bit layout with a precompiled mask. It does not establish system-wide speedup, the recovered native modulus, sensor/Drone-to-bit mapping, a new-fluid encoding, physical behavior, or the Spider interrelation tool. Those remain separate staged work.
