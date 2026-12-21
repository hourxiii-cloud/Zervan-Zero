# Zervan-Zero modules, tools and services (v52.0.0)

Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline · Human Gate: AJ (sole authority)

What each part of the repository is, what it does, and what it may not do. Descriptions are taken from each part's
own README, contract or docstring; where a part has its own documentation, that documentation governs and this page
only points to it. Scope is virtual/model.

## Map

| Area | Path | Role |
|---|---|---|
| Core | `core/` | Zero R1 instantiation package: the frozen Rev-B core components and their bootstrap order |
| Layer 1 | `layer1/` | The Zervan system that runs above the core: modules, observers, contracts, governance, tools |
| Envelope | `ENVELOPE_POLICY.json`, `cutover/`, `layer1/envelope/` | Which signature suite is allowed, the signed records behind it, and the module that verifies it |
| Candidates | `candidates/` | Frozen PQC R8, the active cutover build, frozen Genesis Transport R3 |
| Verification kit | `kit/` | Everything that proves the rest works; nothing in Zervan needs it to run |
| Services | `.github/workflows/`, GitHub releases | CI qualification and the immutable transition log |
| Provenance | `manifests/`, tags | The R8 manifest and the frozen tags everything is measured against |

## Core: `core/ZERVAN_ZERO_RevB_Instantiation_Candidate_2026-12-01/`
Twelve files, byte-identical to the R8-pinned Zero R1 archive (`kit/CORE_R8_PIN.txt`). Start with `START.md`;
`verify_zero.py` checks the package; `ZERO_REGISTER.json` records the current disposition and bootstrap order;
`PROVENANCE_GRAPH.json` binds the lineage. Components, carried byte-for-byte as zips (bootstrap chain per
`COMPONENT_INDEX.md`):

| # | Component | Role (from the component index) |
|---|---|---|
| 1 | Rev-B Protocol/Image Freeze R3 | governance, provenance, Genesis/Chronos bootstrap imagery, image-sync rules, Armadillo records |
| 2 | Azimuth Rev-B R3 | relational orientation across time, space, cardinal reference and retained question state |
| 3 | Skyfall Rev-B R2 | center transition: converge/reconcile/discharge geometry, centering lens |
| 4 | Honeybee Rev-B | through-center traversal continuity (acquire → align → penetrate → cross → observe → reconcile → release) |
| 5 | Room/Hallway Rev-B | the bounded Room and temporary Hallway for controlled traversal, handoff and restoration |
| 6 | Cerberus R10 + Honeybee Data Core Rev-B | frozen geometry/data-core reference supporting the above |

Progression: Genesis/Chronos → Azimuth → Skyfall → Honeybee → Room/Hallway. Rule: Zero never rewrites a predecessor
freeze.

## Layer 1: `layer1/`
Orientation: `layer1/README.md`; identity and initiation: `VERSION`, `VERSION.json`, `VERSION_AUTHORITY.md`; guides
in `layer1/docs/`. Layer 1 states its own reader rules: authority none from prose, Human Gate active, no fake
retrieval, no authority promotion, no compression out, current Git is implementation truth.

### Modules (`layer1/Modules/`), each with a README and a contract
| Module | Layer | What it does | What it may not do |
|---|---|---|---|
| **Beagle** | Execution, Gate 0 | secure intake and integrity: admissibility and identity sealing; the first executable engine | be bypassed; it fails closed |
| **Retriever** | Learning and synthesis | advisory retrieval refinement and synthesis; learning permitted | mutate canon (canonical collapse needs PMC); it is advisory only |
| **Raven** | Interpretation and reporting | explanation and external coherence; reports what survives | mutate, learn or gate |
| **AnimalKingdom** | Validation | self-play, fuzzing and adversarial validation on synthetic input | mutate production data; evidence only, non-canonical |

### Observers (`layer1/observers/`, read-only perception)
Observers measure, annotate and publish context; they never mutate doctrine, code, schemas, evidence or state, and
they do not learn, gate, approve or write canon (`layer1/observers/README.md`).
- Primary: **Eagle** (trajectory, long-range stability), **Mole** (subsurface/latent signal), **Duck** (spin,
  wobble, divergence), **Wildflower** (emergence, pattern bloom), **Mockingbird** (reflection, echo, narrative
  drift), **Platypus** (anomaly synthesis, category violation), **Owl_Hoot** (absence, silence, visibility limits,
  cadence, meta-signal).
- Controlled sub-observers: **Osprey** (external-context overlay; no external collection unless authorized),
  **AnimalKingdom** (synthetic adversarial pressure), **Armadillo** (media integrity, artifact authentication,
  attribution pressure).
- Supporting: `composition/`, `failure/`, `integration/`, `pressure/`.

Hierarchy (5.6): modules produce evidence; observers observe it; sub-observers pressure it; Raven reports what
survives; audit records what fails.

### Layer 1 tools (`layer1/tools/`)
| Tool | Purpose |
|---|---|
| `relational_flow_math.py` | scoped interval transport arithmetic (does not certify physical mechanisms) |
| `jumping_spider_spatial.py` | deterministic, modeled-only Jumping Spider spatial approach operation |
| `semantic_state.py` | AC-05 explicit semantic-state geometry: state identity and coordinate validation |
| `cross_stage_integrity.py` | AC-10 evidence-ceiling semantic enforcement across stages |
| `evidence_ceiling.py` | validates scope, epistemic class, collision disposition and confidence against the evidence ceiling |
| `collision_boundary.py` | feature-surface validation and measurable-body identity |
| `historical_fidelity.py` | historical witness, reference and lineage-order checks |
| `authority_transition.py` | authority-transition binding identity (with `schemas/authority/authority_transition_binding.schema.json`) |
| `issue_human_gate_authorization_receipt.py` | issues a Human Gate authorization receipt through the promotion resolver |
| `resolve_promotion_candidate_binding.py` | resolves a promotion candidate's binding from Git |
| `pmc_seal.sh`, `pmc_admit.sh` | PMC seal (writes the repository fingerprint baseline) and PMC admission check against it |

### Envelope tools (signature suites)
| Part | Role |
|---|---|
| `layer1/envelope/envelope_policy.py` | Decides and verifies the envelope state (below). `require_classical(alg)` before any ECDSA/RSA operation, `require_pqc()` before any ML-DSA one; `pqc_sign_manifest` / `pqc_verify_manifest` for ML-DSA-65 manifests |
| `layer1/compiler/zervan_compiler.py` | Layer 1 manifest canonicalization (NFC, sorted, no floats) and SHA-512 identity; `sign_manifest` signs with ECDSA-SHA512 or RSA-PSS-SHA512 only, so it is refused while PQC-R8 is active |
| `kit/layer1/tools/validate_envelope.py` | Layer 1 envelope validator (fail-closed); `verify_signature` verifies ECDSA-SHA512 only, so it is refused while PQC-R8 is active |

**Envelope states** (`ENVELOPE_POLICY.json`, verified by `envelope_policy.load()`):
| State | Suite allowed | How it is reached |
|---|---|---|
| verified baseline | P-256 (ECDSA/RSA) | the exact baseline bytes, no `cutover/`, complete Git history with nothing under `cutover/` ever |
| indeterminate | none | baseline bytes without established history (no Git, shallow clone, nested copy, Git error); an abort likewise needs complete history. The activated and rolled-back states verify from their signed records without Git history |
| **activated (current)** | **PQC-R8 (ML-DSA-65) only** | a G5-signed Cutover Record anchored in an immutable release, verified RT5 → V0 → V1 → V2 → V3 plus signed evidence |
| rolled back | P-256 | a G5-signed Rollback Record in its own immutable release, with the cutover chain still verifying |
| aborted | P-256 | a G5-signed Abort Record for an anchor published but never activated; refused once any commit had PQC-R8 active |
| anything else | none | every envelope operation is refused |

Verification runs with `hashlib` and the `cryptography` package only; no cutover-build code runs to decide the state.

## Candidates: `candidates/`

### `pqc-r8/` — PQC R8, frozen (tag `v52.0.0-rc.5`, `SHA256SUMS.txt` `f9ed1f77…53a2`)
The post-quantum clean replacement. Suite 0x0001 only: ML-KEM-768, ML-DSA-65 (hedged, context strings), AES-256-GCM,
HKDF-SHA-384, SHA-384; no classical elliptic-curve algorithm, no negotiation.
| Module | Role |
|---|---|
| `zpqc/constants.py`, `enc.py` | suite constants; common encoding (big-endian integers, length-prefixed fields) |
| `zpqc/crypto.py`, `vault.py`, `native/zvault/` | primitive wrappers; every secret operation runs in the native Rust vault (RustCrypto crates pinned in `Cargo.lock`), secrets are opaque handles, memory locked and wiped |
| `zpqc/handshake.py` | handshake and rekey message codecs and key schedule (pure functions) |
| `zpqc/session.py` | session engine: handshake, envelopes, nonce and replay handling, rekey |
| `zpqc/genesis.py` | Genesis Rev-B envelope serialization (read-only use of the frozen layout) |
| `zpqc/custody.py`, `trust_root.py` | O-6 key custody: K1 node identity, K3 gate root, K3-op operational signer; signed ISSUE/RENEW/DELEGATE/BASE_LIST/ADDITION/AUTHZ records; build-time trust pins |
| `zpqc/g5.py` | G5 trust chain: Trust Bootstrap Record, Anchor Record, Cutover/Rollback Records, manifest signing |
| `zpqc/authority.py` | INK key registry and Bouncer authorization service (test doubles with the required interfaces) |
| `zpqc/sim.py` | deterministic slot simulator used by the protocol timing evidence |
| `tools/` | ACVP and Wycheproof vector runners, gate key tool (sealed ZGK1 copies), memory scan, mutation check, P-256 audit, vault audit, performance |
| `run_qualification.py`, `tests/`, `evidence/`, `spec/` | the qualification runner, its tests, the recorded evidence and the R3 specification chain |

### `pqc-r8-cutover/` — the active cutover build (`SHA256SUMS.txt` `ab8bd371…f871e`)
Frozen R8 with exactly one functional change: `zpqc/trust_root.py` pins the master gate key (K3) fingerprint the
Human Gate confirmed (`kit/cutover/APPROVED_FINGERPRINT.txt`); the matching test, a build note, its evidence and its
sums. `kit/cutover/check_cutover_build.py` proves nothing else differs.

### `genesis-transport-r3/` — Genesis Transport R3, frozen (tag `gtx-revB-r3`)
| Module | Role |
|---|---|
| `gtx/envelope.py`, `constants.py` | the Rev-B envelope and its frozen figures (read-only, cross-checked against frozen Skyfall) |
| `gtx/gate.py` | authentication-first movement gate |
| `gtx/o6.py` | O-6 admission at Link construction: no Link exists without both ends' confirmed admissions |
| `gtx/transport.py` | the transport: one link id end to end, built only from confirmed admissions |
| `tools/r19_integration.py`, `mutation_check.py` | R-19 integration over PQC R8 (pinned by hash), mutants |

## Verification kit: `kit/`
| Tool | Service |
|---|---|
| `verify_slim.py` | one-command POST (see `docs/INSTANTIATE.md`) |
| `tools/verify_zero.py` | frozen packages against the R8 manifest |
| `tools/check_pinned_evidence.py` | resolves every SHA-256 pin in the Layer 1 records |
| `tools/ci_gate.py` | the PQC qualification gate used by CI |
| `qualification/run_r16_regression.py` | R-16: frozen verifiers before and after the full PQC qualification, nothing frozen changed |
| `qualification/run_r19_transport.py` | R-19: Genesis Transport R3 qualified over PQC R8 |
| `qualification/run_dev1_auth_refresh.py`, `test_dev1_auth_refresh.py`, `DEV-1_DISPOSITION.md` | DEV-1 evidence and the Human Gate's permanent disposition |
| `qualification/run_r8_crate_audit.py` | Rust crate audit of the vault: inventory, checksums, RustSec advisories, yanked status, licenses |
| `cutover/make_cutover_build.py`, `check_cutover_build.py`, `APPROVED_FINGERPRINT.txt` | build and prove the cutover build |
| `cutover/run_cutover_qualification.py`, `test_envelope_policy.py` | qualify the cutover candidate: full PQC re-run, 20 envelope tests, 23 mutants |
| `cutover/verify_envelope_state.py` | the committed state against the immutable releases on GitHub |
| `cutover/g5_tool.py` | the Human Gate's ceremony tool: G5 keygen, records, signing, stage/finish for activation, rollback and abort |
| `cutover/CUTOVER_READINESS.md` | criteria, rulings, the ceremony, rollback and abort procedures |
| `vectors/` | NIST ACVP and Wycheproof vectors |
| `layer1/` | Layer 1's tests and validators (mirrored paths) |

## Services
### CI workflows (`.github/workflows/`)
| Workflow | Runs when | Checks |
|---|---|---|
| `envelope-state` | every push and PR, release changes, daily, on demand | `verify_envelope_state.py` against GitHub |
| `pqc-cutover` | cutover build, envelope, policy or `cutover/` changes | the cutover qualification |
| `slim-verify` | `layer1/`, `kit/`, `core/` changes | `verify_slim.py` |
| `pqc-candidate` | PQC R8 changes | PQC R8's own qualification |
| `pqc-r16`, `pqc-r19`, `pqc-dev1`, `pqc-crate-audit`, `genesis-transport` | their inputs change | the R-16, R-19, DEV-1, crate audit and Genesis Transport runners |
| `p2-runner-preflight` | manual only | the approved P2 runner preflight |
| every push-triggered workflow above | any tag push | path filters do not apply to tags, so all of them run (every run on the `v52.0.0` tag was successful); `p2-runner-preflight` is manual only and does not |

### GitHub releases (the transition log)
Release immutability is enabled: a published release's tag and assets can never change.
| Release | Contents |
|---|---|
| `v51.1.0-revB` | the pre-PQC baseline (published before immutability existed) |
| `v52.0.0-rc.6` | the freeze; asset `zervan-zero-c8b7026.zip`, the rollback package (`6b1dbe78…8a91`) |
| `cutover-anchor-1` | the six G5 records of the activation (AR, TBR, CR, CR.sig, EVIDENCE, EVIDENCE.sig) |
| `v52.0.0` | the release on the cutover merge `e97de86` |

### Repository protection
`main` is protected: no force pushes, no deletion, for administrators too. The envelope module reads `main`'s
history for its baseline and abort decisions, so this is part of the trust chain.
