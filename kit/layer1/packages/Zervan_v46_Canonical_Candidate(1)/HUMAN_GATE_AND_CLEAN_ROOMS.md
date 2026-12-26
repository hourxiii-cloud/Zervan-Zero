# Human Gate, Clean Rooms, and Flash Override

Standing: candidate control contract. Authority NONE; Human Gate ACTIVE.
No action is executed merely by loading this document or validating a receipt.

## Human Gate owns both control paths

The Human Gate is the controlling approval boundary for:

- opening, creating, admitting objects to, operating within, and exporting from a Clean Room;
- granting, limiting, revoking, or expiring a Flash Override.

Gate states are `PENDING`, `APPROVE`, `REJECT`, `REVOKE`, and `EXPIRED`. Only an
explicit `APPROVE` for the requested action can pass the local decision check.
`ACTIVE` describes the control; it never means that a request is approved.
Missing, ambiguous, expired, revoked, replayed, or out-of-scope decisions fail
closed. A gate decision cannot change an object's bytes or convert a failed
integrity check into a pass.

## Required decision scope

Every decision identifies its decision ID, human actor ID, issue time, validity
window, exact action, Clean Room ID, exact source object IDs, stated purpose, and
whether it is one-time. A decision for one action does not authorize another.
Changing the Room, objects, purpose, operation, or time window requires a new
decision. One-time approvals require a durable consumed-ID ledger in the host;
the supplied validator only checks a caller-provided consumed/revoked set and
does not maintain that ledger. The `actor_id` is a stated identity, not proof of
authentication. A trusted approval issuer and actor-authentication evidence must
be separately integrated before production use.

## Clean Room boundary

The Clean Room is a governed, isolated analysis boundary. Its required lifecycle
is `REQUESTED → GATE_APPROVED → OPEN → CLOSED`; no implicit opening occurs.
Admission begins with a read-only immutable source snapshot and exact length,
SHA-256, and SHA-512. Failed verification blocks admission. Derived objects carry
parent object IDs, transformation identity, and their own hashes. Source bytes
remain preserved. Export is a separate gated action with an explicit object list
and purpose. Unknown or inaccessible data remains unknown, not zero.

This contract states the policy boundary. It does not establish OS, network,
credential, storage, or process isolation. A deployment needs independent host
controls and an evidence-backed isolation test before describing a room as
technically isolated.

## Flash Override boundary

Flash Override is a temporary, narrowly scoped exception controlled by the Human
Gate. A valid request names the exact action, Room, objects, purpose, start/end
times, one-time/reusable scope, rationale, and decision ID. It is logged before
use and closed on completion, expiry, or revocation; the return records the
actual disposition and whether anything executed. A flash decision cannot
authorize an unlisted operation or object, repair integrity, authenticate itself,
or grant new authority. The validator returns an approval disposition only;
execution is `NOT PERFORMED`.

## Enforcement and return

`human_gate.py` checks record shape, explicit approval, scope, time, and replay
input. It is not an identity provider, signature verifier, scheduler, sandbox, or
runtime enforcement point. A returned `APPROVED_FOR_REQUESTED_SCOPE` means only
that the supplied record passed those local checks. The return must preserve the
decision ID, actor claim, action, Room, objects, purpose, validity, actual
execution status, and unresolved host/authentication controls.
