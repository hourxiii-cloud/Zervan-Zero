# kit/ — verification kit for slim Zero

Zervan runs from `layer1/` without anything in this folder. This folder proves it works.

| Path | Contents |
|---|---|
| `layer1/` | 290 files: 151 tests, 137 validators and 2 data files they read, at the same relative paths they had in Layer 1 |
| `verify_slim.py` | One-command verification (see the root README) |
| `QUALIFIED_TESTS.json` | Regression tests that must pass (2,081 in five test folders; `tests/` 2,016, `candidate/v42/tests` 26). 33 of those in `tests/` run in the bound-history context. 67 describe the v41 and v42 releases and run at their own moments |
| `bound_history/` | The 16 Git objects (3 commits, 9 folder records, 4 files) of the v39 history that the v40 control plane's contracts are bound to, and their list `OBJECTS.txt`. The contracts themselves decide the exact set. `verify_slim.py` uses them only in a throwaway copy, where `origin/main` is a fixed reference to v39 commit `d07023f0`. This qualifies the control plane against its historical contract. It does not show activation on Zero's own main, which the control plane must refuse and which the same step checks |
| `release_moments/` | The history that 67 release tests describe: 915 Git objects (9 commits, 170 folder records, 736 files), of which 707 files are read from Zero's frozen packages and the rest is in `release_history.pack`. Every old code file that runs must equal the file Zero ships, byte for byte. `MOMENTS.json` fixes which test runs at which of four commits and with which references. `EVIDENCE.json` is the claim-to-evidence matrix: 24 of the 67 cannot catch a wrong record, so `test_release_claims.py` proves each of those claims separately. These 24 extra tests are not in `QUALIFIED_TESTS.json` and not in its count. `MAIN_BEFORE_V41_PROMOTION.json` holds two entries of GitHub's activity log as GitHub returned them. They are observed movements of Central's main, not a Git fact, and they are not the synthetic references that the step sets. A pass shows that v41 and v42 were in the stated condition at that commit. It says nothing about how Zero behaves today |
| `cutover/test_classical_units.py` | Classical signing, verification and key generation: refused on the live envelope, correct in a temporary repository with the pre-cutover policy file. Run by `deploy/test_deployment.py`, so by the `envelope-state` job |
| `tools/test_slim_history.py` | Self-test of that step (run by `verify_slim.py`) |
| `EXCLUDED_TESTS.json` | Tests excluded, with the reason. Empty: the last 27 now run at their own moments |
| `CORE_R8_PIN.txt` | SHA-256 of each member of the R8-pinned Zero R1 archive and the path it occupies under `core/` |
| `SLIM_SHA256SUMS.txt` | SHA-256 of every file under `layer1/` and `kit/` (except itself) |
| `migration/` | Central → Zero migration gate, self-test, ratchet, required set and baseline (PR-01); see `migration/README.md` |
| `LEFT_ON_MAIN.txt` | The 59 Layer 1 files that nothing opened or cited on 2026-12-19. Kept as the record of that day |
| `LAYOUT_INVENTORY.tsv` | Where each of those 59 files stands now, and 11 more that the list had missed |
| `RESTORED_FILES.tsv` | The 52 Central files put back, 48 on 2026-12-29 and 4 on 2026-12-31: path, mode, size, SHA-256, Git object ID, state, and which check uses it. This restores placement and adds no behavior: none is functionally connected. What each is used for is in `wiring/` |
| `tools/test_restored_files.py` | Compares the 52 with Central's, uses the ones that can be used (Azimuth and Skyfall manifests, the Skyfall checker, the v47.8 freeze, the JSON files), and repeats every check on damaged copies |
| `wiring/` | What the 55 files restored from Central are used for: one row for each, the AC-08 record writer, two new admission examples, and the points that are open. See `wiring/README.md` |
| `tools/check_names.py` | Fails when two paths differ only in letter case, in the repository or in the assembled layer: they would be one file on most Macs and Windows PCs |
| `tools/verify_zero.py` | Frozen-package verifier against the R8 manifest (one line changed: repository root is two folders up) |
| `tools/ci_gate.py` | PQC qualification gate used by CI (unchanged) |
| `tools/check_pinned_evidence.py` | Resolves every SHA-256 file pin in the Layer 1 records (run by `verify_slim.py`) |
| `qualification/run_r16_regression.py` | R-16 for PQC R8: frozen verifiers before and after the full PQC R8 qualification in one workspace, nothing frozen changed |
| `qualification/run_r19_transport.py` | R-19 for PQC R8: the Genesis Transport R3 qualification over PQC R8, recorded against both candidates by hash |
| `cutover/make_cutover_build.py`, `cutover/check_cutover_build.py`, `cutover/APPROVED_FINGERPRINT.txt` | Build and check the PQC R8 cutover build: frozen R8 with the Human Gate's master gate key fingerprint pinned, nothing else changed; the pin must equal the approved fingerprint |
| `cutover/run_cutover_qualification.py`, `cutover/test_envelope_policy.py` | Qualify the cutover candidate: the cutover build's full qualification re-run, envelope tests T-ENV-01..20 and 23 mutants |
| `cutover/g5_tool.py`, `cutover/CUTOVER_READINESS.md` | The Human Gate's cutover ceremony tool (separate G5 key, Anchor Record, Cutover, Rollback and Abort Records, signed evidence, stage and finish around an immutable release) and the readiness record with the step-by-step ceremony |
| `cutover/verify_envelope_state.py` | Checks the committed envelope state against its anchor, the published GitHub immutable releases (`envelope-state` workflow) |
| `qualification/run_r8_crate_audit.py` | Rust crate audit of PQC R8's native vault: 47-package inventory, checksums, RustSec advisories, yanked status, licenses; unsafe counts recorded |
| `qualification/DEV-1_DISPOSITION.md` | Human Gate disposition of PQC R8 DEV-1: A1.5 scope narrowing met by termination and a new handshake, accepted permanently |
| `qualification/run_dev1_auth_refresh.py`, `qualification/test_dev1_auth_refresh.py` | DEV-1 evidence: T-DEV1-01..09 on a verified copy of frozen PQC R8, plus a mutation check of the 0x04 branch |
| `historical_pins/` | Byte-exact copies of the 4 superseded versions that historical pins name (from the Central archive). `f8c437c/` and `466d333/`, added on 2026-12-30, hold earlier versions of three files, each under the Central commit it comes from: the 5.6 definitions, the v48.1.3 canonical entry and its component registry. No pin names them. They are kept so that choosing the later version loses nothing |
| `PINNED_EVIDENCE_RECORD.json` | Pins that do not resolve to current bytes, each with its reason and where the pinned bytes are |
| `vectors/` | NIST ACVP and Wycheproof vectors used by the PQC qualification (unchanged) |

Some validators and the PMC seal read `tests/`; that is why `verify_slim.py` assembles `layer1/` and `kit/layer1/`
together in a temporary directory before running anything. They never share a path.
