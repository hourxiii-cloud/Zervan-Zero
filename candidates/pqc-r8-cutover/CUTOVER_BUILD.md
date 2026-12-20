# PQC R8 cutover build

Frozen PQC R8 (`candidates/pqc-r8`, tag `v52.0.0-rc.5`, SHA256SUMS `f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2`) with the Human Gate's master gate
key (K3) fingerprint pinned in `zpqc/trust_root.py`. Built by `kit/cutover/make_cutover_build.py` (Human Gate approval
2026-12-20). Differences from frozen R8, and nothing else (checked by `kit/cutover/check_cutover_build.py`):

1. `zpqc/trust_root.py`: `PROD_ROOT_FP = bytes.fromhex("ab1a333dc13f62aab7db3a66266919c9ae8ab394bcb79ba83a8502fe4da7c3cf098ae5f84cd08a30fd698f7ea1b929ec")`
2. `tests/test_custody.py`: T-O6-17 checks the built pin is exactly this fingerprint and not a test key (frozen R8
   asserted the pin was empty).
3. This file.
4. `evidence/`: this build's own qualification run.
5. `SHA256SUMS.txt`: regenerated.

The README is R8's, unchanged: where it says the production pin is empty, this build differs only as listed above.
Not frozen, not qualified until the Human Gate says so. Virtual/model scope.
