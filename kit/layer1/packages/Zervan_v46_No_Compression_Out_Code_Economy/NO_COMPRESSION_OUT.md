# Output preservation contract

For each input raw word, the successor returns the same complete mapping as the reference implementation: standing; 124 baseline units; source reference; raw word and width; old, removed, exposed, and new position lists; old/new projections; old/new active widths and width delta; removed/exposed values; `created_raw_bits=0`; and `recovered_original_modulus=False`.

The optimized iterator emits one record for every input, in order. It does not summarize, filter, truncate, discard the removed quartet, or drop provenance. The exhaustive equivalence check compares the complete mappings for all states in the fixture and hashes the full serialized return stream on both paths.
