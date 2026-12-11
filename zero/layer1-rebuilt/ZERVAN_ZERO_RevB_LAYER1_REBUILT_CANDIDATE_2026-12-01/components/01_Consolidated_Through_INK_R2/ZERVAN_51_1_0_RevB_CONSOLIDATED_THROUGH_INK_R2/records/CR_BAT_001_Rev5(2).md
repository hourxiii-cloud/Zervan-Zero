# ZERVAN CR-BAT-001 — Rev 5

**Governance:** Seat B patch proposal, not Canon. AJ sole Human Gate.

## Architecture
BAT is a persistent inversion: authenticated application/gameplay events flow upward into KeyGenesis; securely derived material may flow downward into cryptographic consumers. Rest preserves architectural orientation and event-state continuity.

## Rev 5 normative reference behavior
- Persist each accepted event's canonical bytes and its authentication MAC. On open, verify event MAC, schema, sequence, predecessor and state chain.
- Bind trusted floor to `(session, seq, epoch, state_hash)` and compare the recomputed **prefix** at `floor.seq`, not only at an exact database count.
- Reject duplicate event IDs with `ProtocolError` without changing floor or durable state.
- Reject event stores without tags; require explicit authenticated migration.
- Stage and validate all SQLite changes before advancing the external floor; commit afterward.

## Corrected threat statement
A database-only attacker lacking authentication keys cannot forge an accepted event history in this reference model, assuming a trusted floor and uncompromised MAC keys. A holder of the event-auth key can forge events; the floor's authenticated prefix commitment still protects already anchored history if its trust assumptions hold. This does not protect rotation records from every database modification, guarantee crash-safe delivery, or qualify a production deployment.

## Remaining gates
Durable external floor and recovery, key custody, rotation integrity and delivery, gameplay entropy, independent JS interoperability, ECC/PKI, Genesis/Sextant runtime, cross-process adversarial review. See QUALIFICATION_REV5.md.
