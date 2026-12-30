# kit/deploy — deployment boundary and authority

Human Gate rulings, 2026-12-23 (portability review):
1. Every file belongs to one of four classes. The frozen core is **originating provenance**: it is never edited to change names.
2. An independent deployment starts from a **fresh-history export** of the product, never from a fork of the originating
   repository. The envelope policy refuses the P-256 baseline when history contains a PQC-R8 activation, and that
   protection stays.
3. Hydration and promotion are product functions, to be parameterized per deployment (a later PR).
4. Portability is qualified in two stages: a preliminary drill after the portability fixes, and the complete
   independent-deployment run at final system qualification.

| File | What it is |
|---|---|
| `../../deploy/DEPLOYMENT_MANIFEST.json` | The four classes and the rules that put every tracked file in one of them (first matching rule wins) |
| `../../deploy/AUTHORITY.json` | This deployment's authority record: the role model, the Human Gate's display label (a label only), and the mechanisms that carry authority. These are merges into the protected branch, with named required checks, by the **principal** account (compared by its immutable account id), and the K3 fingerprint once provisioned |
| `validate_deployment.py` | Offline check of both files and of the lifecycle state. The authority record's two file references must name the designated files themselves (`kit/cutover/APPROVED_FINGERPRINT.txt` and the frozen core register); another file of the same class does not stand in. Run by SLIM, and by the `envelope-state` CI job with `--require-lifecycle` (there an unverified lifecycle is a FAIL). Anything it cannot check offline is UNVERIFIED, never PASS |
| `check_repository_settings.py` | Live, read-only check of the GitHub settings the authority depends on. The mandatory required checks are `gate` (Human Gate decision 2026-12-30: the gate and its self-test as the pull request leaves them), `trusted-gate`, `verify`, `envelope-state` (Human Gate ruling 2026-12-24, option A: it verifies the signed lifecycle, this deployment's lifecycle state and the anchor releases live), `deploy-inversions` (Human Gate decision 2026-12-24: the break-tests of these checkers) and `package-fire` (Human Gate ruling HG-2026-12-25-F1: every Central package a change adds must run). It covers branch protection; positive evidence that each required check is bound to GitHub Actions; strict; admins included; every ruleset, read page by page; release immutability; and Actions permissions, against every action the deployment's own workflows reference (with version). It also checks that **only the principal can merge**, and that recent merges were made by the principal (the approval evidence). Needs a token that can read the settings. Not run by CI |
| `inversions/` | Inversion (mutation) testing. `mutations.py` lists deliberate breaks of the two checkers (42 validator, 35 settings). `run_inversions.py` refuses a list below its floor, missing any entry of the base list, or changing one whose text still matches the code, requires every break to match exactly once, runs both controls first, and counts a break as caught only when its self-test fails and still reports (a pass, crash or timeout is a survivor). Each break runs in a real copy of the tree, and the repository must be unchanged afterwards (every file, tracked, untracked or ignored: content and mode). `test_harness.py` proves the harness fails in each of those cases, and passes on a sound list (20 cases). Run on GitHub by `.github/workflows/deploy-inversions.yml` (check `deploy-inversions`, a mandatory required check) on every push and pull request. When a checker changes, update its breaks in the same change; never remove one to make the run pass |
| `test_deployment.py`, `test_settings.py` | Self-tests: each breaks one thing and requires the check to catch it. Run by SLIM. `test_deployment.py` also builds complete signed deployments (activated, rolled back, aborted) around the real cutover build with a fresh test ML-DSA-65 key; those cases need ML-DSA-65, are NOT RUN without it, and are required in the `envelope-state` job |

The four classes:

| Class | An independent deployment… |
|---|---|
| `universal_product` | uses it as is |
| `originating_provenance` | keeps it byte-exact, as the originating deployment's record. It is not that deployment's authority |
| `deployment_configuration` | sets its own (`deploy/AUTHORITY.json`, `ENVELOPE_POLICY.json`, `kit/cutover/APPROVED_FINGERPRINT.txt`, the hydration profile) |
| `deployment_evidence` | produces its own (its cutover ceremony in `cutover/`, its provisioned build `candidates/pqc-r8-cutover/`); never copies another's |

Lifecycle states reported by `validate_deployment.py` come from the established envelope policy's own verified `load()`. Structural presence of evidence is never taken as activation:
- **UNPROVISIONED**: a verified P-256 baseline, with no fingerprint and no evidence. This authorizes nothing for production use, classical cryptography included. A fingerprint or evidence carried in from another deployment is a FAIL.
- **PROVISIONED**: a verified PQC-R8 activation, with the K3 fingerprint present.
- **ROLLED BACK** / **ABORTED**: a verified G5 rollback or abort. The provisioning record remains.
- In these three states the K3 fingerprint must equal the pin in the cutover build, and the build must be the one the signed Anchor Record names (RT5 and V0, checked by this script with the policy's own functions). The policy does not check the build for an abort (an abort runs no cutover-build code), so this script does (B-PR08-R6-02).
- **UNVERIFIED**: the state can't be established in this environment. Either the Git history is indeterminate, or no ML-DSA-65 library is installed (SLIM's CI job installs none). The `envelope-state` job runs the same check with ML-DSA-65 and `--require-lifecycle`, and also checks the anchor releases live.

Limit (B-PR08-02): GitHub records which account merged, not whether the Human Gate made the merge in person or an agent holding that account's credentials made it. Separating the two needs a distinct automation account without merge rights. That is a Human Gate decision.

```
python3 -I -B kit/deploy/validate_deployment.py
GITHUB_TOKEN=<token> python3 -I -B kit/deploy/check_repository_settings.py   # exit 0 PASS, 1 FAIL, 3 incomplete
```

Not built yet:
- the initialization tool that turns a fresh-history export into an unprovisioned deployment (Priority 2);
- the parameterized hydration and promotion tools (Priority 3);
- the preliminary portability drill (Priority 4).
