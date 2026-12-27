# Code economy result — immutable return and controlled handoff

## Change

The repeated-processing path compiles and validates fixed mask metadata once, reuses sorted position tuples, and uses shift/mask extraction for contiguous bit ranges. The existing `indices`, `selected_value`, and `remask` calls and all return fields remain. Return values are immutable `FrozenRecord` mappings with immutable position sequences. `to_dict()` returns an explicitly detached editable copy. `to_envelope()` emits canonical bytes plus a SHA-256 payload digest; `from_envelope()` verifies the digest and rejects damaged or duplicate-key envelopes. Hashing is performed at handoff, not on each compute call.

## Full-return preservation and adversarial checks

All 65,536 raw states match the preserved reference field-for-field. The canonical return-stream SHA-256 remains `2618af22922874e4630057c251ccbb78d827960d7c68992061b2502ab9e94406`. Thirteen tests pass, including immutable record checks, constructor snapshot isolation, detached-copy isolation, sealed handoff replay, malformed-envelope rejection, semantic payload rejection even after an attacker recomputes both public digests, invalid-input handling, iterator ordering, and randomized noncontiguous layouts. The focused raw-124 return remains `X=7`, removed quartet `12`, exposed positions `0`, reconstruction `124`.

## Measured economy

For the 65,536-state synthetic 16-bit fixture, median process CPU time measured 0.5940 s for the reference path and 0.3486 s for the optimized immutable-return path, a 1.70× local speedup. Both build the complete return; handoff serialization is excluded. This is a local microbenchmark, not an end-to-end or production performance claim. See `BENCHMARK_REPORT.json` and rerun with `python3 benchmark.py`.

## Boundaries

The branch remains developmental. It does not recover a native modulus or padding definition, create raw bits, or implement a sensor/Drone-to-fluid mapping, Spider interrelation, autonomous mutation engine, or Clean Room runtime. Those remain separate, unresolved work. Historical source packages are preserved unchanged under `source_artifacts/`.
