# Using and instantiating Zervan-Zero (v52.0.0)

Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline · Human Gate: the deployment's own (originating deployment: AJ, sole authority)

This guide is written for the originating deployment, `hourxiii-cloud/Zervan-Zero`, and its commands use that repository as the
worked example. In your own deployment, put your repository where `<owner>/<repo>` appears; your deployment's authority is its
`deploy/AUTHORITY.json`, not the originating deployment's (see `kit/deploy/README.md`). An independent deployment starts from a
fresh-history export of the product, never from a fork of the originating repository (Human Gate ruling, 2026-12-23).

This guide takes a reader from nothing to a verified, instantiated Zervan-Zero, then shows how to use the parts that
run. Every command here was run on `main` after the v52.0.0 cutover. Scope is virtual/model: nothing here qualifies
hardware or a GPU runtime.

## What "instantiate" means here

Instantiating Zero means rebuilding trust in it from the repository itself, not from anyone's description of it:

1. take a complete copy of `main` (full Git history, never a shallow clone);
2. check that every file is the file the records say it is;
3. run every gate, validator and qualification that proves the code works;
4. check the signed envelope state against its anchor on GitHub;
5. write down what was run, on which commit, and the result (a receipt).

Two readers who do this on the same commit should produce the same receipt. Steps 1, 2, 4, 5 and 6 depend only on
the commit. Step 3 also reads the live release log on GitHub, so it can change over time for the same commit: for
example, once a later transition (a rollback) is published, a commit from before it no longer passes "latest
transition". Compare step 3 results taken against the same release log. That is how the table's seats
instantiate (each runs the same steps on the same commit and the Human Gate compares the receipts). Seat agreement
confers no authority; only the Human Gate does.

## 1. Get a working environment

### Option A: GitHub Codespace (works from an iPad)
1. On github.com open your deployment's repository, `<owner>/<repo>` (originating deployment: `hourxiii-cloud/Zervan-Zero`) → green **Code** button → **Codespaces** → **Create codespace on
   main**. The devcontainer gives Python 3.13, Rust 1.97.0, the GitHub CLI and the lockable-memory limit the PQC vault
   needs.
2. In the Codespace terminal, make a virtual environment and use it for everything that follows:
   ```
   python3 -m venv /tmp/venv && /tmp/venv/bin/python -m pip install -q -r requirements.txt jsonschema==4.26.0 && source /tmp/venv/bin/activate
   python3 -I -c "import cryptography;from cryptography.hazmat.primitives.asymmetric.mldsa import MLDSA65PublicKey;print('ok', cryptography.__version__)"
   ```
   It must print `ok 50.0.1`. All Zero tools run as `python3 -I -B`: isolated mode ignores the per-user package
   folder, `PYTHON*` environment variables and the script's folder on the import path, and `-B` writes no bytecode.
   Other environment variables (for example `GITHUB_TOKEN`, `ZPQC_VAULT_LIB`) still reach the tools. Because the
   per-user folder is ignored, a plain `pip install` is not enough; the virtual environment is. The prompt shows `(venv)`; it lasts for that
   terminal tab only.

### Option B: any Linux machine
Python 3.13 with `cryptography` 50.0.1 (which provides ML-DSA-65), Git, and for the PQC vault Rust 1.97.0
(`rustup toolchain install 1.97.0`), and a lockable-memory limit large enough for the vault: it locks its secret
arena and its own stack and refuses to start if it cannot. The devcontainer sets 65,536 KiB; check with `ulimit -l`
and raise it if lower (needs privileges, e.g. `/etc/security/limits.conf` or the container's `--ulimit memlock`).
Then:
```
git clone https://github.com/<owner>/<repo>.git && cd <repo>    # originating deployment: hourxiii-cloud/Zervan-Zero
python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt jsonschema==4.26.0 && source .venv/bin/activate
```
Always a full clone: complete qualification needs it (step 1 checks it). Git history is what the envelope module
uses to decide the baseline and abort states: with baseline bytes, a shallow clone (`--depth`) or a copy without
`.git` is indeterminate and every envelope operation is refused, and an abort cannot be accepted without complete
history. The activated (and rolled-back) state verifies from its signed records alone, so on today's `main` a
shallow clone or an extracted copy still loads as activated (see `docs/MODULES.md`, envelope policy).

## 2. Instantiate (the POST)

Run these from the repository root, in order. Each prints a PASS/FAIL line per check and ends with one verdict.

| # | Command | What it proves | Expected end |
|---|---|---|---|
| 1 | `git log --oneline -1 && git rev-parse --is-shallow-repository` | which commit you are instantiating; full history | the commit, then `false` |
| 2 | `python3 -I -B kit/verify_slim.py` | every file under `layer1/` and `kit/` matches `kit/SLIM_SHA256SUMS.txt`, nothing unlisted; both frozen candidates intact; Layer 1 gates, `make check`, release authority, observers, the qualified regression list (2,068 tests: 33 of them against the v39 history in `kit/bound_history/`, which does not activate anything on Zero's own main, and 67 at the v41 and v42 release commits in `kit/release_moments/`, which says nothing about how Zero behaves today); the core matches its R8 pin; the repository is unchanged afterwards | `SLIM ZERO: PASS` |
| 3 | `python3 -I -B kit/cutover/verify_envelope_state.py` | the committed envelope state verifies offline, and matches the immutable anchor release on GitHub (network) | `ENVELOPE STATE (...): PASS` |
| 4 | `python3 -I -B kit/cutover/check_cutover_build.py` | the cutover build is frozen PQC R8 plus only the approved fingerprint pin | `CUTOVER BUILD CHECK: PASS` |
| 5 | `python3 -I -B kit/cutover/run_cutover_qualification.py /tmp/zq-$(date +%s)` | rebuilds the PQC vault, re-runs the full PQC qualification on the cutover build, the 20 envelope tests and 23 mutants | `PQC CUTOVER CANDIDATE: PASS` |
| 6 | `python3 -I -B core/ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01/verify_zero.py` | the Zero R1 core package verifies itself | its own PASS lines |

Step 2 takes several minutes; step 5 about five to ten (it builds Rust and runs the qualification). Step 5 refuses an
output folder that already exists, so give each run a new one (the `$(date +%s)` suffix does that). The deeper requirement runners are in `kit/qualification/` (R-16, R-19, DEV-1, crate
audit; see `docs/MODULES.md`); CI runs all of them on every tag.

### The receipt
Record, for the commit you ran: the full SHA, step 2-6 verdicts and any non-PASS line verbatim. The v52.0.0
instantiation receipt (Seat C, fresh full clone of `e97de86`, 2026-12-20) read:
- envelope state 12/12 PASS (the anchor checker's 12 checks, the first of which is the offline verification),
  activated (PQC-R8), anchor `cutover-anchor-1` published and immutable, latest transition;
- `SLIM ZERO: PASS` (1,018 files; pqc-r8 62/62; genesis-transport-r3 25/25; observers 10/10; regression 1,814/1,814
  and 25/25; core equal to the R8 pin; repository unchanged);
- cutover qualification PASS (20 PASS / 0 FAIL / 2 NOT RUN / 1 NOT IMPLEMENTED, the frozen build's own record;
  envelope tests 20/20; 23/23 mutants caught);
- CI on `e97de86`: 12/12 workflow runs successful.

A different result on the same commit is a finding: stop and report it, do not reinterpret it.

## 3. Use it

### Read the envelope state
```
python3 -I -B -c "import importlib.util as u;s=u.spec_from_file_location('e','layer1/envelope/envelope_policy.py');m=u.module_from_spec(s);s.loader.exec_module(m);print(m.load('.'))"
```
Prints the verified state, e.g. `{'active': 'PQC-R8', 'state': 'activated', ...}`. Any tampering or a missing record
refuses with a `PolicyError` instead of guessing; so does a baseline or abort state whose Git history cannot be
established.

### Sign and verify with ML-DSA-65 (PQC-R8)
The envelope module exposes the policy-enforced signing path while PQC-R8 is active (the candidate package's own
functions, such as `zpqc.g5.sign_manifest`, are library internals: they do not check the envelope state, so Zervan
code signs only through these two):
- `pqc_sign_manifest(manifest, sk, pk)` → `(body, sigobj)`: canonical JSON body and
  `{"alg": "ML-DSA-65", "ctx": "ZERVAN-MANIFEST-v1", "kid": …, "sig": …}`. Signing runs in the PQC vault of the
  authenticated cutover build, only after the envelope state verifies.
- `pqc_verify_manifest(pk, body, sigobj)` → `True` or an exception. Verification uses the `cryptography` package
  only; no candidate code runs.

Test example with a throwaway key (needs the vault from ceremony step 2:
`(cd candidates/pqc-r8-cutover/native/zvault && cargo build --release --locked --target-dir /tmp/zv)` and
`export ZPQC_VAULT_LIB=/tmp/zv/release/libzvault.so`):
```
python3 -I -B -c "
import importlib.util as u, sys
s=u.spec_from_file_location('e','layer1/envelope/envelope_policy.py');E=u.module_from_spec(s);s.loader.exec_module(E)
sys.path.insert(0,'candidates/pqc-r8-cutover');from zpqc import crypto;sys.path.pop(0)
sk,pk=crypto.dsa_generate()
body,sig=E.pqc_sign_manifest({'hello':'zervan'},sk,pk,'.')
print(sig['alg'],sig['ctx'],E.pqc_verify_manifest(pk,body,sig,'.'))"
```
It prints `ML-DSA-65 ZERVAN-MANIFEST-v1 True`. A throwaway key proves the path only; production keys follow O-6
custody (K1 node identity in the node's vault, K3 gate root, K3-op operational signer; see
`candidates/pqc-r8/README.md`).

Classical signing is refused: Layer 1's `zervan_compiler.sign_manifest` implements ECDSA-SHA512 and RSA-PSS-SHA512
and stops with "ECDSA-SHA512 refused: the active envelope is PQC-R8 and classical signatures are disabled" (or
"RSA-PSS-SHA512 refused: …"); `validate_envelope.verify_signature` verifies ECDSA-SHA512 only and stops with the
ECDSA refusal. Adding an
ML-DSA-65 algorithm to the Layer 1 manifest format is an open item (`docs/PQC_V52_ENGINEERING.md`).

### Run Layer 1
Layer 1 has its own initialization contract: read `layer1/VERSION`, `layer1/VERSION.json` and
`layer1/VERSION_AUTHORITY.md`, load the `initiation_call` that `VERSION.json` names and follow its order (canonical
entry, registered dependencies, admissions, receipts); stop on missing evidence, failed verification or contradictory
identity (`layer1/README.md`). Its guides: `layer1/docs/USER_MANUAL.md`, `ARCHITECTURE_GUIDE.md`,
`DEVELOPER_GUIDE.md`, `AUDIT_GUIDE.md`, `OPERATIONS_GUIDE.md`. Layer 1 does not need `kit/`, which only proves it.
Envelope operations (signing or verifying) need the root `ENVELOPE_POLICY.json` and the verification dependencies
that apply to its state (in the activated state, `cutover/` and the cutover build). Complete Git history is
additionally required for baseline and abort decisions. A copy of `layer1/` on its own lacks the policy and refuses
every envelope operation (fail-closed by design).

### Bootstrap the core
`core/ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01/START.md`: read `ZERO_REGISTER.json`, then
`COMPONENT_INDEX.md`, run `verify_zero.py`, and instantiate the components in the order the register records. The
component zips are never edited.

### Run a candidate's own qualification
Each frozen candidate carries its runner and README (`candidates/pqc-r8/README.md` "Run",
`candidates/genesis-transport-r3/README.md`). The cutover runner (step 5 above) runs the PQC one on the cutover build
for you.

## 4. Changing anything

- Work on a branch, open a pull request; `main` is protected (no force push, no deletion) and every merge is the
  Human Gate's decision.
- Regenerate `kit/SLIM_SHA256SUMS.txt` for any change under `kit/` or `layer1/`, and `layer1/VERSION_REFERENCES.json`
  for any change under `layer1/` (assemble `layer1/` + `kit/layer1/`, commit, run
  `tools/regenerate_version_references.py`).
- Changing `layer1/envelope/envelope_policy.py`, `layer1/compiler/zervan_compiler.py`,
  `kit/layer1/tools/validate_envelope.py` or `kit/cutover/verify_envelope_state.py` breaks the signed evidence: every
  envelope operation is refused until new evidence is signed with the G5 key. That is deliberate.
- Undoing the cutover is a signed rollback, never restoring the old policy file: `kit/cutover/CUTOVER_READINESS.md`.
