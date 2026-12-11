# ZERVAN vTemporal.51.1.0 Rev-B — Consolidated through INK · R2 candidate

Human Gate: AJ (sole authority) · Table: Seat B + Seat C · Gemini: No Seat
Status: CANDIDATE — not frozen · No canon promotion

## Boot order
1. **Genesis first.** Inside `sources/genesis_animal_kingdom/` is the frozen unified package (`7fd620d3…7882d`). Its six-image initiation sequence and governance protocols remain authoritative for instantiation.
2. **One command for everything else:** `python3 verify.py --report results.json`
   - **A1** checks every package file and every source archive against `manifest.json`. Any mismatch exits 2 before anything runs.
   - **B2** extracts each archive into its own directory (executable modes preserved), wires dependencies, and runs every module. Any failure exits 1. PASS exits 0.

## What R2 corrects (from the R1 review, all seats concurred)
| R1 defect | R2 correction |
|---|---|
| Genesis/AK recorded −1 (12 s harness timeout) | 900 s per-step allowance; real result recorded |
| INK rollback recorded 1 (run without its dependency) | Runs with the INK freeze modules on its path |
| Repository carries the superseded pre-CR-004 isolator | Repository observer chain runs on a gated copy that loads only the corrected isolator, SHA-256 `68c43edf…b868`, or does not run. See `SUPERSEDED_ISOLATOR.md` |
| No single entry point | Root `verify.py` |
| Docs mode 600 | Docs 644, `verify.py` 755 |
| Manifest results hand-asserted | `QUALIFICATION_RESULTS.json` is the actual output of `verify.py`; manifest `qualification` copied from it |

## Scope (unchanged)
- All source archives are byte-identical to their originals. Frozen: unified Genesis/AK, BAT Rev 5, INK engineering freeze.
- INK rollback remains a **candidate**.
- Repository observer contracts are qualified as executed here; they are not promoted into the frozen runtime.
- Sextant and Avatar: visual reference only. Double Tap: outside this cutoff.
- Module tests are per-module qualification, not proof of integrated runtime interoperability.
- `history/prior_candidate_logs/` keeps the R1 logs unchanged for provenance; they are superseded by `QUALIFICATION_RESULTS.json`.
