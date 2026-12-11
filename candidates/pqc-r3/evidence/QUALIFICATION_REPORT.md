# ZERVAN PQC R3 — B2 Qualification Report

Integrity: PASS · Runtime pre-flight: PASS (Python 3.13.18, cryptography 50.0.1, OpenSSL 4.0.2 25 Aug 2026) · Unit/security tests: 82/82 PASS

| Req | Requirement | Result | Evidence |
|---|---|---|---|
| R-01 | Single suite, no P-256 enabled anywhere | PASS | p256_audit.json (enabled paths: 0); T-HS-07 |
| R-02 | ML-DSA-65 conformance (hedged, context strings) | NOT RUN | Round-trip/size/context/hedged tests PASS (3). ACVP KATs NOT RUN: vectors directory not supplied. acvp_kat.json |
| R-03 | ML-KEM-768 conformance and input validation | NOT RUN | Round-trip/size, invalid ek, implicit rejection PASS (3). ACVP KATs NOT RUN: vectors directory not supplied. acvp_kat.json |
| R-04 | HKDF-SHA-384 and AES-256-GCM conformance | PASS | AES-256-GCM published vectors (McGrew-Viega cases 13/14); HKDF-SHA-384 cross-checked against an independent implementation (RFC 5869 publishes no SHA-384 vectors). 3 tests |
| R-05 | Mutual authentication, MITM/substitution/replay rejection | PASS | 10 tests |
| R-06 | Exact byte layout 381/127/4 and Genesis serialization | PASS | 4 tests |
| R-07 | Identity and turnover authenticated (AAD) | PASS | 1 tests |
| R-08 | Nonce uniqueness, no resume, limits | PASS | 3 tests |
| R-09 | Replay/reorder/duplicate window; reflection | PASS | 2 tests |
| R-10 | Revocation T = D + E within proposed targets | PASS | 3 tests; perf.json M1/M2 over 1000 trials (protocol time on simulator) |
| R-11 | Fail-closed on every failure path | PASS | 5 tests; perf.json M3 1000/1000 trials |
| R-12 | Rekey, interrupted rekey, drain, epoch boundary | PASS | 10 tests (no loss, reorder/duplication cases); loss cases under R-20 |
| R-13 | Secrets zeroized, never persisted (Z2/Z3, E1-E3) | FAIL | E2 memory inspection found no surviving copies in 3/3 runs (positive control found live keys each run); E3 core dumps disabled in the test process; Z2 guaranteed cleansing NOT MET in Python by design; Z3 page locking NOT IMPLEMENTED. Forward secrecy remains INTENDED, not QUALIFIED. |
| R-14 | Genesis integration unchanged (1,542 / 48.1875 / 4 x 128 / 381-127-4) | PASS | genesis_check.json T-GEN-03 against the frozen Skyfall R2 model (parsed, not executed) |
| R-15 | Performance measured, not claimed | PASS | perf.json: host wall-clock primitives/envelope/handshake; M1-M4 protocol time |
| R-16 | Existing regression still passes | NOT RUN | No frozen file is modified or imported for execution by this package. Frozen component verifiers were not re-run in this workspace. |
| R-17 | Session start and readiness recovery | PASS | 5 tests |
| R-18 | G5 trust bootstrap, cutover/rollback verification, signed provenance | PASS | 10 tests |
| R-19 | Genesis transport behaviour (O-1) | NOT RUN | genesis_check.json T-GEN-04: no running Genesis transport in the frozen packages |
| R-20 | Loss recovery (F8; R3.3 carousel + R3.4 hs_id binding and monotonic deadlines) | PASS | 14 tests (T-LOSS-01..10, T-POL-01..03 incl. 01b); mutation_check.json PASS; perf.json M4 at 5% loss: handshake 100.0%, first-attempt rekey 100.0% over 1000 trials (proposed acceptance >= 99.9% each; Human Gate sets the final value). Handshake success by loss: 10pct_loss=1.000, 1pct_loss=1.000, 20pct_loss=1.000, 5pct_loss=1.000, no_loss=1.000 |
| DEV-1 | In-session scope narrowing (A1.5 authorization refresh 0x04) | NOT IMPLEMENTED | A 0x04 record terminates the session; narrowing requires a new handshake. Fail-safe deviation. |

Summary: PASS 15, FAIL 1, NOT RUN 4, NOT IMPLEMENTED 1
