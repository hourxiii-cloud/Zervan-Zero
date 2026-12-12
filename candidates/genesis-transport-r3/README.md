# ZERVAN Genesis Transport — Rev-B Candidate R3

Human Gate: AJ (sole authority) · Built by Seat C · For independent review by Seat B
Status: **NONCANONICAL CANDIDATE — NOT FROZEN — NO CANON PROMOTION** (R2 frozen as gtx-revB-r2, untouched)
Baseline: Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline. Virtualized runtime, AI-native.
Repository path: `candidates/genesis-transport-r3/`. Built together with PQC candidate R8 (`candidates/pqc-r8`).

## What changed from R2 (frozen as gtx-revB-r2)
Converged H-5 + Transport R3 design (Seat B full design concurrence; Human Gate authorized the build).
- **O-6 admission at Link construction** (`gtx/o6.py`). `Link` requires `admissions=((Admission, TrustStore) for end
  A, (Admission, TrustStore) for end B)` and `now` (UTC seconds). Each Admission must be a real
  `zpqc.custody.Admission` and is confirmed by a fresh `admit()` against its own TrustStore (another store, a
  substitute object, stale evidence after a block, revocation or new epoch: refused). Both ends must be admitted
  under the same certificate binding and name each other. Refusal happens before anything is built: no Link object
  exists without confirmed admission.
- **One link id, end to end (H-2).** The Link's 48-byte link id must equal the admitted O-6 link id: the id the gate
  root issued and the PQC handshake signs. Gate tags keep binding it as before.
- **PQC pin moved from R5 to R8.** `tools/r19_integration.py` pins `candidates/pqc-r8/SHA256SUMS.txt`
  (`f9ed1f77…53a2`): every listed file checked, nothing unlisted, before anything is built or run.
- **R-19 over R8.** Every simulated Link is built from the two PQC endpoints' O-6 admissions. New case
  `h5_block_and_lift`: a K3-op block ends the live session at its next rekey (R8 re-admission) and refuses a new
  Link (stale evidence and fresh admission both refused); a gate-root lift with its decision reference restores the
  same link id and a new session runs on it. `rate_order_content` also checks that the Link, both endpoints and the
  signed handshake binding all carry the same link id.
- **Tests and mutants.** G-02 gains the admission refusals (missing, wrong count, missing time, another link id,
  wrong store, ends not naming each other, substitute object, stale after block) and the recorded binding;
  mutants M16..M19 (no admission, link id not compared, admission not re-confirmed, substitutes accepted).
- **Runner.** `--pqc` is required (suites 2-4 need the PQC package for admissions; `ZPQC_PACKAGE`,
  `ZPQC_VAULT_LIB`). Workflow `.github/workflows/genesis-transport.yml` now runs R3 against `candidates/pqc-r8`.

## What changed from R1
- **B-GTX-R1-01 closed.** `Link` refuses to start without provisioned keys for exactly both streams (each bytes,
  ≥ 32 B). R1 silently made predictable gate keys from the simulation seed when none were given. Simulator keys now
  come only from `tests/testkeys.py` (TEST ONLY), which the library never imports. The seed drives only the simulated
  channel. New G-02 checks (4 families, 21 checks): missing/partial/short/wrong-type/extra keys refused; the gate uses
  the provisioned key, not a seed-derived one; no `randbytes`/`getrandbits` in `gtx/`; `gtx/` never imports the test
  keys. New mutant **M10** restores the seeded default keys and is caught by G-02.
- **R-19 re-pinned to the frozen PQC v52.0.0-rc.2** (candidate R5, native vault): `SHA256SUMS.txt` pin
  `5a666782…5036`, all 54 listed files verified before import. The runner builds that package's vault (production
  build, `cargo build --locked`) into the output directory and records its hash; pre-flight adds rustc/cargo 1.97.0.
  R1 was pinned to v52.0.0-rc.1, which main no longer carries.
- Loss acceptance is now the Human Gate threshold (≥ 99.9% handshake and first-attempt rekey), no longer a proposal.
- CI: Rust toolchain step, lockable-memory limit for the vault, CI depth 200 trials (Human Gate ruling), reports only
  in the artifact. The delivered evidence uses the same 200-trial depth, so CI is an exact-depth reproduction.
- **Link id required (Human Gate, 2026-12-11).** `Link` refuses to start without a provisioned 48-byte link id. R1
  defaulted it to a fixed placeholder, so every unnamed link carried the same identity and the gate's IDENTITY check
  passed everywhere. The link id is bound into every gate tag and names the link. (Correction 2: inside R2 each link
  has its own endpoints, so attribution to a link is implicit; passing the link id to a receiver shared by several
  links is a table-design item, because it changes the frozen PQC receive interface.) New G-02 checks (4 families): missing/short/long/wrong-type id
  refused; the gate and signers use the provisioned id; a tag made on one link is denied IDENTITY on another link with
  the same keys; no default id in `gtx/`. New mutant **M11** restores the shared default id and is caught by G-02.

## Correction 2 (Sourcery review of PR #2, every finding checked against the code)
Fixed:
- **PQC verified before it is built.** The runner checks the pinned PQC package (every listed file, and now also
  nothing unlisted, e.g. a planted `build.rs`) before cargo touches it; a mismatch exits 2 with nothing built.
- **Bounded memory.** Replay acceptance is a sliding window: a nonce at or below (highest committed − 4,096) is
  REPLAY. Storage: the used-nonce set holds at most 8,192 entries (2 × REPLAY_WINDOW; pruned back to the window when
  it passes that). Stream trace, gate audit and delivery log keep the last 4,096 entries. The channel's delay map
  holds at most 9 revolutions (pruned when a new revolution starts with more than 8 stored). G-02 runs 12,800
  movements and checks these exact bounds. (Correction 2, Seat B finding: the first wording said 4,096 and "only the
  current revolution"; the bounds above are what the code does and what the tests assert.)
- **Malformed requests fail closed.** A request object missing fields is denied and recorded; it no longer raises.
- **Signer has no identity override.** `Signer.sign` always uses its own stream and link id; attack tests build their
  requests with `tests/testkeys.py`.
- **Gate validity windows validated** at construction (integers, from ≤ until).
- **R-19 checks tightened:** rekey success needs both sides admitted, both switched, both drains done, no rekey
  failure; delay needs ≥ 100 of 200 records, in order, only sent records; live gate denial needs exactly the 49
  expected records (the withdrawn one is the record of the denied revolution). Transport delay test needs a
  non-empty delivery.
- **Pre-flight:** `cryptography` is no longer required (R-19 uses only the PQC vault). CI installs Rust 1.97.0 by name.
- **README:** run command and package paths corrected.
- New mutants M12–M15 (window pruning removed, malformed-request dereference, window not validated, signer override
  restored); all 15 caught.
Recorded, not changed:
- **Provisioning rule:** every link needs its own keys AND its own link id. The link id separates links only because
  keys differ: a holder of a shared key can sign any id (now shown by a G-02 check). Belongs to O-6.
- **Single-threaded by contract:** concurrent calls into one Stream are not supported (Sourcery: concurrent replay).
- **opengrep subprocess alerts (4):** argument lists, no shell, runner-owned paths: no injection path.

Everything below is carried from R1 unless marked.

## What this is
The Nov 21 Genesis–Sextant AUTH-FIRST candidate, rebased to Rev-B and requalified from scratch, then used as the
transport for the frozen PQC candidate (R1: v52.0.0-rc.1; R2: v52.0.0-rc.2) to run R-19 / O-1.

Human Gate decision (2026-12-11): **full 512 B envelope per direction per revolution.**

| | Nov 21 candidate | This candidate (Rev-B) |
|---|---|---|
| Frame | 128 B per direction (32 B id + 96 B payload), 256 B exchange | 512 B per direction, 4 × 128 B (T1–T4); 128 slots × 4 B; 381 / 127 / 4 |
| Clock | none (step function) | 1,542 movements/s; 32 per revolution = 48.1875 Hz; transactions 192.75 Hz; strokes 96.375 Hz; exact rationals |
| Phases | 0–31, IN 0–15 / OUT 16–31 | P01–P32 per stream; quarters N E S W carry T1 T2 T3 T4; CONVERGE P01–16, DISCHARGE P17–32 inside each stream |
| Directions | one frame each way, same machine | two clock-locked streams, one per direction |
| Gate | HMAC-SHA-256, auth first | HMAC-SHA-384, auth first; binds stream, link id, revolution, phase, nonce, loaded-envelope SHA-384 and declared SHA-384 |
| Retired figures | 4,060 / 4,064 bits, 460 Hz | absent (checked in code) |

## Transport contract under qualification
- One envelope per revolution per direction, loaded at P01. A transaction is emitted when its quarter completes.
- Every movement that carries an envelope is authorized by the gate first. A denial changes no state; the clock
  still turns, and that revolution's envelope is withdrawn.
- Delivery at the next revolution boundary, only if all four transactions arrived (fail-closed, no partial
  envelope); at most once and in order per stream. Nothing is added to the 512 B envelope; assembly uses the
  revolution index from the shared clock.
- Lossy by contract: per-transaction loss q gives envelope loss 1 − (1 − q)⁴.

## Run (from the repository root)
```
python3 -I -B candidates/genesis-transport/run_qualification.py <out dir outside the package> --model <frozen skyfall/model.py> --pqc candidates/pqc-r3 --trials 200
```
Integrity first (exit 2); runtime pre-flight (Python 3.13.x; exit 3); with --pqc the PQC package is verified against
its pin before anything in it is built (exit 2), then rustc/cargo 1.97.0 and the vault build (exit 3).
Exit 0 only if every item PASSes. Suites 1–4 need only the Python standard library.
`ci/genesis-transport.yml` is the CI workflow (a copy lives at `.github/workflows/genesis-transport.yml`; package at
`candidates/genesis-transport/`).

## R1 results (history; R2 results are in `evidence/QUALIFICATION_REPORT.md`, 200 trials)
| Item | Result | Evidence |
|---|---|---|
| G-01 Reference, timing, closure, frozen-model cross-check, retired figures absent | PASS | 1,039 checks; frozen Skyfall model `228afd84…b282` parsed, not executed |
| G-02 Transport and delivery contract | PASS | 80,089 checks, 42 families |
| G-03 Authenticated interaction (rebased) | PASS | 74,400 assertions, 27 families, 200 scenarios |
| G-04 Authentication-first regressions (rebased) + live-link denial | PASS | 38,580 assertions, 35 families, 250 scenarios |
| G-05 Mutation check | PASS | 9 of 9 injected defects caught by their suite |
| R-19 Frozen PQC v52.0.0-rc.1 over this transport | PASS | below |

The mutation check found one gap during the build: emitting transactions at the wrong phase was not caught.
A test was added (`transaction_emitted_when_quarter_completes`) and the mutant is now caught.

**R-19 / O-1.** The PQC package is imported read-only after its `SHA256SUMS.txt` matches the pin `d55a1a19…6e57`
and every listed file matches. All seven shared constants agree.
- Rate, order, content: 1,542 records I→R, one per revolution, delivered in order and byte-exact;
  48.1875 envelopes/s measured on the stream.
- Loss (1,000 trials per row; handshake and first-attempt rekey success, p99 / max seconds):

| Envelope loss | Transaction loss | Handshake | Rekey | Handshake p99 / max | Rekey p99 / max |
|---|---|---|---|---|---|
| 0% | 0 | 100% | 100% | 0.789 / 0.789 | 1.868 / 1.868 |
| 1% | 0.251% | 100% | 100% | 1.162 / 1.287 | 2.304 / 2.490 |
| 5% | 1.274% | 100% | 100% | 1.556 / 1.951 | 2.656 / 2.968 |
| 10% | 2.600% | 100% | 100% | 1.847 / 2.179 | 3.092 / 3.466 |
| 20% | 5.426% | 100% | 100% | 2.594 / 3.030 | 3.818 / 4.649 |

  Every maximum is inside T_HS 15 s and T_RK_TOTAL 45 s. ≥ 99.9% is the proposed acceptance; the Human Gate sets it.
- Duplication (50%): no record delivered twice. Delay (0–2 revolutions): in order, no duplicates, session stays
  admitted; 32 late envelopes dropped by the transport, so 175 of 200 records arrived (Profile E does not resend
  application data; that is end-to-end loss, recorded, not a transport failure).
- Restart: both streams restarted mid-session, session survives (99 of 100 records); restart mid-handshake recovers.
- Live gate denial: one corrupted gate tag withdraws exactly one envelope; session continues (49 of 50).

**O-1 answer from this transport:** one stream per direction at 48.1875 Hz; in order; at most once; lossy.
Profile I stays disabled (I-1 requires no loss).

## Scope and open items
- Virtualized runtime, qualified against the virtualized model. Loss, duplication, delay and restart are injected
  into the virtual link to exercise the contract. Single-threaded; no crash atomicity or durable nonce store.
- Gate key: a provisioned per-stream link key. It cannot be derived from the PQC session, because the PQC
  handshake travels over this transport before any session key exists. Key custody joins O-6 (Human Gate).
- Correction to the Nov 21 wrapper (not used here): it marked B2 PASS before running the tests, so a timeout
  reported PASS with an error and exit 3.
- R-19 is recorded here. The frozen PQC report (v52.0.0-rc.2) keeps R-19 NOT RUN; carrying this result into a
  future PQC report is a Human Gate decision.