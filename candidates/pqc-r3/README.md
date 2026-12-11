# ZERVAN PQC R3 — Clean Replacement, B2 Candidate R4

Human Gate: AJ (sole promotion and cutover authority) · Built by Seat C · For independent review by Seat B
Status: **B2 CANDIDATE — NOT QUALIFIED — NOT FROZEN — NO CANON PROMOTION**
Existing P-256 baseline: authorized and untouched. This package contains no P-256 path.

## What changed from candidate R3 (`41ea6b8a…2249`)
Protocol code (`zpqc/`) is unchanged. Three additions:
- **FIPS 203 / 204 known-answer tests** `tools/acvp_kat.py` (`--kat <dir>`). Vectors: NIST `usnistgov/ACVP-Server` @
  `c719d09ba78c58c8a2083f0967c23fafb2e088bc`, `gen-val/json-files/*/internalProjection.json`, each pinned by SHA-256
  inside the tool (any mismatch is a FAIL). Only ML-KEM-768 and ML-DSA-65 groups are used. Run through the same
  library calls as the protocol: ML-KEM keyGen (seed d‖z → ek), encapsulation-key check, ML-DSA keyGen (seed → pk),
  sigVer for every interface (external pure, external pre-hash, internal, internal external-mu), and verification of
  every sigGen expected signature. **Not runnable through this library:** ML-KEM encapsulation (no caller-supplied m),
  decapsulation and decapsulation-key check (no expanded dk), ML-DSA signing (no expanded sk). Because of these,
  R-02 and R-03 stay NOT RUN even when every runnable vector passes; any wrong answer makes them FAIL. Closing them
  fully needs the Rust/C build (the same path as R-13). NIST marks the encapDecap file `isSample: true`; recorded.
- **Pre-flight fails closed** (Seat B R3 finding): a missing, empty or unreadable Python, `cryptography` or OpenSSL
  version is a mismatch (exit 3). `tests/test_preflight.py` T-PRE-01..03; restoring the old behaviour fails T-PRE-02.
- **Mutation check as a tool** `tools/mutation_check.py` (Seat B R3 caveat): removes or inverts each policy in a
  temporary copy and requires exactly its own test to fail. Runs in every qualification; R-20 requires it to PASS.

**Evidence note.** This sandbox has no network, so the delivered `evidence/` ran without vectors (R-02/R-03 show
"vectors directory not supplied"). The KAT result of record is the CI run, which passes `--kat vectors/acvp`.

## What changed from candidate R2 (`28374ec9…926f`) — carried from R3
Protocol code (`zpqc/`) is unchanged. Two additions: the regression tests Seat B asked for in its R2 review, and a
pre-flight that follows from Seat B's failed reproduction on `cryptography` 46.0.4:
- **Runtime pre-flight.** After integrity, the runner checks the runtime against the qualified one (Python 3.13.x,
  `cryptography` 50.0.1, OpenSSL 4.0.2, ML-KEM-768 and ML-DSA-65 available). Any mismatch exits 3 and writes no report.
  Versions are read by `tools/p256_audit.py --runtime` in a child process, so the runner stays inside the A1.7 import
  allowlist (a first draft that imported the backend in the runner was caught by the audit as R-01 FAIL and replaced).
  The report records the runtime.
- **Policy regression tests** `tests/test_policy.py`: T-POL-01/01b (a) dead_hs suppression, T-POL-02 (b) rekey retry
  backoff and D6, T-POL-03 (c) partial-M1 cap. Each was attacked by removing its policy from the code: each removal
  is caught by its own test only. Reversing the eviction order is also caught (T-POL-03). They count toward R-20.

## What changed from candidate R1 (`fb508935…5752`) — carried from R2 and R3
Implements R3.3 (fragment loss recovery by carousel) and R3.4 (hs_id bound into M1–M3; monotonic deadlines).
- Handshake bodies carry hs_id. M1 4,650 B + variable (13 fragments typical), M2 4,586 B (13), M3 3,466 B (10).
- Control header 16 B (365 B chunks); rekey fragment header 9 B with epoch (345 B chunks).
- First-copy-wins reassembly; repeats of complete messages discarded; stale/future rekey fragments discarded.
- Carousels stop only on authenticated events; every deadline is set once at first transmission and never extended.
- In-session 0xC1 leftovers are dropped without counting toward desync.
- Implementation choices not dictated by the spec (for Seat B review):
  (a) after an abort, R discards fragments of that hs_id for the replay-cache window (60 s), so a still-running
      carousel cannot re-trigger processing;
  (b) after an abandoned rekey, the initiator waits t_rk (15 s) before retrying, so the peer's own D2 abandon has
      cleared its reassembly state for that epoch first;
  (c) while R is in PRE it keeps at most 4 partial M1 reassemblies (oldest dropped).

## Specs (copies in `spec/`)
| Spec | SHA-256 |
|---|---|
| R3 | `0ceaf6f0c0f0f6098135fd0afd0f59f0be421903b94b70029ee965d1ab59014c` |
| R3.1 | `fad3844bb266a48194e153ce9caca8c1ac877be25f24ce84c9d70cdb927df376` |
| R3.2 | `e2650a57b2a96cabbd97cdd175b6ab0643e503da96f99acc6543dec16cdca09f` |
| R3.3 | `c4c90331d861b363ce389eece2d103a80851e6c3b19fd15d144f360ccde82a67` |
| R3.4 | see `SHA256SUMS.txt` (`spec/ZERVAN_PQC_R3_A1_Correction_R3-4_SeatC_2026-12-11.txt`) |

Suite 0x0001 only: ML-KEM-768, ML-DSA-65 (hedged, context strings), AES-256-GCM, HKDF-SHA-384, SHA-384,
via Python `cryptography` 50.0.1 on OpenSSL 4.0.2. Profile E only; Profile I disabled in code.

## Run
```
python3 -I -B run_qualification.py <output dir outside this package> --model <frozen skyfall/model.py> --kat <ACVP vectors dir> --trials 1000
```
Integrity runs first (unlisted file, changed file or bytecode → exit 2), then the runtime pre-flight (mismatch → exit 3). The frozen model is Zero R1 (`c2658a1f…`) →
`components/03_Skyfall_RevB_R2.zip` → `skyfall/model.py`, SHA-256 `228afd84…b282`. It is parsed, never executed.
Exit code is 0 only if nothing FAILs; this candidate exits 1 because R-13 is a recorded FAIL.

## Results of the delivered run (`evidence/`)
Unit and security tests: **82/82 PASS**. Requirements: **15 PASS · 1 FAIL · 4 NOT RUN · 1 NOT IMPLEMENTED**.

**R-20 Loss recovery (was F8 FAIL): PASS against the proposed ≥ 99.9% acceptance.** Over 1,000 trials at each loss rate:

| Independent loss | Handshake success | Handshake p99 / max (s) | First-attempt rekey success | Rekey p99 / max (s) |
|---|---|---|---|---|
| 0% | 100% | 0.789 / 0.789 | 100% | 1.868 / 1.868 |
| 1% | 100% | 1.204 / 1.494 | 100% | 2.304 / 2.511 |
| 5% | 100% | 1.577 / 2.034 | 100% | 2.698 / 2.843 |
| 10% | 100% | 1.992 / 2.241 | 100% | 3.134 / 4.109 |
| 20% | 100% | 2.656 / 3.154 | 100% | 3.901 / 4.337 |

The candidate R1 baseline at 5% loss was 15.1% handshake and 11.3% rekey. Every maximum above sits well inside the
5 s / 15 s deadlines. The ≥ 99.9% threshold is a proposal; the Human Gate sets the final value.

**FAIL — R-13 Zeroization (Z2/Z3), unchanged.** No surviving copy of five epoch-0 secrets in 3 of 3 memory scans, with
the positive control finding live keys each time. That is an observation, not a guarantee. Python cannot guarantee
cleansing and page locking is not implemented. Forward secrecy stays INTENDED. This needs a Rust/C build or a Human
Gate residual-risk decision.

**NOT RUN:** R-02/R-03 FIPS 203/204 ACVP KATs (not supplied in this sandbox run; in CI, partially runnable through the
library as listed above); R-16 frozen-component regression;
R-19 Genesis transport (O-1).
**NOT IMPLEMENTED:** DEV-1 in-session scope narrowing (terminates instead).

**Other measured (1,000 trials, protocol time):** revocation T p99 = max = 0.975 s; enforcement E max 20.75 ms;
Bouncer unreachable 1,000/1,000 fail-closed.

## Scope of the evidence
Protocol timings come from a deterministic slot simulator (one envelope per slot per direction at 48.1875 Hz, through
the real 512 B Genesis serialization) with injected loss, delay and duplication. They are not measurements of a
running Genesis transport. Host wall-clock figures are for a 2-CPU x86_64 workspace, not the GPU target. INK and
Bouncer are test doubles that model the required interfaces.
