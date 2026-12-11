# Zervan-Zero

**Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline**
Human Gate: AJ (sole authority) · Table: Seat B + Seat C · Gemini: No Seat
Version: `51.1.0-revB` (see `VERSION`). No canon promotion is made by this repository.

Zero is the clean, referenceable baseline any enterprise architecture can build from. This repository holds it
frozen exactly as approved, with candidate work kept separate and labeled.

## Layout and status labels
| Path | Status | Contents |
|---|---|---|
| `zero/` | FROZEN-CURRENT | The instantiation set, extracted file by file from the frozen packages |
| `manifests/` | FROZEN-CURRENT | R8 manifest, FULL AND CLEAN FREEZE (AJ), SHA-256 `e8039742…99c0` |
| `candidates/pqc-r3/` | NONCANONICAL-CANDIDATE | PQC clean replacement, B2 candidate R5 (not qualified, not frozen; R4 frozen at tag v52.0.0-rc.1) |
| `tools/` | Repository tooling | `verify_zero.py` (frozen-package verification), `ci_gate.py` |

Instantiation set (from the R8 manifest):
| Package | SHA-256 |
|---|---|
| Zero R1 | `c2658a1fbea43caf8c9c585b46f61ea80e7dcca9cbbf3633844e4a15a30fdc48` |
| Layer 1 rebuilt | `9b6e913ea39cc09a32264e672e948b439e94e995fa45320ac57baf57b20dceff` |
| Flow/Submask | `b7f4fd9881e591e05ae1947ba7d84064e674c10a731ebedc1f166c3fc0de6b07` |

## Bringing frozen packages in
GitHub refuses single files over 100 MB, and Layer 1 is 250 MB, so packages are extracted and committed as files,
not as zips. For each package:
```
python3 -I -B tools/verify_zero.py zip <package.zip>
# extract into zero/<name>/ (nested component zips may be extracted into a folder of the same name minus .zip)
python3 -I -B tools/verify_zero.py extract <package.zip> zero/<name>/
```
`extract` PASS proves every file in the frozen zip is present byte-for-byte, with nothing extra. Commit only after PASS.
`python3 -I -B tools/verify_zero.py list` shows every package in the R8 manifest with its status label.

## Versioning rule
- The repository starts at `v51.1.0-revB`: the frozen baseline, unchanged by being moved here.
- The PQC work travels as `v52.0.0-rc`. A major version is earned by a breaking change: replacing P-256 with
  ML-KEM/ML-DSA means old and new endpoints cannot interoperate.
- `v52.0.0` is tagged only together with a Human-Gate-signed cutover record.

## Codespaces
`.devcontainer/` pins Python 3.13, `cryptography==50.0.1` (test reference) and Rust 1.97.0 (the PQC candidate's native
vault, `candidates/pqc-r3/native/zvault`), and raises the container's lockable-memory limit, which the vault needs.
CI (`.github/workflows/pqc-candidate.yml`) runs the candidate's qualification on every change to it. `tools/ci_gate.py`
fails the build on any integrity problem, any failed test, or any non-PASS result that is not a known, tracked open
item (today: R-16 and R-19 NOT RUN, DEV-1 NOT IMPLEMENTED), so a new failure cannot hide behind an old one.
