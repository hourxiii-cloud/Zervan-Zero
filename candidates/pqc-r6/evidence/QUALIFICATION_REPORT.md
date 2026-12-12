# ZERVAN PQC R3 — B2 Qualification Report (candidate R6)

Integrity: PASS · Runtime pre-flight: PASS (Python 3.13.18, rustc 1.97.0 (2d8144b78 2026-07-07), test reference cryptography 50.0.1 / OpenSSL 4.0.2 25 Aug 2026) · Unit/security tests: 87/87 PASS

| Req | Requirement | Result | Evidence |
|---|---|---|---|
| R-01 | Single suite, no P-256 enabled anywhere | PASS | p256_audit.json (enabled paths: 0); T-HS-07 |
| R-02 | ML-DSA-65 conformance (hedged, context strings) | PASS | Round-trip/size/context/hedged tests PASS (3). ACVP KATs through the native vault (usnistgov/ACVP-Server @ c719d09ba78c58c8a2083f0967c23fafb2e088bc (gen-val/json-files); vectors PASS): 205 vectors, 205 run, 205 passed, 0 failed, 0 not runnable, 0 unhandled, sigGen cross-check (expected signature verifies) 120/120. acvp_kat.json |
| R-03 | ML-KEM-768 conformance and input validation | PASS | Round-trip/size, invalid ek, implicit rejection PASS (3). ACVP KATs through the native vault (usnistgov/ACVP-Server @ c719d09ba78c58c8a2083f0967c23fafb2e088bc (gen-val/json-files); vectors PASS): 80 vectors, 80 run, 80 passed, 0 failed, 0 not runnable, 0 unhandled. acvp_kat.json |
| R-04 | HKDF-SHA-384 and AES-256-GCM conformance | PASS | Run in the native vault. AES-256-GCM published vectors (McGrew-Viega cases 13/14) and tag/AAD/sequence rejection; the whole key schedule (PRK_hs, PRK_rk, PRK_app, session id, finished MACs, all epoch outputs) cross-checked against an independent reference (hashlib HMAC extract + cryptography HKDFExpand; RFC 5869 publishes no SHA-384 vectors). 3 tests |
| R-05 | Mutual authentication, MITM/substitution/replay rejection | PASS | 10 tests |
| R-06 | Exact byte layout 381/127/4 and Genesis serialization | PASS | 4 tests |
| R-07 | Identity and turnover authenticated (AAD) | PASS | 1 tests |
| R-08 | Nonce uniqueness, no resume, limits | PASS | 3 tests |
| R-09 | Replay/reorder/duplicate window; reflection | PASS | 2 tests |
| R-10 | Revocation T = D + E within proposed targets | PASS | 3 tests; perf.json M1/M2 over 200 trials (protocol time on simulator) |
| R-11 | Fail-closed on every failure path | PASS | 5 tests; perf.json M3 200/200 trials |
| R-12 | Rekey, interrupted rekey, drain, epoch boundary | PASS | 10 tests (no loss, reorder/duplication cases); loss cases under R-20 |
| R-13 | Secrets zeroized, never persisted (Z2/Z3, E1-E3) | PASS | Native vault (Rust, RustCrypto crates pinned in Cargo.lock): secrets only in an mlock'd, MADV_DONTDUMP, MADV_WIPEONFORK arena and on an mlock'd, MADV_DONTDUMP vault-thread stack that is overwritten after every operation (fork only while the vault is idle: pthread_atfork); slots zeroized on release; Python holds opaque typed handles only. E2 memory inspection: 3/3 runs PASS (12 targets incl. KEM seeds, shared secrets, PRKs, epoch 0 and 1 keys and rekey secrets; 0 copies; positive control found only in the vault arena); negative control with the stack scrub disabled: DETECTS RESIDUE. Production audit (vault_audit.json): PASS (no test/KAT entry points, arena and stack Locked == Size, VmFlags arena lo/dd/wf and stack lo/dd, zero vault-thread heap allocations over a full session, no secret left after teardown). Vault unit tests T-VLT PASS (5). E3: core dumps disabled in the test process and the vault memory is excluded from dumps. |
| R-14 | Genesis integration unchanged (1,542 / 48.1875 / 4 x 128 / 381-127-4) | PASS | genesis_check.json T-GEN-03 against the frozen Skyfall R2 model (parsed, not executed) |
| R-15 | Performance measured, not claimed | PASS | perf.json: host wall-clock primitives/envelope/handshake; M1-M4 protocol time |
| R-16 | Existing regression still passes | NOT RUN | No frozen file is modified or imported for execution by this package. Frozen component verifiers were not re-run in this workspace. |
| R-17 | Session start and readiness recovery | PASS | 5 tests |
| R-18 | G5 trust bootstrap, cutover/rollback verification, signed provenance | PASS | 10 tests |
| R-19 | Genesis transport behaviour (O-1) | NOT RUN | Not re-run by this package. Qualified separately in candidates/genesis-transport-r1 (6/6 PASS; Human Gate accepted the evidence; independent GitHub reproduction deferred, not waived). |
| R-20 | Loss recovery (F8; R3.3 carousel + R3.4 hs_id binding and monotonic deadlines) | PASS | 14 tests (T-LOSS-01..10, T-POL-01..03 incl. 01b); mutation_check.json PASS; perf.json M4 at 5% loss: handshake 100.0%, first-attempt rekey 100.0% over 200 trials (proposed acceptance >= 99.9% each; Human Gate sets the final value). Handshake success by loss: 10pct_loss=1.000, 1pct_loss=1.000, 20pct_loss=1.000, 5pct_loss=1.000, no_loss=1.000 |
| R-21 | Wycheproof ML-KEM-768 / ML-DSA-65 edge-case vectors (supports the pre-cutover crate audit item) | PASS | Wycheproof edge cases through the native vault (C2SP/wycheproof @ c0cfeee0654850a5f407628a00381e6e685227cd (testvectors_v1); vectors PASS): 868 tests, 866 run, 866 passed, 0 failed, 2 not applicable (expanded private-key import is not part of the protocol (seed-only keys in the vault); the crate's unvalidated expanded-key decoder aborts on out-of-range s1/s2). Observed: valid 550 accepted / 0 mismatch / 0 rejected / 0 error; invalid 316 rejected / 0 accepted / 0 mismatch / 0 error (an invalid vector passes only if rejected with an input-rejection code; oracle self-check PASS). wycheproof_kat.json |
| DEV-1 | In-session scope narrowing (A1.5 authorization refresh 0x04) | NOT IMPLEMENTED | A 0x04 record terminates the session; narrowing requires a new handshake. Fail-safe deviation. |

Summary: PASS 19, FAIL 0, NOT RUN 2, NOT IMPLEMENTED 1
