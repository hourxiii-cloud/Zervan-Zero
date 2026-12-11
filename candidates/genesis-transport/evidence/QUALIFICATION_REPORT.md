# ZERVAN Genesis Transport Rev-B — Candidate R2 Qualification

Human Gate: AJ (sole authority) · NONCANONICAL CANDIDATE — NOT FROZEN — NO CANON PROMOTION

Integrity: PASS · Runtime: python 3.13.18, pqc_files_verified_before_build 54, rustc rustc 1.97.0 (2d8144b78 2026-07-07), cargo cargo 1.97.0 (c980f4866 2026-06-30), pqc_vault_sha256 9467dddffed1873e9c83cbdb4d43f4f614474ffcf434d4b21c46d61d947a728e

| Item | Title | Result | Evidence |
|---|---|---|---|
| G-01 | Reference figures, timing, closure, frozen-model cross-check, retired figures absent | PASS | checks 1039 |
| G-02 | Transport: movement machine, transactions, clock, per-direction streams, delivery contract | PASS | checks 80134, families 57 |
| G-03 | Authenticated interaction (rebased Nov 21 suite) | PASS | assertions 74400, families 27 |
| G-04 | Authentication-first adversarial regressions (rebased) + live-link denial | PASS | assertions 42580, families 36 |
| G-05 | Mutation check: each injected defect caught by its suite | PASS | PASS [('M1', 'PASS'), ('M2', 'PASS'), ('M3', 'PASS'), ('M4', 'PASS'), ('M5', 'PASS'), ('M6', 'PASS'), ('M7', 'PASS'), ('M8', 'PASS'), ('M9', 'PASS'), ('M10', 'PASS'), ('M11', 'PASS'), ('M12', 'PASS'), ('M13', 'PASS'), ('M14', 'PASS'), ('M15', 'PASS')] |
| R-19 | Genesis transport behaviour (O-1): frozen PQC v52.0.0-rc.2 over this transport | PASS | {"R-19": "PASS", "rate_order_content": "PASS", "loss_recovery": "PASS", "duplication": "PASS", "delay": "PASS", "restart": "PASS", "live_gate_denial": "PASS"} |

Summary: PASS 6
