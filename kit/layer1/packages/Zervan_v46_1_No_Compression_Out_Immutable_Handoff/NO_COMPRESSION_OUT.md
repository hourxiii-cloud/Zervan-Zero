# Output preservation and handoff contract

For each raw input, the return exposes the same complete field set as the reference: standing; baseline units; source reference; raw word and width; old, removed, exposed, and new positions; old/new projections; old/new active widths and width delta; removed/exposed values; `created_raw_bits=0`; and `recovered_original_modulus=false`.

The returned record and its nested position arrays are immutable through the public API. `to_dict()` produces a detached copy, so edits to the copy do not mutate the computed record. A cross-boundary handoff uses `to_envelope()`; its canonical payload and SHA-256/SHA-512 are checked by `from_envelope()` before rehydration. Duplicate JSON keys, malformed envelopes, and digest mismatches are rejected. The hashes are unkeyed integrity checks, not sender authentication; a trusted copy of the expected digest or a signature is needed to establish origin across an adversarial channel.

The iterator emits one complete record per input, in order. It does not summarize, filter, truncate, discard the removed quartet, or drop provenance. The exhaustive equivalence check compares every field for all 65,536 states and hashes the complete return stream.
