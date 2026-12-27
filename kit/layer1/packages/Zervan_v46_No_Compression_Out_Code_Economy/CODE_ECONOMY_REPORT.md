# Code economy result — no compression out

## Change

The hot repeated-processing path now compiles and validates fixed mask metadata once, reuses sorted position tuples, and uses shift/mask extraction for contiguous bit ranges. The original `indices`, `selected_value`, and `remask` public functions remain; `remask` retains its result fields and validation ordering. `compile_layout` and `iter_remask` are additive APIs. The reference implementation is preserved unchanged.

## Full-return preservation

The full result mapping for each of the 65,536 raw states matched the reference exactly. Canonical serialized return-stream SHA-256: `2618af22922874e4630057c251ccbb78d827960d7c68992061b2502ab9e94406`. Eight tests pass, including all original submask tests, full-state comparison, iterator ordering, and randomized noncontiguous layouts. No source input, removed value, position, projection, provenance field, or output record was dropped.

## Measured economy

For the same 65,536-state synthetic 16-bit layout, median process CPU time was 1.5103 s for the reference path and 0.3157 s for the compiled path (4.78× in this local microbenchmark). Full return dictionaries were constructed by both paths. See `BENCHMARK_REPORT.json` and rerun with `python3 benchmark.py`. This does not establish whole-system performance.

## Boundaries

The underlying branch remains developmental and does not recover the native modulus or identify padding. No raw bits are created. This optimization does not implement the sensor/Drone-to-fluid mapping, the two Spider tools, or their interconnection calculator. Those remain separate, unresolved work. Prior freeze and source packages are preserved in `source_artifacts/`.
