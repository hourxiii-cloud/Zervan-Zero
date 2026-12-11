# ZERVAN CR-BAT-001 — Rev 3, Seat B patch candidate

**Status:** Research reference / adversarial review candidate; NOT production-qualified; no Canon promotion. AJ is sole Human Gate. Supersedes Rev 2 candidate code for review, not the authoritative Genesis baseline.

## Purpose
BAT is a persistent architectural inversion: authenticated application gameplay events flow upward into KeyGenesis candidate derivation, then cryptographic services consume resulting material downward. At rest the direction of influence remains inverted; no key must be generated while idle.

## Rev 2 independent review findings and Rev 3 response

1. **Rollback floor not enforced:** `Engine` now requires an external floor provider at open and checks it before event generation, ingestion, checkpoint, and rotation. Before database commit, it advances the floor. Full-store rollback and duplicate-epoch reissue tests included. **LIMIT:** `MemoryTrustedFloor` is an intentionally VOLATILE simulator, not an actual trusted, nonrollbackable monotonic anchor. Fail-closed crashes can strand the database and require controlled recovery. Provider read/advance must be atomic, authenticated, durable, independently protected, and monotonic. Cross-host distributed fencing not established.
2. **One secret used for three roles:** independent HKDF domain-separated subkeys for event MAC, checkpoint MAC, and key derivation. Compromise of one *subkey* need not reveal the others. **LIMIT:** compromise of the root master still compromises all three. No KMS/HSM custody, forward secrecy, or root rotation demonstrated.
3. **Cross-language bytes:** restricted RFC 8785-compatible JSON profile, UTF-16 key ordering, NFC-only Unicode, no floating-point/boolean/null, safe unsigned integer range `0..2^53-1`, 16KiB maximum. Publish UTF-16 emoji/private-use and integer-boundary vectors. **LIMIT:** not a full general-purpose RFC 8785 implementation; cross-language JavaScript execution remains untested. Strings and number serialization need independent language implementations and differential tests before claiming portability.
4. **Concurrency test:** independent SQLite connections race on same predecessor. Exactly one accepted in test. **LIMIT:** no multi-host distributed concurrency test or crash-injection model.
5. **Packaging:** only source, text, test vectors, log, and SHA256SUMS shipped; no `__pycache__` or `.pyc` included. Every non-manifest package file hashed.
6. **Rotation delivery gap:** STILL OPEN. Commit followed by delivery can strand the consumer; commitment-only storage cannot recover the key. Needs authenticated durable delivery, explicit acknowledgment, idempotent retrieval/rekey protocol and replay-safe consumer binding.

## Qualification boundaries
- This is a Python reference model with a simulated floor, not a real ZERVAN Genesis/Sextant deployment.
- No entropy estimates for human action/dice; do not call game events cryptographically unpredictable by default.
- Gameplay event MAC proves possession of event-auth subkey, not trustworthy human input, unbiased physical dice, or independent identity.
- No ECC, PKI, KMS/HSM, distributed commit, consumer activation, real external floor, production lifecycle, forward secrecy, or cross-provider byte-for-byte qualification.
- Rollback and replay resistance are CONDITIONAL on trusted external floor guarantees; a compromised floor defeats the protection.
- An attacker with the master can reproduce derived keys. Key theft, key reconstruction and guessing remain separate threats.

## Acceptance gates for next revision
A. Integrate an actual monotonic, independently protected floor provider with atomic reserve and recovery.
B. Bind separately managed keys to KMS/HSM or independently generated secrets; document root rotation.
C. Verify canonical bytes and MACs with an independently implemented JS/RFC8785 client.
D. Implement durable rotation delivery and consumer acknowledgment.
E. Evaluate adversarial entropy, malicious event producer, crash points, distributed races and restart behavior.
F. Perform actual Genesis/Sextant runtime equivalence and independent Seats C/G review; AJ decides Canon.
