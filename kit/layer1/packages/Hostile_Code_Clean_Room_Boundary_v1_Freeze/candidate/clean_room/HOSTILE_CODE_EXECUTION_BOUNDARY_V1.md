# HOSTILE-CODE EXECUTION BOUNDARY v1 — CANDIDATE

Status: DESIGN CANDIDATE; NO RUNTIME IMPLEMENTATION QUALIFIED
Baseline reference: `vTemporal.42.5.4`, current main commit `bf8c82d`
Canonical: FALSE
Authority: NONE
Human Gate: ACTIVE
No Compression Out: ACTIVE
Promotion: NONE

## Object

This candidate specifies how an untrusted computation would be contained. It
does not turn a Python return object, JSON schema, hash, signature, prompt, or
subprocess call into a Clean Room. The trusted supervisor owns authority; the
worker receives only the capabilities required by one scoped run.

The existing canonical Clean Room identity rule remains distinct. This runtime
candidate does not alter its single-use clean standing, terminal identity, or
evidence-preservation semantics.

## State sequence

`REQUESTED → BOUND → ISOLATION_ESTABLISHED → RUNNING → RETURN_QUARANTINED →
VALIDATED → HUMAN_REVIEW → STAGED (only if approved) → DESTROYED`

Any setup, execution, validation, timeout, or teardown error enters
`FAILED_QUARANTINED`. No failure state may enter `STAGED` by inference.

## Supervisor-owned controls

- Pin the canonical baseline, candidate code digest, runtime/backend identity,
  exact input digest, output schema, requested capabilities, and time/resource
  limits before launch.
- Reject undeclared capabilities. Start only through the qualified OS backend;
  if the backend is missing or a requested control fails, do not execute.
- Use a dedicated unprivileged identity or equivalent OS capability boundary;
  isolate process, filesystem, and network views; expose inputs read-only and a
  single bounded output sink; close unrelated inherited handles.
- Enforce CPU, memory, process-count, file-size/output, and wall-clock ceilings.
- Keep keys, credentials, repository credentials, and promotion controls in the
  supervisor only. Do not pass them to the worker.
- Bound and parse return channels outside the worker. Validate the output's
  schema and recompute declared arithmetic before any result is staged.
- Retain exact request, backend, policy, logs/exit status, outputs, hashes, and
  teardown result as an auditable record. Do not retain the worker's writable
  environment as a new clean room.

## Approval separation

`ISOLATION_ESTABLISHED` means only that the runner reports its configured
controls. It is not proof of successful containment. Adversarial qualification
must test the controls against the actual backend and host.

`VALIDATED` means the output passed declared structural and mathematical checks.
It does not establish truth, canon standing, or authority. `HUMAN_REVIEW` is a
separate gate bound to the exact result digest and candidate commit. The worker
cannot approve, stage, merge, push, or promote its own output.

## Qualification status

**NOT QUALIFIED.** The available development environment denied creation of a
network namespace under bubblewrap. The target execution host and backend have
not been selected or pinned. The hostile test matrix in
`change_requests/CR_HOSTILE_CODE_CLEAN_ROOM_EXECUTION_BOUNDARY_V1.md` remains
unrun against a functioning isolation boundary.
