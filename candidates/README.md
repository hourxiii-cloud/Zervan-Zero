# candidates/ — NONCANONICAL-CANDIDATE

Nothing here is canon. Nothing here is frozen unless the Human Gate calls a freeze.

## pqc-r3/
PQC clean replacement (suite 0x0001: ML-KEM-768 / ML-DSA-65 / AES-256-GCM / HKDF-SHA-384), B2 candidate R2,
committed exactly as delivered: zip SHA-256 `28374ec92666107cb27c3981e954c2886720f34675fd663364d340e752c3926f`.
Its own `SHA256SUMS.txt` covers every file in the folder; `run_qualification.py` refuses to run if anything changed.

Status (Seat B, 2026-12-11): A1 design chain R3 → R3.4 PASS. B2 NOT QUALIFIED.
Open: R-13 Z2 zeroization FAIL · DEV-1 scope narrowing NOT IMPLEMENTED · FIPS 203/204 ACVP KATs NOT RUN ·
frozen-component regression NOT RUN · Genesis transport O-1 NOT RUN.
Next candidate (R3): runtime version pre-flight + Seat B's three policy regression tests.
Existing P-256 baseline remains authorized until a Human-Gate-signed cutover.
