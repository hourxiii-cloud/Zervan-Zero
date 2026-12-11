# candidates/ — NONCANONICAL-CANDIDATE

Nothing here is canon. Nothing here is frozen unless the Human Gate calls a freeze.

## pqc-r3/
PQC clean replacement (suite 0x0001: ML-KEM-768 / ML-DSA-65 / AES-256-GCM / HKDF-SHA-384), B2 candidate R5.
Its own `SHA256SUMS.txt` covers every file in the folder; `run_qualification.py` refuses to run if anything changed
(exit 2), builds the native vault (`native/zvault`, Rust, `cargo build --locked`) outside the folder, and refuses to run
on any other runtime, including missing version values (exit 3).

R5 = R4 (`ad1b3b61…2284`, frozen as tag `v52.0.0-rc.1`) + native secret vault: every secret is held in mlock'd,
non-dumpable, wipe-on-fork memory and used only on a locked vault-thread stack that is overwritten after every
operation; Python holds opaque handles only. Primitives from RustCrypto crates pinned in `Cargo.lock`. Full FIPS 203/204
ACVP KATs through the vault (vectors in `vectors/acvp/`, NIST ACVP-Server @ `c719d09b…88bc`, hash-pinned).
Folds in B-R4-01 (each vector counted once; sigGen cross-check reported apart) and B-R4-02 (mutation check requires the
full test count and the matching exit code). Wire protocol unchanged.
Correction 1 (first GitHub CI run): vault stack no longer wipe-on-fork; fork is held off while the vault is busy
(pthread_atfork). The R5 fork test crashed on glibc 2.43 in CI and passed on the sandbox's glibc 2.39.

Status: B2 NOT QUALIFIED. FROZEN as tag v52.0.0-rc.2 (Human Gate). Seat B: conditional concurrence; B-R5-01 closed (CI depth 200).
Delivered run: 87/87 tests; requirements 18 PASS · 0 FAIL · 2 NOT RUN · 1 NOT IMPLEMENTED (R-13, R-02, R-03 now PASS).
Open: R-16 frozen-component regression NOT RUN (Human Gate disposition) · R-19 Genesis transport NOT RUN here
(qualified in `genesis-transport-r1`) · DEV-1 scope narrowing NOT IMPLEMENTED. Existing P-256 baseline remains
authorized until a Human-Gate-signed cutover.

## genesis-transport/
Genesis Transport Rev-B, candidate R2 (+ corrections 1-3). FROZEN as tag gtx-revB-r2 (Human Gate). NOT QUALIFIED.
B-GTX-R1-01 closed (keys required); link id required; Sourcery findings fixed; R-19 runs frozen PQC v52.0.0-rc.2.
Provisioning rule (O-6): each link has its own keys and its own link id. Seat B + Seat C concur; CI green.
