# PQC cutover readiness and ceremony

Human Gate rulings (2026-12-20), recorded as given:
- Cutover is a signed configuration file on Zero main that switches the active envelope from P-256 to PQC R8 and turns
  P-256 off, followed by the `v52.0.0` tag.
- The cutover is signed with a separate ML-DSA-65 key used only for G5, made the same way as the master gate key
  (Codespace session, two sealed copies). The master gate key stays sealed for its own job.
- The cutover candidate is the envelope policy file and module plus frozen R8 with the master gate key fingerprint
  pinned, qualified as one candidate. The approved fingerprint is recorded in `kit/cutover/APPROVED_FINGERPRINT.txt`
  (the Human Gate confirmed it character for character as the 11 Dec 2026 master gate key).
- The transition state (cutover, rollback) is anchored in GitHub immutable releases, and every fix for Seat B's
  findings F-01 to F-06 is built (Human Gate authorization, 2026-12-20).

## How Seat B's findings are addressed

| Finding | Change |
|---|---|
| F-01 verifier executed before V0 | `layer1/envelope/envelope_policy.py` verifies everything itself, with hashlib and the `cryptography` package (ML-DSA-65 with context): RT5, then V0 (every cutover-build file against its SHA256SUMS, then SHA256SUMS and `zpqc/g5.py` against the AR), V1, V2, V3. No cutover-build code runs to decide the state (T-ENV-12, in a fresh interpreter). Signing still uses the cutover build's vault, only after `load()` passes, and refuses if any loaded `zpqc` module is not from the authenticated package (T-ENV-13). |
| F-02 offline AR reference self-asserted | The six anchor files are published as assets of an immutable release `cutover-anchor-N`. `kit/cutover/verify_envelope_state.py` checks that the release exists, is published and immutable, has exactly those assets, that each asset's GitHub digest and downloaded bytes equal `cutover/`, and that its publish time equals the recorded activation time. The recorded times come from GitHub, not from the person committing. |
| F-03 CI required the baseline | The runner starts the tests from a baseline fixture and checks only that the committed policy verifies, in whatever state it is in. |
| F-04 tests and fingerprint enforcement | T-ENV-12 to T-ENV-16 added (16 tests, 15 mutants). `check_cutover_build.py` always compares the pin with `APPROVED_FINGERPRINT.txt`. |
| F-05 ceremony gaps | Interrupted ceremony: an anchor release published but never finished is recovered by a G5-signed Abort Record in its own immutable release (below; T-ENV-18); after a completed activation only a rollback is accepted (F-07; T-ENV-19). RT1 via the immutable release; V0 in the module; a signed evidence record (ctx "ZERVAN-PQC-R3 G5 evidence") binds the policy module, the two wired tools and the anchor checker to the cutover build, so changing any of them after activation refuses every envelope operation until new evidence is signed (T-ENV-14); post-activation CI (`envelope-state` workflow); V4 rollback through a signed record and its own immutable release. |
| F-06 `cutover/` alone not durable | The releases are the durable log: a baseline policy while any `cutover-anchor-*` release exists fails the anchor check, and the latest transition release must match the committed state. Offline, the module tells a verified baseline (complete local Git history, nothing under `cutover/` ever) from an indeterminate one (no Git, not the work-tree top, shallow clone, Git error), which refuses every envelope operation (T-ENV-17). |

## Entry criteria (spec A1.8.5, as corrected by R3-1 §C5 and R3-2 §D3). All required; the Human Gate decides.

| # | Criterion | Evidence | Status |
|---|---|---|---|
| 1 | Every B2 test executed, evidence and commands retained | R8 report 20 PASS / 117 tests; R-16, R-19, DEV-1 and the crate audit pass on main through `kit/qualification/`; the cutover build's own qualification re-runs in `run_cutover_qualification.py` | Met |
| 2 | P-256 exclusion audit PASS | R-01 PASS, 0 enabled paths (`evidence/p256_audit.json`) | Met |
| 3 | Forward secrecy C1–C4 demonstrated, or residual risk accepted | C1 (ephemeral secrets zeroized) and C3 (no secret persisted): R-13 PASS, memory inspection 3/3 with 0 copies and a negative control that detects residue. C2 (ML-KEM-768 IND-CCA2): a FIPS 203 assumption, not testable. C4 (fresh randomness): R-08 nonce uniqueness and no-resume tests; randomness from the OS through `getrandom`. No DRBG health test was found in R8 | Met by Human Gate ruling (2026-12-20): C1 and C3 accepted as demonstrated; C2 accepted as an assumption; C4's missing DRBG health test accepted as residual risk |
| 4 | Revocation T at p99 and max, accepted | `perf.json` M1 (200 trials, simulator protocol time): p99 0.955 s, max 0.975 s against the proposed p99 ≤ 1.1 s, max ≤ 1.5 s; enforcement E max 0.0208 s (≤ 1 revolution); fail-closed when unreachable 200/200 | Met by Human Gate ruling (2026-12-20): limits and measurements accepted |
| 5 | Seat C PASS and Seat B independent PASS on the single candidate package | `run_cutover_qualification.py` report | Seat B re-review pending |
| 6 | Rollback package (P-256 baseline) hash recorded and verified | Defined below | Definition approved by the Human Gate (2026-12-20); the hash is recorded and checked at the freeze and ceremony |
| 7 | Human Gate-signed cutover record (G5) | `kit/cutover/g5_tool.py` | At the ceremony |

**Rollback package (Human Gate approved definition, 2026-12-20).** Rolling back means returning to the state just before activation: main with the
cutover candidate merged and the policy still at the P-256 baseline. At the freeze, the Human Gate tags that merge
commit, and a `git archive` zip of it is attached to that release as an asset. That zip's SHA-256 is
`rollback_package_sha256` in the Anchor Record and the Cutover Record.

## Before the ceremony (one time, Human Gate, in the GitHub web page)

1. Repository Settings, Releases section: select **Enable release immutability**. It applies to releases published
   after it is turned on. Turning it off later does not unlock releases already published.
2. Repository Settings, Branches (or Rules): protect `main`, with no force pushes and no deletion, so the history the
   envelope module reads cannot be rewritten.

## Ceremony (after the freeze, criteria 3-6 ruled and Seat B PASS)

**Performed 2026-12-20** by the Human Gate: anchor `cutover-anchor-1` published 21:03:37Z, PR #41 merged as
`e97de86`, `v52.0.0` published 21:35:07Z; PQC-R8 active, P-256 off. The full record is in
`docs/PQC_V52_ENGINEERING.md`, section 7. The steps below stay as the reference procedure.

The freeze is done (Human Gate, 2026-12-20): immutable release `v52.0.0-rc.6` on `c8b7026`, with the rollback
package `zervan-zero-c8b7026.zip`, SHA-256 `6b1dbe78befb8c6658be36cf41367cca75dbe82f34fe0dc36c6c32ebc1fa8a91`
(verified file by file against `c8b7026` before publishing).

Everything runs in one Codespace on `main`, from the iPad, in one terminal (the `export` in step 2 lasts only for
that terminal). The G5 key files go in `.g5/` inside the repository folder, so the Explorer shows them for download.
Git ignores `.g5/` during ordinary staging, but a forced add (`git add -f`) would still stage it: never stage sealed
key material, and check the staged list in step 12 before committing. Passphrases are typed at hidden prompts; never paste a
passphrase or a sealed copy into a chat. The G5 passphrase is new: not the master gate key's. Each command prints what
it wrote; stop at the first error. Until step 11 the policy stays at the P-256 baseline.

1. Open a new Codespace on your deployment's repository, `<owner>/<repo>` (the originating deployment's was
   `hourxiii-cloud/Zervan-Zero`; the ceremony is per deployment, with that deployment's own keys), branch `main` (green Code button, Codespaces tab, Create
   codespace on main). In its terminal:
   ```
   git checkout -b cutover
   python3 -m venv /tmp/venv && /tmp/venv/bin/python -m pip install -q -r requirements.txt && source /tmp/venv/bin/activate && python3 -I -c "from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey;print('ok')" && gh --version && rustc --version
   ```
   The second line must print `ok`, a `gh` version and `rustc 1.97.0`, and the prompt then shows `(venv)`. The
   virtual environment is required: the tools run as `python3 -I`, which ignores the per-user package folder where a
   plain `pip install` puts `cryptography` in a Codespace (found at step 9 of the 2026-12-20 ceremony). If it says `gh: command not found` (a Codespace made
   before the devcontainer included the GitHub CLI), install it, then run the second line again:
   ```
   sudo mkdir -p -m 755 /etc/apt/keyrings && curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg > /dev/null && sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg && echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" | sudo tee /etc/apt/sources.list.d/github-cli.list > /dev/null && sudo apt-get update -q && sudo apt-get install -y gh
   ```
2. Build the cutover build's production vault outside the package, then point the tools at it:
   ```
   (cd candidates/pqc-r8-cutover/native/zvault && cargo build --release --locked --target-dir /tmp/zv) && export ZPQC_VAULT_LIB=/tmp/zv/release/libzvault.so
   ```
3. Make the G5 key (two sealed copies and the Trust Bootstrap Record):
   ```
   python3 -I -B kit/cutover/g5_tool.py keygen --out .g5
   ```
4. In the Explorer, open `.g5` and download `zervan_g5_copy1.txt`, `zervan_g5_copy2.txt` and `TBR.json` to the iPad
   (right-click or long-press each file, Download). Store the two copies in two different places, as with the master
   gate key. Keep `TBR.json`: a rollback or an abort needs it.
5. Check the rollback package from the freeze release, then make the Anchor Record. Write the printed AR SHA-256 on
   paper (RT3):
   ```
   gh release download v52.0.0-rc.6 -p zervan-zero-c8b7026.zip -D /tmp --clobber && sha256sum /tmp/zervan-zero-c8b7026.zip
   ```
   It must print `6b1dbe78befb8c6658be36cf41367cca75dbe82f34fe0dc36c6c32ebc1fa8a91` (check it against your paper).
   Then:
   ```
   python3 -I -B kit/cutover/g5_tool.py make-ar --tbr .g5/TBR.json --rollback-sha256 6b1dbe78befb8c6658be36cf41367cca75dbe82f34fe0dc36c6c32ebc1fa8a91 --out .g5/AR.json
   ```
6. Make the Cutover Record for a 24-hour window starting now (UTC). The anchor release (step 10) must be published
   inside this window:
   ```
   python3 -I -B kit/cutover/g5_tool.py make-cr --ar .g5/AR.json --not-before $(date -u +%Y-%m-%dT%H:%M:%SZ) --not-after $(date -u -d '+24 hour' +%Y-%m-%dT%H:%M:%SZ) --out .g5/CR.json
   ```
7. Make the evidence record (binds this checkout's policy module, wired tools and anchor checker to the cutover build):
   ```
   python3 -I -B kit/cutover/g5_tool.py make-evidence --freeze-tag v52.0.0-rc.6 --out .g5/EVIDENCE.json
   ```
8. Sign both with one sealed copy (the passphrase is asked each time):
   ```
   python3 -I -B kit/cutover/g5_tool.py sign --kind cutover --key .g5/zervan_g5_copy1.txt --tbr .g5/TBR.json --in .g5/CR.json --out .g5/CR.sig
   python3 -I -B kit/cutover/g5_tool.py sign --kind evidence --key .g5/zervan_g5_copy1.txt --tbr .g5/TBR.json --in .g5/EVIDENCE.json --out .g5/EVIDENCE.sig
   ```
9. Stage (type the AR SHA-256 from paper, not from the screen; this is RT5). It checks RT5, V0-V3 and the evidence now
   and copies the six files into `cutover/`:
   ```
   python3 -I -B kit/cutover/g5_tool.py stage-activation --offline-ar-sha256 <AR SHA-256 from paper> --ar .g5/AR.json --tbr .g5/TBR.json --cr .g5/CR.json --cr-sig .g5/CR.sig --evidence .g5/EVIDENCE.json --evidence-sig .g5/EVIDENCE.sig
   ```
10. Publish the anchor release (the two commands the stage step prints). Publishing makes it immutable:
    ```
    gh release create cutover-anchor-1 --draft --title 'Zervan cutover anchor 1' --notes 'G5 cutover anchor' cutover/AR.json cutover/TBR.json cutover/CR.json cutover/CR.sig cutover/EVIDENCE.json cutover/EVIDENCE.sig
    gh release edit cutover-anchor-1 --draft=false
    ```
11. Finish: reads the published release, writes the PQC-R8 policy with the release's publish time, then runs the
    offline check and the anchor check; any failure puts the baseline back:
    ```
    python3 -I -B kit/cutover/g5_tool.py finish-activation --release cutover-anchor-1
    ```
12. Stage only the policy and the cutover records, and check the staged list:
    ```
    git add ENVELOPE_POLICY.json cutover && git diff --cached --name-only
    ```
    It must list exactly `ENVELOPE_POLICY.json`, `cutover/AR.json`, `cutover/CR.json`, `cutover/CR.sig`,
    `cutover/EVIDENCE.json`, `cutover/EVIDENCE.sig` and `cutover/TBR.json`, and nothing under `.g5/`. If anything else
    is listed, run `git reset -q` and stop. Then commit, push and open the pull request:
    ```
    git commit -m "Envelope cutover: PQC-R8 active, P-256 off (G5 signed)" && git push -u origin cutover && gh pr create --base main --head cutover --title "Envelope cutover: PQC-R8 active, P-256 off (G5 signed)" --body "G5 cutover ceremony. Anchor release cutover-anchor-1. Freeze v52.0.0-rc.6."
    ```
    Seat C checks the PR's CI (including `envelope-state` against the anchor release) and the diff (only
    `ENVELOPE_POLICY.json` and `cutover/`); the Human Gate approves the merge; Seat C merges it.
13. Tag `v52.0.0` on the merge commit, as an immutable release (Seat C gives the merge commit's full SHA). Create it as
    a draft; Seat C confirms its target; then publish:
    ```
    gh release create v52.0.0 --draft --target <merge commit SHA> --title "Zervan v52.0.0" --notes "PQC R8 active, P-256 off: G5-signed cutover (anchor cutover-anchor-1), freeze v52.0.0-rc.6."
    gh release edit v52.0.0 --draft=false
    ```
14. Clear the key folder, then delete the Codespace:
    ```
    rm -rf .g5
    ```

If the ceremony stops before step 10, delete `cutover/` and nothing has changed.

If it stops after step 10 (the anchor release is published but step 11 did not finish), the published release makes
the baseline fail the anchor check, and rollback is not available, because nothing was activated:
- Step 11 can be re-run. It checks the Cutover Record's window at the release's publish time, so it can succeed only
  if the release was published inside that window.
- If the release is not immutable (immutability was off when it was published), it can never pass the anchor check.
  Delete that release and its tag in GitHub, then delete `cutover/`; the baseline then passes again.
- Otherwise (an immutable release that cannot be finished, for example one published outside the window), run the
  abort below.

## Abort an unfinished activation (Human Gate approval 2026-12-20; Seat B F-05)

The Abort Record is signed with the same G5 key under ctx "ZERVAN-PQC-R3 G5 abort" and published as its own immutable
release. The result is the committed state "aborted": P-256 active, with the anchor records and the abort records kept
in `cutover/`. An abort is only for an activation that never completed: if any commit in main's history (merges and
side lines included) has a policy with PQC-R8 active, the abort is refused, by the module and by `stage-abort`, and
only a signed rollback restores P-256 (Seat B F-07; T-ENV-19). That check needs complete local history, like the
baseline; main's history is the evidence of a completed activation, protected by branch protection. A historical
policy that exists but cannot be read makes the abort indeterminate (refused); a commit where the policy was deleted
counts as confirmed absence. The check reads HEAD's ancestry, so run it from `main` (or a branch based on `main`): an
activation committed only on a branch that never merged into `main` did not complete and is not in that ancestry, so
an abort is still allowed there; checked out from that branch itself, the abort is refused. The module checks RT5 and V1-V3 on the Abort Record; it does not require the Cutover Record to verify,
because the activation never took effect. The anchor check requires the anchor and abort releases to be published and
immutable, their assets to equal `cutover/`, both publish times to equal the recorded times, and the abort release to
be the latest transition. In a Codespace on `main`, on a new branch, with the production vault built as in step 2
(`stage-abort` downloads the six anchor files from the release if `cutover/` is gone, and checks them against it if
it is there):

1. Run ceremony steps 1 and 2 (branch name `abort` instead of `cutover`). Make the `.g5` folder (`mkdir -p .g5`;
   fine if it already exists) and upload into it (Explorer, drag in, or right-click Upload) one sealed G5 copy and
   `TBR.json`; get `AR.json` and name the copy you uploaded (copy 1 or copy 2):
   `gh release download cutover-anchor-1 -p AR.json -D .g5 --clobber && K=$(ls .g5/zervan_g5_copy[12].txt | head -n1) && echo $K`
2. `python3 -I -B kit/cutover/g5_tool.py make-abort --ar .g5/AR.json --not-before $(date -u +%Y-%m-%dT%H:%M:%SZ) --not-after $(date -u -d '+24 hour' +%Y-%m-%dT%H:%M:%SZ) --out .g5/ABORT.json`
3. `python3 -I -B kit/cutover/g5_tool.py sign --kind abort --key "$K" --tbr .g5/TBR.json --in .g5/ABORT.json --out .g5/ABORT.sig`
4. Type the AR SHA-256 from paper:
   `python3 -I -B kit/cutover/g5_tool.py stage-abort --release cutover-anchor-1 --offline-ar-sha256 <AR SHA-256 from paper> --abort .g5/ABORT.json --abort-sig .g5/ABORT.sig`
5. Publish the abort release (the two commands it prints), then
   `python3 -I -B kit/cutover/g5_tool.py finish-abort --release abort-1`
6. `git add ENVELOPE_POLICY.json cutover`, commit, PR, CI green, Human Gate merges. `rm -rf .g5`, then delete the
   Codespace.

A new cutover attempt after an abort or a rollback is not supported by these tools; it would need its own design.

## Rollback (Human Gate approval 2026-12-20; spec A1.8.6, V4)

Once a cutover exists, putting the baseline file back does not undo it: the envelope module refuses the baseline bytes
while `cutover/` exists or anything under `cutover/` is in HEAD's history, and the anchor check fails while an anchor
release exists. P-256 returns only through a Rollback Record signed with the same G5 key under ctx "ZERVAN-PQC-R3 G5
rollback", published as an immutable release, at a time inside its signed window, with the cutover chain itself still
verifying. In a Codespace on `main`, after ceremony steps 1 and 2 (branch name `rollback` instead of `cutover`):

1. `python3 -I -B kit/cutover/g5_tool.py make-rr --ar cutover/AR.json --not-before $(date -u +%Y-%m-%dT%H:%M:%SZ) --not-after $(date -u -d '+24 hour' +%Y-%m-%dT%H:%M:%SZ) --out /tmp/RR.json`
2. Make the `.g5` folder (`mkdir -p .g5`; fine if it already exists), upload one sealed G5 copy into it (Explorer,
   drag in, or right-click Upload), name it (copy 1 or copy 2), then sign:
   `K=$(ls .g5/zervan_g5_copy[12].txt | head -n1) && echo $K`
   `python3 -I -B kit/cutover/g5_tool.py sign --kind rollback --key "$K" --tbr cutover/TBR.json --in /tmp/RR.json --out /tmp/RR.sig`
3. `python3 -I -B kit/cutover/g5_tool.py stage-rollback --rr /tmp/RR.json --rr-sig /tmp/RR.sig`
4. Publish the rollback release (the two commands it prints), then
   `python3 -I -B kit/cutover/g5_tool.py finish-rollback --release rollback-1`
5. Commit `ENVELOPE_POLICY.json` and `cutover/RR.*`, PR, CI green, Human Gate merges. `rm -rf .g5`, then delete the
   Codespace.

## Offline baseline boundary (Seat B F-06)

A missing transition cannot be signed: the G5 key does not exist before the ceremony. Offline, the module accepts the
P-256 baseline only with complete local Git history (the repository is the top of its own work tree, the clone is not
shallow, HEAD resolves, nothing under `cutover/` appears in HEAD's history); anything less is indeterminate and every
envelope operation is refused. Local history is still only as good as the clone (an old commit checked out, or a
rewritten local history, would show no cutover). The independent authority for the baseline is the `envelope-state`
workflow against the immutable releases, with branch protection on `main`. Signing or verifying from a zip copy or a
shallow clone is refused; use a full clone.

## Not run here

The ceremony against real GitHub releases has not been run: it would publish an immutable release, which cannot be
undone. It was dry-run end to end in a scratch copy with throwaway keys and simulated releases (activation, rollback,
and refusals for a wrong AR hash, an unpublished release, a release that is not immutable, a Cutover Record signed as
evidence and a Rollback Record signed as a cutover). The abort was dry-run the same way from a stuck state (anchor
published, finish failed, `cutover/` then deleted): `stage-abort` refilled `cutover/` from the release, refused a
wrong AR hash and an unpublished abort release, and `finish-abort` reached the aborted state with the anchor check
passing. The `gh` commands and the release API fields (`immutable`,
asset `digest`, `published_at`) are as GitHub documents them; the envelope-state workflow checks them live on every
run (baseline today: no transition release).

Virtual/model scope.
