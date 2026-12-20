# PQC cutover readiness and ceremony

Human Gate rulings (2026-12-20), recorded as given:
- Cutover is a signed configuration file on Zero main that switches the active envelope from P-256 to PQC R8 and turns
  P-256 off, followed by the `v52.0.0` tag.
- The cutover is signed with a separate ML-DSA-65 key used only for G5, made the same way as the master gate key
  (Codespace session, two sealed copies). The master gate key stays sealed for its own job.
- The cutover candidate is the envelope policy file and module plus frozen R8 with the master gate key fingerprint
  pinned, qualified as one candidate.

## Entry criteria (spec A1.8.5, as corrected by R3-1 §C5 and R3-2 §D3). All required; the Human Gate decides.

| # | Criterion | Evidence | Status |
|---|---|---|---|
| 1 | Every B2 test executed, evidence and commands retained | R8 report 20 PASS / 117 tests; R-16, R-19, DEV-1 and the crate audit pass on main through `kit/qualification/`; the cutover build's own qualification re-runs in `run_cutover_qualification.py` | Met |
| 2 | P-256 exclusion audit PASS | R-01 PASS, 0 enabled paths (`evidence/p256_audit.json`) | Met |
| 3 | Forward secrecy C1–C4 demonstrated, or residual risk accepted | C1 (ephemeral secrets zeroized) and C3 (no secret persisted): R-13 PASS, memory inspection 3/3 with 0 copies and a negative control that detects residue. C2 (ML-KEM-768 IND-CCA2): a FIPS 203 assumption, not testable. C4 (fresh randomness): R-08 nonce uniqueness and no-resume tests; randomness from the OS through `getrandom`. No DRBG health test was found in R8 | Needs the Human Gate's ruling: C1/C3 demonstrated, C2 accepted as an assumption, C4's missing DRBG health test accepted or not |
| 4 | Revocation T at p99 and max, accepted | `perf.json` M1 (200 trials, simulator protocol time): p99 0.955 s, max 0.975 s against the proposed p99 ≤ 1.1 s, max ≤ 1.5 s; enforcement E max 0.0208 s (≤ 1 revolution); fail-closed when unreachable 200/200 | Measured; needs the Human Gate's acceptance |
| 5 | Seat C PASS and Seat B independent PASS on the single candidate package | `run_cutover_qualification.py` report | Seat C after the real build; Seat B pending |
| 6 | Rollback package (P-256 baseline) hash recorded and verified | Proposed below | Needs the Human Gate's ruling |
| 7 | Human Gate-signed cutover record (G5) | `kit/cutover/g5_tool.py` | At the ceremony |

**Rollback package (proposal).** Rolling back means returning to the state just before activation: main with the
cutover candidate merged and the policy still at the P-256 baseline. At the freeze, the Human Gate tags that merge
commit, and a `git archive` zip of it is attached to that release as an asset. That zip's SHA-256 is
`rollback_package_sha256` in the Anchor Record and the Cutover Record.

**Anchor Record storage (proposal, R3-2 RT2-RT3).** An S3 bucket in the Human Gate's own AWS account, with Object Lock
on in compliance mode and MFA on the account. Retention: 1 year, at least the activation window plus the rollback
period. Compliance mode cannot be shortened or removed by anyone until it expires. The AR's object version ID and
SHA-256 also go on paper.

## Ceremony (after the freeze, criteria 3-6 ruled and Seat B PASS)

Everything runs in one Codespace on `main`, from the iPad. Passphrases are typed at hidden prompts; never paste a
passphrase or a sealed copy into a chat. The G5 passphrase is new: not the master gate key's.

1. Open a Codespace on `hourxiii-cloud/Zervan-Zero`, branch `main`.
2. Build the cutover build's production vault outside the package, then point the tools at it:
   ```
   (cd candidates/pqc-r8-cutover/native/zvault && cargo build --release --locked --target-dir /tmp/zv)
   export ZPQC_VAULT_LIB=/tmp/zv/release/libzvault.so
   ```
3. Make the G5 key (two sealed copies and the Trust Bootstrap Record):
   ```
   python3 -I -B kit/cutover/g5_tool.py keygen --out /tmp/g5
   ```
4. Download `/tmp/g5/zervan_g5_copy1.txt`, `zervan_g5_copy2.txt` and `TBR.json` to the iPad (Explorer, right-click,
   Download). Store the two copies in two different places.
5. Make the Anchor Record, with the rollback package hash from the freeze:
   ```
   python3 -I -B kit/cutover/g5_tool.py make-ar --tbr /tmp/g5/TBR.json --rollback-sha256 <rollback zip SHA-256> --out /tmp/g5/AR.json
   ```
   Write the printed AR SHA-256 on paper.
6. Upload `AR.json` to the Object Lock bucket; write its version ID on paper next to the hash.
7. Make the Cutover Record for a 24-hour window starting now (UTC):
   ```
   python3 -I -B kit/cutover/g5_tool.py make-cr --ar /tmp/g5/AR.json --not-before $(date -u +%Y-%m-%dT%H:%M:%SZ) --not-after $(date -u -d '+24 hour' +%Y-%m-%dT%H:%M:%SZ) --out /tmp/g5/CR.json
   ```
8. Sign it with one sealed copy:
   ```
   python3 -I -B kit/cutover/g5_tool.py sign-cr --key /tmp/g5/zervan_g5_copy1.txt --tbr /tmp/g5/TBR.json --cr /tmp/g5/CR.json --out /tmp/g5/CR.sig
   ```
9. RT5: compare the bucket's AR version ID and SHA-256 with the paper copy. Stop if they differ.
10. Activate (checks RT5 and V0-V3 again; on success writes `ENVELOPE_POLICY.json` and `cutover/`):
    ```
    python3 -I -B kit/cutover/g5_tool.py activate --offline-ar-sha256 <AR SHA-256 from paper> --ar /tmp/g5/AR.json --tbr /tmp/g5/TBR.json --cr /tmp/g5/CR.json --sig /tmp/g5/CR.sig
    ```
11. Commit `ENVELOPE_POLICY.json` and `cutover/` on a branch and open a PR; CI must be green; the Human Gate merges and
    tags `v52.0.0`.
12. Delete the Codespace.

A failure at any step leaves the P-256 baseline in place.

## Rollback (Human Gate approval 2026-12-20; spec A1.8.6, V4)

Once a cutover exists, putting the baseline file back does not undo it: the envelope module refuses the baseline bytes
while `cutover/` exists, and, in a Git work tree, while `cutover/CR.json` is anywhere in HEAD's history. P-256 returns
only through a Rollback Record signed with the same G5 key under ctx "ZERVAN-PQC-R3 G5 rollback", verified at a time
inside its signed window, with the cutover chain itself still verifying. Recommended alongside: turn on branch
protection for `main` (no force pushes), so the history the check relies on cannot be rewritten. In a Codespace on
`main`, with the production vault built as in step 2:

1. `python3 -I -B kit/cutover/g5_tool.py make-rr --ar cutover/AR.json --not-before $(date -u +%Y-%m-%dT%H:%M:%SZ) --not-after $(date -u -d '+24 hour' +%Y-%m-%dT%H:%M:%SZ) --out /tmp/RR.json`
2. Upload one sealed G5 copy to the Codespace, then:
   `python3 -I -B kit/cutover/g5_tool.py sign-rr --key <copy file> --tbr cutover/TBR.json --rr /tmp/RR.json --out /tmp/RR.sig`
3. RT5 as before: compare the bucket's AR version ID and SHA-256 with the paper copy.
4. `python3 -I -B kit/cutover/g5_tool.py rollback --offline-ar-sha256 <AR SHA-256 from paper> --rr /tmp/RR.json --sig /tmp/RR.sig`
5. Commit `ENVELOPE_POLICY.json` and `cutover/RR.*` on a branch, PR, CI green, Human Gate merges. Delete the Codespace.

Virtual/model scope.
