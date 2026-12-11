# candidates/ — NONCANONICAL-CANDIDATE

Nothing here is canon. Nothing here is frozen unless the Human Gate calls a freeze.

## pqc-r3/
PQC clean replacement (suite 0x0001: ML-KEM-768 / ML-DSA-65 / AES-256-GCM / HKDF-SHA-384), B2 candidate R4,
committed exactly as delivered: zip SHA-256 `ad1b3b61040b9d17944912336cc9f4f1fff1ef7b75e01214bf67eb0b36772284`.
Its own `SHA256SUMS.txt` covers every file in the folder; `run_qualification.py` refuses to run if anything changed
(exit 2) or if the runtime is not the qualified one, including missing version values (exit 3).

R4 = R3 (`41ea6b8a…2249`) + FIPS 203/204 ACVP known-answer tests (vectors in `vectors/acvp/`, NIST ACVP-Server @
`c719d09b…88bc`, hash-pinned) + fail-closed pre-flight + policy mutation check in every run. `zpqc/` unchanged since R2.
The KAT result of record is CI (`--kat vectors/acvp`); the package's own evidence ran without network.

Status: B2 NOT QUALIFIED. Awaiting Seat B review of the R4 delta.
Open: R-13 Z2 zeroization FAIL · R-02/R-03 KATs only partly runnable through the library (encaps/decaps/signing need
the Rust/C build) · DEV-1 scope narrowing NOT IMPLEMENTED · frozen-component regression NOT RUN · Genesis transport
O-1 NOT RUN. Existing P-256 baseline remains authorized until a Human-Gate-signed cutover.
