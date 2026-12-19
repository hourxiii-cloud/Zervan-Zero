# candidates/ — frozen candidates, not canon

Nothing here is canon. Both folders are byte-identical to the trees frozen by the Human Gate under their tags
(same Git tree object). Their own READMEs were frozen with the text "NOT FROZEN" written before the freeze; the
tag is the record of the freeze.

| Folder | Tag | Frozen tree | SHA256SUMS.txt |
|---|---|---|---|
| `pqc-r8/` | `v52.0.0-rc.5` (2026-12-12) | `6cc25926b2c2…` | `f9ed1f77127a5094…` |
| `genesis-transport-r3/` | `gtx-revB-r3` (2026-12-12) | `9a1c86f2d018…` | `ebe1051c71af4dff…` |

Each folder's `run_qualification.py` refuses to run if any file differs from its own `SHA256SUMS.txt`.
Existing P-256 baseline remains authorized until a Human-Gate-signed cutover.
`genesis-transport-r3/ci/genesis-transport.yml` is the frozen copy and still names `zero/`; the active workflow is
`.github/workflows/genesis-transport.yml`, which reads the Skyfall model from `core/`.
Earlier candidates (PQC R3, R6, R7; Genesis Transport R2) stay on `main` and under tags `v52.0.0-rc.1`…`rc.4` and `gtx-revB-r2`.
