# Zervan-Zero — Slim

**Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline**
Human Gate: AJ (sole authority) · Table: Seat B + Seat C · Gemini: No Seat
Version: `52.0.0` (see `VERSION`; tag `v52.0.0` on `e97de86`). No canon promotion is made by this repository.
**Envelope: PQC-R8 active (ML-DSA-65); P-256, ECDSA-SHA512 and RSA-PSS-SHA512 disabled** since the Human Gate's
G5-signed cutover of 2026-12-20 (anchor release `cutover-anchor-1`).

This is the slim Zero: Zervan itself, with the development, testing and history material moved out of the way.
What Zervan needs to run is here; what proves it works sits beside it in `kit/`; the frozen source packages it was
taken from stay on `main` and under their tags as provenance.

**Start here:** [`docs/INSTANTIATE.md`](docs/INSTANTIATE.md) (how to use and instantiate Zero),
[`docs/MODULES.md`](docs/MODULES.md) (modules, tools and services) and
[`docs/PQC_V52_ENGINEERING.md`](docs/PQC_V52_ENGINEERING.md) (the engineering record of the PQC integration in
v52.0.0).

## Layout
| Path | Status | Contents |
|---|---|---|
| `core/` | FROZEN-CURRENT | Zero R1 instantiation package, unchanged: 12 files, byte-identical to the R8-pinned archive (`c2658a1f…fdc48`) |
| `layer1/` | SLIM CANDIDATE (Human Gate review) | 686 files: the 685 of the slim selection (the Layer 1 system Zervan runs, taken from the frozen Layer 1 rebuilt spine plus the corrections listed below) and `layer1/envelope/envelope_policy.py`, added by the PQC cutover (PR #39) |
| `candidates/pqc-r8/` | FROZEN (tag `v52.0.0-rc.5`), not canon | PQC R8, byte-identical to the tagged tree |
| `candidates/genesis-transport-r3/` | FROZEN (tag `gtx-revB-r3`), not canon | Genesis Transport R3, byte-identical to the tagged tree |
| `candidates/pqc-r8-cutover/` | ACTIVE (v52.0.0), not canon | The cutover build: frozen PQC R8 whose only functional change is the pinned master gate key fingerprint; the matching test, a build note, its evidence and its sums also differ (`SHA256SUMS.txt` `ab8bd371…f871e`; proven by `kit/cutover/check_cutover_build.py`) |
| `ENVELOPE_POLICY.json`, `cutover/` | ACTIVE (v52.0.0) | The signed envelope state (PQC-R8) and the six G5 records it rests on; anchored in release `cutover-anchor-1` |
| `docs/` | Documentation | Instantiation guide, module and tool guide, PQC v52.0.0 engineering record |
| `kit/` | Verification kit | Tests and validators for `layer1/` (290 files, mirrored paths), test vectors, `verify_slim.py`, `tools/` |
| `manifests/` | FROZEN-CURRENT | R8 manifest, FULL AND CLEAN FREEZE (AJ), SHA-256 `e8039742…99c0` |

## Verify
```
python3 -m venv /tmp/venv && /tmp/venv/bin/python -m pip install -q -r requirements.txt jsonschema==4.26.0 && source /tmp/venv/bin/activate
python3 -I -B kit/verify_slim.py
python3 -I -B kit/cutover/verify_envelope_state.py
```
Use a virtual environment: `python3 -I` ignores the per-user package folder, so packages installed with a plain
`pip install` in a Codespace are not visible to it (found during the cutover ceremony). Full steps:
[`docs/INSTANTIATE.md`](docs/INSTANTIATE.md).
`verify_slim.py` checks every file against `kit/SLIM_SHA256SUMS.txt` (nothing missing, nothing unlisted), assembles
`layer1/` + `kit/layer1/` in a temporary directory, and runs the gates, `make check`, release authority, the Layer 1
harnesses, the qualified regression list and the core verifier. The repository is never written. The candidates are
qualified by their own workflows (`.github/workflows/pqc-candidate.yml`, `genesis-transport.yml`).

## How `layer1/` was chosen (measured, not assumed)
Source: the frozen Layer 1 rebuilt spine (digest `94f34813…e461`, 1,024 files) plus the five Truth-Sync R1 overlay
files, the AC-09 fix and the one runtime dependency the spine had lost. Every gate, test, validator, harness and
operation was run under `strace` and each file was classed by what actually opened or cited it, then a reference
closure was taken to a fixed point:
- **Kept (685):** 99 canon, 289 data, 32 runtime, 255 cited by kept files, plus 2 FastCDC profile files cited by kept documents in lower case (`chunking/fastcdc/1/...`), found by a case-insensitive recheck. Plus the 8 pinned frozen sources restored for instantiation (item 7 below). The folder was renamed from `Chunking/FastCDC/1/` to `chunking/fastcdc/1/` (Human Gate, 2026-12-19) so the documented paths and the `zervan://chunking/fastcdc/1` identifier resolve on case-sensitive file systems.
- **Kit (290):** 151 tests and 137 validators, plus 2 data files they read (a promotion schema and the Skyfall buffer-leap config), found by a split-path recheck. Zervan does not need them to run; they prove it.
- **Left on `main` (59):** files nothing opened or cited (listed in `kit/LEFT_ON_MAIN.txt`).

Corrections carried in `layer1/` (each was verified in the measurement run):
1. Truth-Sync R1: C-1 inherited bindings, C-3 read-only Ring 5 preflight, C-4 AC-06 seam forms, C-6 README
   governance lines.
2. AC-09 ledger lock race fixed (`candidate/v40/runtime/transition_writer.py`): 0 failures in 4,000 runs vs 9–64 per 1,000 before.
3. `Zervan_Architecture_Friction_CR_CLEAN_FULL_FREEZE.zip` restored (read by release authority).
4. Executable bits restored on `tools/pmc_admit.sh` and `tools/pmc_seal.sh` (lost inside the frozen spine zip).
5. v48.1.3 Version-Reference Authority Correction (Human Gate approved 2026-12-19): release-family-agnostic
   scanner and classifier bound to `VERSION.json`, inventory schema 2.0 regenerated over the slim view
   (3,015 entries), release-authority validator checks the inventory, focused tests. Built from the original
   correction package files, merged onto the later validator checks (Architecture Friction, GOLD), with the
   compact spelling `v4813` classified as the active release and the scanner's read-only `--check` kept.
6. PMC admission records (defect found by Seat B on `51a03782`): two admissions in the same second against
   the same commit wrote one file (sequential: the second overwrote the first; concurrent: both wrote into
   one record). `tools/pmc_admit.sh` now claims each record file atomically (noclobber, O_EXCL); a second
   record in the same second is named `_2`, `_3`, ...; each record states its `ADMIT_ID`.
7. Pinned evidence restored (2026-12-19, found while preparing instantiation): the Layer 1 initiation statement
   requires inherited dependencies to resolve "through the registered source paths and preserved hash
   references". Seven pinned frozen sources were not in the frozen Layer 1 spine and so not in slim Zero:
   `SPIDER_R1_CLEAN_FULL_FROZEN_STAGE.zip`, `ZERVAN_CR_2026_10_15_v4813_GOLD_CLEAN_FULL_FREEZE.zip`,
   `Zervan_v47_8_Flow_Math_Port.zip`, `canonical/azimuth/AZIMUTH_CR001_REV3_CANONICAL_SOURCE.zip`,
   `skyfall_buffer_leap_clean_frozen_v48_1_3.zip`, `Zervan_v42_1_1_ROOT_OVERLAY.zip`,
   `Spider_R2_Full_Persona_Correction_Candidate.zip`. Each was restored from the Central archive, byte-identical
   to its pin. The Skyfall v48.1.1 parent, `skyfall_mobius_clean_frozen_v48_1_1.zip`, was supplied by the Human
   Gate and matches its pinned zip and manifest digests; its validator recomputes the pinned identity (PASS). `kit/tools/check_pinned_evidence.py` now checks every SHA-256 value in every Layer 1 JSON record
   (199) on every run. 165 resolve directly; the other 34 are listed with reasons and the location of their
   bytes in `kit/PINNED_EVIDENCE_RECORD.json` (28 in this tree at another path, 4 superseded versions originally only in the Central archive,
   2 computed identity receipts of the Skyfall v48.1.1 parent, recomputed by its validator).
   The 4 superseded versions are also copied byte-for-byte into `kit/historical_pins/<Central commit>/<path>`,
   and the check confirms each copy, so every pinned byte is inside Zero.

## Provenance
Everything removed from this branch is still on `main` at `3b9c238` and in the frozen archives the R8 manifest pins:
Zero R1 `c2658a1f…fdc48`, Layer 1 rebuilt `9b6e913e…dceff`, Flow/Submask `b7f4fd98…6b07`. Earlier PQC and Genesis
Transport candidates remain under tags `v52.0.0-rc.1`…`rc.4` and `gtx-revB-r2`.

## Envelope policy
`ENVELOPE_POLICY.json` says which signature suite Zervan's envelope tools may use (`layer1/envelope/envelope_policy.py`).
Since 2026-12-20 it is **PQC-R8**: ML-DSA-65 only; ECDSA-SHA512, P-256 and RSA-PSS-SHA512 are refused. The Human
Gate's G5-signed cutover switched it from the P-256 baseline (anchor release `cutover-anchor-1`, published
2026-12-20T21:03:37Z; merge `e97de86`); no mixed mode, no fallback.
Open item: Layer 1's compiler (`sign_manifest`) and validator (`verify_signature`) implement only the classical
algorithms, so both now refuse. PQC manifests are signed and verified through `pqc_sign_manifest` /
`pqc_verify_manifest` in the envelope module; an ML-DSA-65 algorithm in the Layer 1 manifest format is not built yet
(see `docs/PQC_V52_ENGINEERING.md`, open items). After a cutover, P-256 returns only through a signed rollback record (restoring the old file is refused);
an activation published but never finished is undone by a signed abort record. Without complete Git history the
baseline is indeterminate and every envelope operation is refused.
The module verifies the state itself (hashlib and `cryptography`, no candidate code), and every transition is anchored
in a GitHub immutable release, checked by the `envelope-state` workflow. Readiness, the ceremony and rollback:
`kit/cutover/CUTOVER_READINESS.md`.

## Versioning rule
- The repository is at `v52.0.0` (tag on `e97de86`, immutable release), the PQC cutover. `v51.1.0-revB` is the frozen
  pre-PQC baseline; `v52.0.0-rc.1`…`rc.5` are the PQC candidates; `v52.0.0-rc.6` is the pre-activation freeze and
  rollback package.
- `v52.0.0` was tagged only together with the Human-Gate-signed cutover record, as this rule required.
- The Genesis line `vTemporal.51.1.0 · Rev-B` names the processor baseline, not the repository version, and is
  unchanged.

## Codespaces
`.devcontainer/` pins Python 3.13, `cryptography==50.0.1` and Rust 1.97.0 (the PQC native vault,
`candidates/pqc-r8/native/zvault`), adds the GitHub CLI, and raises the lockable-memory limit the vault needs.
