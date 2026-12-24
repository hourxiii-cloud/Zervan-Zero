"""Small repeatable benchmark for the synthetic 16-bit mask workload."""
import json
import statistics
import time

from reference.submask_candidate_reference import remask as reference_remask
from tools.submask_candidate import compile_layout

SOURCE = "synthetic:16-bit-register"
RAW_VALUES = range(1 << 16)
ACTIVE = list(range(8))
REMOVED = list(range(4))
EXPOSED = list(range(8, 16))
LAYOUT = compile_layout(16, ACTIVE, REMOVED, EXPOSED)


def measure(function, repeats=3):
    samples = []
    for _ in range(repeats):
        start = time.process_time()
        for raw in RAW_VALUES:
            function(raw)
        samples.append(time.process_time() - start)
    return samples


old_call = lambda raw: reference_remask(raw, 16, ACTIVE, REMOVED, EXPOSED, SOURCE)
new_call = lambda raw: LAYOUT.apply(raw, SOURCE)
old, new = [], []
for repeat in range(5):
    pair = ((old, old_call), (new, new_call))
    if repeat % 2:
        pair = tuple(reversed(pair))
    for samples, function in pair:
        samples.extend(measure(function, repeats=1))
result = {
    "workload": "65,536 raw values; 16-bit synthetic layout; complete immutable return built each call; handoff serialization excluded; process CPU time",
    "reference_seconds": old,
    "compiled_seconds": new,
    "median_reference_seconds": statistics.median(old),
    "median_compiled_seconds": statistics.median(new),
    "median_speedup": statistics.median(old) / statistics.median(new),
    "scope_limit": "Local microbenchmark only; handoff serialization excluded; not end-to-end or production performance evidence.",
}
print(json.dumps(result, sort_keys=True, indent=2))
