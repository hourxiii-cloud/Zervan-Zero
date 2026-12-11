# candidates/ — NONCANONICAL-CANDIDATE

Nothing here is canon. Nothing here is frozen unless the Human Gate calls a freeze.

## pqc-r3/
PQC clean replacement (suite 0x0001: ML-KEM-768 / ML-DSA-65 / AES-256-GCM / HKDF-SHA-384), B2 candidate R3,
committed exactly as delivered: zip SHA-256 `41ea6b8a36c351993af34561612b3caa743e00658603793b641366a53b442249`.
Its own `SHA256SUMS.txt` covers every file in the folder; `run_qualification.py` refuses to run if anything changed
(exit 2) or if the runtime is not the qualified one (exit 3).

R3 = R2 (`28374ec9…926f`) + runtime pre-flight + Seat B's three policy regression tests (T-POL-01/01b, 02, 03).
Protocol code (`zpqc/`) unchanged from R2. Result: 79/79 tests; 15 PASS / 1 FAIL / 4 NOT RUN / 1 NOT IMPLEMENTED.

Status: B2 NOT QUALIFIED. Awaiting Seat B review of the R3 delta.
Open: R-13 Z2 zeroization FAIL · DEV-1 scope narrowing NOT IMPLEMENTED · FIPS 203/204 ACVP KATs NOT RUN ·
frozen-component regression NOT RUN · Genesis transport O-1 NOT RUN.
Existing P-256 baseline remains authorized until a Human-Gate-signed cutover.
