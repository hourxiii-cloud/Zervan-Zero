# DEV-1 disposition — PQC R8 in-session scope narrowing (A1.5)

| Field | Value |
|---|---|
| Item | DEV-1, "In-session scope narrowing (A1.5 authorization refresh 0x04)" |
| Candidate | `candidates/pqc-r8` (frozen, tag `v52.0.0-rc.5`, SHA256SUMS `f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2`) |
| Status in the R8 report | NOT IMPLEMENTED (unchanged; the frozen report is not edited) |
| Disposition | **Accepted permanently: control met by an alternative mechanism** |
| Decided by | Human Gate (AJ), 2026-12-19 20:56 America/New_York (2026-12-20 01:56Z) |
| Recorded by | Seat C |

## Ruling (Human Gate, in his words)

> "There's no reason to build new code for a function that's already implemented via other measures. So yeah,
> dev-1 is totally fine as a permanent deviation. I mean, I don't even see it as a deviation because, again, the
> control is established. It's just using a different function."

Option (b), implementing the 0x04 refresh as a new candidate R9, is not taken. No code changes.

## The substitution, stated openly

| | Spec A1.5 ("Scope changes") | PQC R8 |
|---|---|---|
| Narrowing | An authorization refresh record (0x04) carrying a new Bouncer-signed auth_ref triggers an immediate rekey that binds the new auth_hash | A 0x04 record terminates the session; the narrower scope takes effect through a new handshake with fresh Bouncer admission |
| Widening | Never in-session; new handshake with fresh Bouncer admission | Same |

Code: `candidates/pqc-r8/zpqc/session.py` lines 679–680 (`REC_AUTH_REFRESH` → `terminate(...)`).

## Why the control holds

- The control objective is that a session never continues under more authority than it currently has. With R8,
  once a 0x04 arrives the receiver zeroizes its traffic secrets and accepts nothing more on that session (tested:
  T-DEV1-01, -02, -04, -05).
- Every traffic key binds auth_hash (spec A1.2: "A new authorization means new keys"). A new handshake between the
  same peers derives new keys bound to the new auth_hash and goes through full Bouncer admission: it is admitted with
  the narrower scope (T-DEV1-07), and refused when it asks for more than the grant or uses the revoked grant
  (T-DEV1-08). That this is at least as strict as a rekey inside the old session is reasoning from the spec and
  code, not a separate measurement.
- Narrowing and widening now take the same path, so there is one fewer code path.

## The sending side (finding, reported to the Human Gate 2026-12-19)

R8 ends the receiving side with `terminate()`, which sends no close record. A1.5 ("In-flight handling") says: "On
TERMINATED: send a close record (0x03) if the session is still cryptographically valid". On this path R8 does not.
Measured on the frozen code (`run_dev1_auth_refresh.py` observations):

- The sender is not told. It stays ADMITTED and may keep sending envelopes; the receiver accepts none of them.
- If the old grant is revoked at the Bouncer, the sender ends itself through its revocation poll in 0.851 s
  (T-DEV1-09 asserts ≤ 1.1 s, the A1.5 target T).
- If nothing else happens, the sender stays ADMITTED until its scheduled rekey fails three times: 3,674.6 s of
  simulated time ("three abandoned rekeys (D6)").

Nothing is accepted under the old scope in either case; the cost is a half-open sender. R8 has no code path that
sends a 0x04, so only a peer that does not run R8 would be left this way.

**Disposition (Human Gate, AJ, 2026-12-19 21:49 America/New_York): option (a), accepted.** No R9. The narrowing
procedure is: revoke the old grant at the Bouncer, then reconnect under the narrower grant. Revoking the old grant
ends the sender through its own revocation poll within 1.1 s (T-DEV1-09); the new handshake is admitted only with
the narrower scope (T-DEV1-07, T-DEV1-08).

## Cost

Each in-session narrowing drops the session until a new handshake completes. R8 `evidence/perf.json`, handshake
completion p50 (simulator protocol time, 200 trials): 0.789 s with no loss, 0.996 s at 5% loss, 1.183 s at 10%,
1.598 s at 20%. These are not transport measurements (open item O-1). Nothing is accepted on the old session during
the gap.

## Evidence

R8's own suite never sends a 0x04 record. The alternative control is tested by:

- `kit/qualification/test_dev1_auth_refresh.py`: T-DEV1-01..09, run on a verified copy of the frozen R8 code,
  plus recorded observations of the sending side.
- `kit/qualification/run_dev1_auth_refresh.py`: checks R8's pin, the R8 report row and the CI gate entry; runs the
  tests on the verified copy with R8's test-export vault; runs two mutants of the 0x04 branch (ignore the record;
  rekey instead), both of which the tests must catch; confirms nothing in the repository changed.
- `.github/workflows/pqc-dev1.yml` runs it in CI and uploads `DEV1_REPORT.json/.md`.

`kit/tools/ci_gate.py` is unchanged: it already admits DEV-1 only as NOT IMPLEMENTED.

Virtual/model scope. Frozen candidate not modified. No promotion, no freeze, no cutover.
