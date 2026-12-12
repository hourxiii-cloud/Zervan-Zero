# ZERVAN Wire Test W1 — Two Nodes on Real Sockets (one Codespace)

Human Gate: AJ (sole authority) · Built by Seat C · For independent review by Seat B
Status: **NONCANONICAL CANDIDATE — NOT FROZEN — NO CANON PROMOTION**
Baseline: Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline. Virtual runtime. Built together with PQC
candidate R9 (`candidates/pqc-r9`); uses the frozen Genesis Transport R3 code (`candidates/genesis-transport-r3`).

## What W1 is
Converged design (Seat B full design concurrence) and Human Gate rulings:
- Chronos is the inter-node sync. The fixed Δφ = 90° I/Q reference is the inter-node reference: node A runs the I
  phase and never steers; node B runs the Q phase exactly one quarter turn (8 movements, a transaction corner) after
  A, in A's revolution numbering. The frozen ring is never altered.
- Timing travels inside the existing PQC session (R9 TIMING record): no separate channel or protocol, no new envelope
  bytes.
- Drift thresholds: ±1 movement (648.5 µs) warn and correct, ±2 movements (1.297 ms) suspend fail-closed.
- W1 = two separate processes in one Codespace; W2 (two machines) is deferred. DEV-1 is an accepted deviation.

## Pieces
- `w1/ring.py` — frozen ring figures in nanoseconds, the 90° reference, the thresholds.
- `w1/chronos.py` — the inter-node sync. Four-timestamp TIMING exchanges (REQ/RESP), line fit of offset and
  frequency over the least-queued half of the last 48 samples, uncertainty u = stated asymmetry bound / 2 + 2 × the
  standard error. Alignment (CONFIRM/ACK, a new generation each time, activation at an agreed future revolution) only
  while u < half a movement; otherwise it fails closed and keeps measuring. Suspension is decided on |e| + u ≥ 2 movements, so a running link's true error is provably inside the limit
  (B-W1-01). Application data is delivered only in established data operation with a proven, fresh revolution
  identity at or after activation; anything else is withheld and counted, while the handshake, rekey and TIMING still
  reach the session for recovery (B-W1-02). Arrival times are the kernel's receive timestamps (SO_TIMESTAMPNS), not the time the node's single loop got to the
  datagram. Steady state: each sample's innovation
  against a reference fit of the older samples, taken only from samples whose round-trip delay is no worse than those the
  fit uses; the median of the last 5 is the filtered phase error; node A also
  checks B's reported ring against A + 90°. Warning: a phase-only correction of the reference. Suspension: data plane
  closed, peer told (SUSPEND), realignment under a new generation; data resumes only at a new future revolution. A
  datagram gets a revolution identity from its arrival time only within ±8 movements (one corner, ±5.19 ms) of where it is expected;
  otherwise none (a delayed envelope is never given a later revolution's identity by timing). An exact whole-revolution
  delay cannot be told apart by timing; the node counts the identity conflict and acceptance stays with the PQC
  session's authenticated sequence and replay checks.
- `w1/node.py` — one node process: its own clock (offset, ppm, injected steps), its own production vault build, its
  own O-6 trust store, a PQC endpoint (A = initiator, B = responder), the Genesis gate authorizing all 32 movements of
  every envelope (frozen GTX R3 Stream/Gate/Signer), one 512-byte datagram per revolution. The transport starts only
  with a confirmed O-6 Admission; signed records published as files are applied on reload. A localhost control port is
  test orchestration only.
- `w1/relay.py` — TEST ONLY impairment relay: seeded per-direction delay, jitter, loss, duplication; bounded queue.
- `tools/run_w1.py` — provisions each pair from the deterministic TEST gate root (never the production master key),
  runs the scenarios and the loss trials, runs ACVP and Wycheproof on each node's own build.
- `tests/test_chronos.py` (W-01) and `tools/mutation_check.py` (W-02): deterministic simulation of the sync and 14
  mutants.

## Scenarios (W-03)
- **S1 baseline** (2 ms each way, 0.2 ms jitter, B clock +60 ppm and offset): handshake, alignment, data both ways
  exact and in order, a rekey, data again; no suspension; link id and handshake binding the same at both ends.
- **S2 delay beyond a revolution** (35 ms each way, 0.5 ms jitter, 0.1 ms asymmetry): alignment and exact data.
- **S3 clock faults on B**: +0.8 ms step (1.23 movements; |e| + u provably under 2) → warning and correction, no suspension; +3.0 ms step → both suspend,
  realign, data resumes; suspension latency and recovery time measured; data exact throughout.
- **S4 unprovable bound** (stated asymmetry bound 4 ms): alignment fails closed; the data plane never opens.
- **S5 O-6 across processes**: a block published while idle ends the session at the next rekey and refuses a new one;
  a gate-root lift restores the same link id and data; a block published while a rekey is in flight ends the session;
  a second lift restores it.
- **Loss trials**: handshake and first-attempt rekey at 0, 1, 5, 10, 20% datagram loss on five parallel pairs;
  acceptance ≥ 99.9% each (Human Gate).
- **KATs**: ACVP 285/285 and Wycheproof 866/866 (2 N/A by rule) on each node's own test-export build.

## Stated boundary
W1 proves process isolation, real sockets, two vaults and two trust stores, and the Chronos sync on independently
scheduled clocks with injected ppm error and steps. It does not prove independent hardware clocks or a real network
path: W2 repeats qualification on two machines. The asymmetry bound (0.2 ms here) is a stated assumption that the
relay honours; four timestamps cannot measure one-way delay.
