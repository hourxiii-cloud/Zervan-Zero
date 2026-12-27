# Mutability and handoff contract

- `remask(...)` keeps its inputs and every returned field, but returns an immutable `FrozenRecord` mapping.
- Position arrays are immutable tuple-like sequences with legacy list equality.
- `.to_dict()` returns a detached, mutable, JSON-ready copy; mutating it cannot alter the source record.
- `.to_envelope()` validates the complete record and emits canonical bytes with SHA-256 and SHA-512 digests.
- `.from_envelope()` checks both digests and then checks semantic relationships among the fields. Recomputed unkeyed hashes cannot bless an inconsistent projection.
- The digests detect modification only relative to a separately retained expected digest. They do not prove who created the payload. Use a signature/keyed MAC for sender authentication.
- This protects the serialized handoff boundary and ordinary public API from accidental/caller mutation. It is not a sandbox against hostile Python code in the same process; do not treat a Python object as an isolation boundary.

No input or return field is dropped. No compression is applied. Canon promotion remains behind the human gate.
