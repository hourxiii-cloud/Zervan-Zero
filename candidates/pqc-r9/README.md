# ZERVAN PQC R3 — Clean Replacement, B2 Candidate R9 (TIMING record for wire test W1)

Human Gate: AJ (sole promotion and cutover authority) · Built by Seat C · For independent review by Seat B
Status: **B2 CANDIDATE R9 — NOT QUALIFIED — NOT FROZEN — NO CANON PROMOTION** (R8 frozen at v52.0.0-rc.5)
Existing P-256 baseline: authorized and untouched. This package contains no P-256 path.
Wire protocol: R8 (VERSION 0x0004) plus one record type inside the AEAD payload; the 512 B envelope is unchanged.

## What changed from candidate R8 (frozen as tag v52.0.0-rc.5)
Converged W1 design (Seat B full design concurrence; Human Gate rulings: timing inside the existing PQC session, no
separate channel; drift thresholds ±1 movement warn, ±2 movements suspend). R-23.
- **TIMING record (`REC_TIMING = 0x07`).** Carries the Chronos inter-node sync of wire test W1
  (`candidates/wire-w1/w1/chronos.py`) inside the established session: AEAD authentication, the session's sequence
  and replay protection and the O-6 link binding all apply. At most `TIMING_MAX` = 96 bytes (W1 uses 61), so one
  record, no fragmentation. `Endpoint.send_timing(make)` queues a builder that is called when the record is sealed,
  so send timestamps are taken as the record goes out; TIMING goes before data; it is not application data (outside
  the operation scope) and flows whenever the session is admitted, including before the W1 data plane opens and
  while it is suspended. Received TIMING data goes to `timing_in` and the optional `on_timing` callback.
- **DEV-1 recorded as ACCEPTED DEVIATION** (Human Gate ruling 2026-12-11). `tools/ci_gate.py` (repository) accepts
  DEV-1 under that result.
- **Evidence.** T-TIM-01..04 (round trip and seal-time stamping, priority over data, size limits both ways, admitted
  session only and outside scope).

## What changed from candidate R7 (frozen as tag v52.0.0-rc.4) — R8
H-5 and the Genesis Transport R3 interface, built to the converged design (Seat B full design concurrence).
- **H-5, the gate root may lift a block.** A BASE_LIST (K3 only) carries lift entries `link_id(48) |
  decision_ref(48)`, sorted with unique link ids, inside the signed bytes. `decision_ref` is a SHA-384 commitment to
  the Human Gate's review record. A lift must name a link that is blocked at that moment and not retired. The list
  is accepted atomically: every check (signature, sequence, monotonic revocation, retirement, every lift) passes
  before any state changes; otherwise nothing changes. Lifts and their decision references stay in the MAC'd trust
  log and survive reload. K3-op stays deny-only and may re-block. Revoked keys are never restored.
- **Record format version 2.** Every O-6 record is version 2; version 1 (R7) records are refused, never
  reinterpreted under the new BASE_LIST schema.
- **Admission (for Genesis Transport R3).** `TrustStore.admission()` returns evidence bound to that store object;
  `Admission.confirm(store, now)` refuses another store (compared by identity, not by a caller-supplied id), runs a
  fresh `admit()` and requires the same ISSUE hash, epoch, endpoints and binding. It carries no authority of its own.
- **Re-admission at every rekey.** A session re-checks O-6 when it starts a rekey and on every rekey message: the
  link must still be admitted (fresh, not revoked, blocked or expired) under the certificate and epoch it was
  established with. Otherwise the session ends; a new epoch needs a new handshake.
- **Evidence.** Custody tests T-O6-01..30 (new: 23 lift, 24 K3-op cannot lift, 25 preconditions and atomicity,
  26 re-block, 27 v1 refused, 28 duplicate lift, 29 Admission, 30 rekey re-admission on both ends); 5 new mutants
  (13 custody mutants in all), each caught by its own tests.

## What changed from candidate R6 (frozen as tag v52.0.0-rc.3) — R7
O-6 key custody, built to design REV 3 (Seat B 6/6 PASS) and Human Gate rulings H-1, H-2, H-3, H-4, H-4a. R-22.
- **Keys.** K1 node identity (ML-DSA-65 seed in the node's vault; never exported or backed up). K3 gate root.
  K3-op operational signer (delegated by K3, at most 90 days). Link traffic keys come only from the handshake key
  schedule: no long-lived shared link secret exists anywhere (O6-B-04).
- **ZGK1 sealed gate key (H-1)** `native/zvault/src/zgk1.rs`, `tools/gate_keytool.py`. 161 bytes: Argon2id
  (RFC 9106; 256 MiB, 3 passes, 4 lanes; random 32-byte salt per copy) derives a wrap key on the caller thread; the
  vault encrypts the seed with AES-256-GCM (random 12-byte nonce per copy); the whole header (settings, copy label,
  environment, SHA-384 fingerprint of the gate public key) is authenticated. Unsealing puts the seed straight into the
  vault and refuses unless the rebuilt public key matches the fingerprint. Weakened Argon2 settings, a passphrase
  under 12 characters, a wrong passphrase or any changed byte are refused. Printable form: about 4 lines of base64.
  New crate: `argon2` 0.6.0 (RustCrypto; pulls `blake2`, `base64ct`, `password-hash`, `phc`), pinned in Cargo.lock.
- **Signed records** `zpqc/custody.py`: ISSUE, RENEW, DELEGATE, BASE_LIST, ADDITION, AUTHZ. The type, environment
  and issuer fingerprint are inside the signed bytes and the ML-DSA context names the type.
  - H-4a: ISSUE (every new link, every new epoch), DELEGATE and BASE_LIST verify only against the pinned root. K3-op
    may sign only RENEW, ADDITION and AUTHZ, within its delegated scopes. A RENEW carries only the hash of a K3 ISSUE
    of the current epoch and a validity window, and cannot outlive its delegation.
  - B-05.3: every K3-op signature is checked against its K3 delegation (signer, scope, environment, validity,
    revocation, and the record's reference to that delegation).
  - B-05.1/B-05.2: additions are a chain (sequence +1, predecessor hash, base sequence); a heartbeat addition at
    least every 7 days; base list at most 30 days. Missing, stale, broken or expired state blocks new links.
  - Revocation is deny-only and monotonic: additions can revoke keys and block links, never lift either; a new base
    list must keep every revoked key. Base lists only move forward; a retired link id is terminal (H-2).
  - Epochs: the same certificate is accepted again; a change needs a strictly higher epoch; lower epochs are refused.
    Re-provisioning (H-3) = new K1, old K1 revoked, same link id, next epoch.
- **Handshake (O6-B-04).** M1 carries `link_bind = SHA-384(label "link bind", lp(ISSUE hash), lp(link_id),
  u32(epoch))`, signed by the initiator in M1 and by the responder inside th2s. Both ends admit the link through their
  trust store first (endpoints named by the certificate, keys not revoked, certificate or renewal valid, state fresh).
  An endpoint cannot be created without a trust store; an initiator needs its link id.
- **Environments and pins (O6-B-06, B-LC.5)** `zpqc/trust_root.py`. One pinned root per environment. The production
  pin is empty in this candidate, so a production trust store refuses to start until the Human Gate pins the real
  root in the cutover build. Production refuses the test root and test signer in any role and every record whose
  environment is not prod. A root is never changed in-band.
- **Time and durable state.** UTC seconds from the host clock, checked against a highest-trusted-time checkpoint.
  Trust state is saved with an HMAC-SHA-384 keyed in the vault from the node's K1; damage, another node's state or a
  different root means re-provision. Stated limit: in the virtual runtime this detects tampering but cannot prove that
  a whole-state rollback did not happen (no hardware counter).
- **Correction 1 (Seat B, PR #5, O6-R7-01).** Revocation is monotonic across base lists: a new base list must carry
  every key revoked so far, by the previous base list or by any addition, or it is refused. Links blocked by additions
  stay blocked under later base lists; nothing in this design lifts a block (whether the gate root may lift one is an
  open Human Gate question, not built here). Regression T-O6-22, including a reloaded trust state; mutant added.
- **Evidence.** 22 custody tests (T-O6-01..22); mutation check extended with 8 custody mutants (each must fail its
  own tests); production vault audit seals and unseals a ZGK1 copy and checks the new entry points.
- **Residual risk (B-05.4, documented):** a compromised K3-op can deny service through additions and extend the
  validity of existing, unrevoked, K3-issued links until its delegation expires (at most 90 days). It cannot create
  a link, change an identity, raise an epoch, lift a revocation or change the trust baseline.
- **Not done here:** the real gate root. It is generated offline by the Human Gate with the production build
  (`python3 tools/gate_keytool.py generate --env prod --out <dir>`), and its fingerprint is pinned in the cutover build.

## What changed from candidate R5 (frozen as tag v52.0.0-rc.2) — R6
Protocol code, vault and wire format unchanged. One addition, for the pre-cutover crate audit item (Human Gate):
- **R-21 Wycheproof edge-case vectors** `tools/wycheproof_kat.py` (`--wycheproof <dir>`). Vectors: C2SP/wycheproof @
  `c0cfeee0654850a5f407628a00381e6e685227cd`, `testvectors_v1`, six ML-KEM-768 / ML-DSA-65 files, each SHA-256 pinned in
  the tool; copies in the repository at `vectors/wycheproof/` (Apache-2.0). ACVP (R-02/R-03) checks correct answers;
  Wycheproof adds hostile and boundary inputs: unreduced, short and long encapsulation keys; wrong-length and
  malleable ciphertexts; corrupted decapsulation-key hash; reversed hint encodings; infinity-norm boundaries;
  use_hint(1, 0); a challenge hash starting with a null byte (strcmp-style comparison); zero public keys;
  rejection-loop KATs; oversized contexts. Production paths are used where they exist (decapsulation from a seed and
  verification are the vault's production operations).
- Result of the delivered run: 868 tests, 866 run, **866 passed**, 0 failed, 2 not applicable. The only permitted
  not-applicable case is fixed in the tool: two `sign_noseed` vectors that load an **expanded** private key with s1/s2
  out of range. The protocol never imports expanded keys (keys are 32-byte seeds held in the vault); the crate's
  deprecated, unvalidated expanded-key decoder aborts the process on such input (observed). Any other unrunnable
  vector is a FAIL.
- Correction 1 (Seat B, PR #3 item a): the R-21 oracle records one outcome per test, accepted (OK, output equals the
  vector), mismatch (OK, output differs) or rejected (the vault refused the input). A valid vector passes only if
  accepted; an invalid vector passes only if rejected, so OK with unexpected output is a FAIL. ML-KEM implicit
  rejection is not an error: Wycheproof lists those ciphertexts as valid with the implicit-rejection key as K. Rerun
  under this oracle: all 316 invalid vectors rejected, 0 mismatch; all 550 valid vectors accepted. A planted invalid
  vector that returns OK with wrong output must be counted FAIL on every run (`oracle_selfcheck` in the report),
  or R-21 fails; the old oracle counted it PASS.
- Correction 2 (Sourcery, PR #4): "rejected" now means the vault refused the input with an input-rejection code
  (E_LEN, E_CRYPTO, E_ARG). Any other non-OK code (E_INIT, E_HANDLE, E_KIND, E_FULL, E_RNG, E_LOCK) is an
  operational "error" and fails every vector, valid or invalid. Key-generation return codes must be OK. A generated
  key that differs from the vector is a mismatch and is never overridden by a later rejection. A second self-check
  plants a real operational failure (decapsulation with a handle the vault never issued, E_HANDLE) on an
  invalid-labelled vector; it must be tallied "error" and FAIL, or R-21 fails. Rerun: 316 invalid rejected with
  input-rejection codes, 0 error; 550 valid accepted, 0 error.
- Correction 2 also stops `tools/p256_audit.py` from scanning `evidence/` (its own earlier output): every rerun
  re-counted the previous report's mentions (252 at R6, 1,388 on the next run; 64 now, stable). Evidence hits are mentions by rule, so
  code-path detection is unchanged (0 hits in zpqc/).
- Crate audit item status (Human Gate, settle before cutover): no independent audit of ml-kem 0.3.7 / ml-dsa 0.1.3 is
  published; the RustSec database shows no open advisory for any crate in `Cargo.lock` (checked 2026-12-11); the three
  2026 RustCrypto ML-DSA issues (decomposition timing, duplicate hint indices, use_hint at r0 = 0) are fixed in 0.1.3.

## What changed from candidate R4 (`ad1b3b61…2284`, tag v52.0.0-rc.1)
**Native secret vault `native/zvault/` (Rust) — targets R-13 (Z2/Z3) and R-02/R-03 (full ACVP).**
- Primitives only from RustCrypto crates, versions pinned in `Cargo.lock` (crates.io, checksummed): `ml-kem` 0.3.7
  (FIPS 203), `ml-dsa` 0.1.3 (FIPS 204), `aes-gcm` 0.11.1, `hkdf` 0.13.0 / `hmac` 0.13.0 / `sha2` 0.11.3, `zeroize`
  1.9.2, `getrandom` 0.3.4, `libc`. No primitive is implemented here. The Python HKDF from R4 is removed. Note for the
  Human Gate: the `ml-kem` and `ml-dsa` READMEs state they have never been independently audited. The alternative is
  `libcrux` (formally verified with hax/F*), whose ML-DSA does not expose the external-μ interface, so 45 ACVP vectors
  (30 sigGen, 15 sigVer) could not run through it.
- **Secrets never exist in Python.** The vault returns opaque, typed 64-bit handles (kind + generation; a stale
  handle never names a new secret). Every operation that needs a secret runs in the vault: ML-KEM keygen/encaps/
  decaps, ML-DSA keygen/sign (hedged, rnd drawn in the vault), HKDF extract/expand, finished MACs, session id,
  AES-256-GCM (nonce = prefix ‖ u64(seq) built in the vault). Derivations are bound to their labels: a traffic-key
  label can only produce a traffic-key handle, and only the "session id" label can produce public output.
- **Z3:** secrets live only in a 576 KiB slot arena that is `mmap`'d, `mlock`'d, `MADV_DONTDUMP` and
  `MADV_WIPEONFORK`. All secret operations run on one vault thread whose 1 MiB stack is our own `mmap`'d, `mlock`'d,
  `MADV_DONTDUMP` memory (plus a guard page). If locking is refused the vault does not start: no unlocked fallback.
- **Fork (correction 1, from the first GitHub CI run).** R5 as first delivered also marked the vault stack
  wipe-on-fork. glibc keeps the vault thread's own descriptor and TLS at the top of a caller-supplied stack and walks
  it in a fork child; on glibc 2.43 (CI) the wiped descriptor crashed the child (T-VLT-05, SIGSEGV). The sandbox runs
  glibc 2.39 and did not show it. Now the stack is not wipe-on-fork; instead a `pthread_atfork` handler holds the call
  lock across `fork()`, so a fork only happens while the vault is idle and its stack already scrubbed. The arena stays
  wipe-on-fork, and a fork child's vault refuses every call. T-VLT-05 now forks 20 times while another thread keeps
  the vault busy.
- **Z2:** a released slot is overwritten with `zeroize`; after **every** operation the vault thread overwrites its
  whole used stack with volatile writes. The vault thread performs zero heap allocations (counted by the library's
  allocator and checked), so no secret can reach the heap.
- Protocol code: `zpqc/crypto.py` and the key schedule in `zpqc/handshake.py` now call the vault; `zpqc/session.py`
  holds handles and zeroizes the KEM decapsulation key and every PRK explicitly (including on abort/abandon/terminate).
  `zpqc/vault.py` is the ctypes binding. Message formats, state machines and policies (a)–(c) are unchanged.

**Evidence tools.**
- `tools/vault_audit.py` (production library): no test/KAT entry point exported; arena and stack Locked == Size,
  VmFlags `lo dd wf` on the arena and `lo dd` on the stack; full session with zero vault-thread heap allocations and no secret left after teardown; no
  elliptic-curve crate in `Cargo.lock`.
- `tools/memscan.py` rewritten: 12 targets (both KEM decapsulation seeds, both KEM shared secrets, PRK_hs, PRK_rk,
  epoch 0 and epoch 1 traffic keys and rekey secrets), obtained only XOR-masked; whole-process scan after teardown;
  positive control must be found in the vault arena and nowhere else. **Negative control:** the same scan against a
  build with the post-operation stack scrub switched off must detect residue on the vault stack, which shows the scan
  can see what the scrub removes.
- `tools/acvp_kat.py` rewritten: **all** ML-KEM-768 and ML-DSA-65 vectors run through the vault's test build —
  keyGen (ek and dk / pk and sk compared), encapsulation with m, decapsulation, decapsulation-key check,
  encapsulation-key check, signing for every interface (external pure via the protocol's own signing function,
  external pre-hash and internal via M′, external μ) and sigVer for every interface.
- **B-R4-01:** each vector is counted once (run + not runnable = vectors, checked per set); "expected signature
  verifies under pk" is a separate cross-check, reported apart.
- **B-R4-02:** the mutation check requires the full policy-test count (counted from `test_policy.py` by AST) and the
  matching exit code (0 baseline, non-zero for each mutant).
- `tools/p256_audit.py`: import allowlist is now exact-match (R4's `cryptography.hazmat.primitives` entry admitted
  every module below it, including `asymmetric.ec`); adds the vault's crate set and a binary scan for EC identifiers.
- New unit tests `tests/test_vault.py` T-VLT-01..05; T-KDF-01 now cross-checks the whole key schedule; T-AEAD-01/02
  run in the vault. Unit tests that must read a secret use the test build's one-time-masked export.

**Three builds, one source.** The runner builds `native/zvault` three times into the output directory (never into
the package), `cargo build --release --locked`: production (no features; used by the protocol audit, P-256 audit and
performance), `test-export` (adds `zv_test_*` import/masked export and `zv_kat_*` ACVP entry points; used by unit tests,
memory inspection, KATs, mutation check) and `control-no-scrub` (negative control only). The production audit checks
that none of the test symbols is exported.

**Runtime.** Python 3.13.x; rustc/cargo 1.97.0 (pinned by `native/zvault/rust-toolchain.toml`); `cryptography` 50.0.1
on OpenSSL 4.0.2 is now a **test reference only** (independent HKDF cross-check) — the protocol imports none of it.
The vault needs about 1.6 MiB of lockable memory: CI raises `RLIMIT_MEMLOCK`, and the devcontainer sets
`--ulimit memlock`. Outside those, check `ulimit -l` (≥ 2048 KiB).

**Still open (not changed by R5):** R-16 frozen-component regression (Human Gate disposition) · R-19 Genesis transport
(qualified separately in `candidates/genesis-transport-r1`; not re-run here) · DEV-1 in-session scope narrowing
(NOT IMPLEMENTED, fail-safe). Carried to transport R2: B-GTX-R1-01. Key custody: O-6.

## Results
See `evidence/QUALIFICATION_REPORT.md` (single run, `--kat` with the pinned vectors, 1,000 trials). This README was
written before that run and is not changed by it.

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
in the native vault (R5; R4 used Python `cryptography` 50.0.1 on OpenSSL 4.0.2). Profile E only; Profile I disabled.

## Run (R5)
```
python3 -I -B run_qualification.py <output dir outside this package> --model <frozen skyfall/model.py> --kat <ACVP vectors dir> --wycheproof <Wycheproof vectors dir> --trials 200
```
Integrity runs first (unlisted file, changed file or bytecode → exit 2), then the vault builds and the runtime
pre-flight (build failure or mismatch → exit 3). The frozen model is Zero R1 (`c2658a1f…`) →
`components/03_Skyfall_RevB_R2.zip` → `skyfall/model.py`, SHA-256 `228afd84…b282`. It is parsed, never executed.
Exit code is 0 only if nothing FAILs.

## History: results of the R4 run (superseded by `evidence/` of this package)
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
