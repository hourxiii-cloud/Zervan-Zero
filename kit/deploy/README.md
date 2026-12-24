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
| `../../deploy/AUTHORITY.json` | This deployment's authority record: the role model, the Human Gate's display label (a label only), and the mechanisms that carry authority (protected-branch merges with named required checks; the K3 fingerprint once provisioned) |
| `validate_deployment.py` | Offline check of both files and of the lifecycle state. Run by SLIM. Anything it cannot check offline is UNVERIFIED, never PASS |
| `check_repository_settings.py` | Live, read-only check of the GitHub settings the authority depends on (branch protection, required checks bound to GitHub Actions, strict, admins included, release immutability, Actions permissions). Needs a token that can read the settings. Not run by CI |
| `test_deployment.py`, `test_settings.py` | Self-tests: each breaks one thing and requires the check to catch it. Run by SLIM |

The four classes:

| Class | An independent deployment… |
|---|---|
| `universal_product` | uses it as is |
| `originating_provenance` | keeps it byte-exact, as the originating deployment's record. It is not that deployment's authority |
| `deployment_configuration` | sets its own (`deploy/AUTHORITY.json`, `ENVELOPE_POLICY.json`, `kit/cutover/APPROVED_FINGERPRINT.txt`, the hydration profile) |
| `deployment_evidence` | produces its own (its cutover ceremony in `cutover/`, its provisioned build `candidates/pqc-r8-cutover/`); never copies another's |

Lifecycle states reported by `validate_deployment.py`:
- **PROVISIONED**: PQC-R8 active, a K3 fingerprint and cutover evidence present. The live proof is the
  `envelope-state` and `pqc-cutover` checks.
- **UNPROVISIONED**: the P-256 baseline, no fingerprint, no evidence. This authorizes nothing for production use,
  classical cryptography included. A provisioned deployment's fingerprint or evidence carried into an unprovisioned
  one is a FAIL.

```
python3 -I -B kit/deploy/validate_deployment.py
GITHUB_TOKEN=<token> python3 -I -B kit/deploy/check_repository_settings.py   # exit 0 PASS, 1 FAIL, 3 incomplete
```

Not built yet:
- the initialization tool that turns a fresh-history export into an unprovisioned deployment (Priority 2);
- the parameterized hydration and promotion tools (Priority 3);
- the preliminary portability drill (Priority 4).
