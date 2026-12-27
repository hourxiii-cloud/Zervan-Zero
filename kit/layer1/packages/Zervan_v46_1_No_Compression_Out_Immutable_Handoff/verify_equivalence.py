"""Exhaustively compare every full return with the preserved reference code."""
import hashlib
import json

from reference.submask_candidate_reference import remask as reference_remask
from tools.submask_candidate import compile_layout

layout = compile_layout(16, list(range(8)), list(range(4)), list(range(8, 16)))
reference_hash = hashlib.sha256()
optimized_hash = hashlib.sha256()
count = 0
for raw in range(1 << 16):
    old = reference_remask(raw, 16, list(range(8)), list(range(4)),
                           list(range(8, 16)), "synthetic:16-bit-register")
    new = layout.apply(raw, "synthetic:16-bit-register")
    if old != new.to_dict():
        raise SystemExit(f"full output mismatch for raw={raw}")
    for h, result in ((reference_hash, old), (optimized_hash, new.to_dict())):
        encoded = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
        h.update(len(encoded).to_bytes(4, "big"))
        h.update(encoded)
    count += 1
if reference_hash.digest() != optimized_hash.digest():
    raise SystemExit("full-return stream digests differ")
print(json.dumps({"states_compared": count,
                  "full_return_sha256": reference_hash.hexdigest(),
                  "reference_equals_optimized": True}, sort_keys=True))
