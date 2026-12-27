# CHANGE REQUEST — HOSTILE-CODE CLEAN ROOM EXECUTION BOUNDARY v1

Status: DEVELOPMENTAL CHANGE REQUEST / IMPLEMENTATION NOT QUALIFIED
Baseline: current canonical `main` at `bf8c82d` (`vTemporal.42.5.4`)
Canonical: FALSE
Authority: NONE
Human Gate: ACTIVE
No Compression Out: REQUIRED / ACTIVE
Promotion: NONE

## 1. Purpose

Define the runtime boundary required before Zervan may execute code that is
treated as hostile or untrusted. An immutable Python return object and a
hash-checked file handoff protect data at rest and across a defined interface;
neither confines code that runs inside the same interpreter or with the same
operating-system permissions.

This request adds an execution-containment layer. It does not revise the
canonical Clean Room lifecycle or identity rule in
`canonical/clean_room/CLEAN_ROOM_IRREVERSIBLE_IDENTITY_DEQUALIFICATION.md`.
That object remains unchanged: **PRESERVE EVIDENCE. REMOVE SUCCESSION.**

## 2. Observed qualification finding

The v46.1 submask package blocks ordinary mutation of returned fields and
rejects altered or semantically inconsistent serialized handoffs. An isolated
adversarial test nevertheless replaced the record's private Python state using
`object.__setattr__`. The result reproduced from two fresh extractions. The
frozen archive stayed byte-identical.

The finding is bounded: it demonstrates that the Python wrapper is not an
isolation boundary. It does not demonstrate escape from an OS sandbox, and the
v46.1 package does not contain an autonomous Zervan runtime.

## 3. Required topology

The trusted supervisor and untrusted worker MUST have separate authority.

1. The supervisor binds the request to exact input bytes, code/runtime identity,
   declared limits, and a human-approved scope.
2. The supervisor starts a disposable worker through a qualified OS isolation
   backend. Unsupported or unavailable isolation MUST fail closed before the
   untrusted code starts.
3. The worker receives only explicitly mounted/readable input and a dedicated
   bounded output location. It MUST NOT receive Canon or source-control write
   access, credentials, inherited secret-bearing environment values, ambient
   file descriptors, or network access unless a separately qualified request
   expressly requires a specific capability.
4. The operating system MUST enforce identity/capability separation, filesystem
   isolation, process isolation, syscall restrictions, and CPU, memory, process,
   output-size, and wall-clock limits. A child process by itself does not satisfy
   this requirement.
5. The supervisor treats all worker output as untrusted data. It validates
   framing, size, schema, semantic relationships, and provenance outside the
   worker. Hashes provide integrity comparison only; authenticated origin
   requires an independently protected MAC/signature or equivalent identity
   control.
6. The worker is terminated and its writable environment discarded after the
   run. Any retained artifact is explicitly enumerated, hashed, and receipted.
7. Staging and Canon promotion remain separate actions. The worker cannot
   authorize either. Human Gate approval is recorded against the exact object
   and validated result.

## 4. Fail-closed requirements

The runner MUST refuse execution when its backend, required namespaces,
filesystem policy, syscall policy, or resource controls cannot be established.
It MUST NOT silently fall back to a plain `subprocess`, a Python wrapper, a
container with unverified host mounts, or an unrestricted environment.

An OS container is not a security claim by its name. Qualification must inspect
its concrete mounts, identity, capabilities, inherited handles, network policy,
syscall policy, resource controls, and teardown behavior. A stronger isolation
backend may be selected for a higher threat tier, but the backend and version
must be bound into the run record.

## 5. Required hostile tests before qualification

The implementation must demonstrate, on its target host/backend, that a worker
cannot:

- read files outside its declared input/runtime view or recover supervisor
  secrets from environment variables and inherited descriptors;
- access the repository, change Canon/staging, or survive teardown with writes;
- make network connections when network is disabled;
- escape its process view, spawn beyond its process allowance, or exceed declared
  CPU, memory, output, and wall-clock limits;
- smuggle control through stdout/stderr, malformed framing, oversized output,
  duplicate fields, or a validly rehashed but semantically inconsistent result.

Tests must record both expected denials and observed outcomes. A single
successful unauthorized read, write, network action, or resource-limit bypass
fails the qualification. Failure to exercise a control is `NOT TESTED`, never
`PASS`.

## 6. Separation of controls

| Control | Governs | Does not replace |
|---|---|---|
| Immutable result object | ordinary mutation through the object API | process isolation |
| Hash/signature receipt | byte integrity / authenticated origin when keys are protected | execution confinement |
| OS worker sandbox | accessible resources and permitted actions | semantic validation or Human Gate |
| Human Gate | authority-bearing staging/promotion | technical containment |

## 7. Current standing and next qualification gate

This CR is a candidate contract only. During this inspection, bubblewrap was
present but could not create the network namespace (`NETLINK_ROUTE: Operation
not permitted`). Therefore this environment could not qualify a real isolated
execution. No hostile payload was run as a sandboxed worker, no runtime
implementation is admitted, and no Canon status changes.

Before implementation qualification, select and pin the target host/runtime,
isolation backend, minimum permitted capabilities, and resource limits. Then
implement the supervisor/worker boundary on that target, run the hostile test
matrix, preserve all output and failure evidence, and produce an exact-commit
qualification receipt. Any later main integration is separately reviewed
against the then-current canonical commit and the Human Gate.
