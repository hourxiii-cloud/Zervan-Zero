# Superseded isolator — repository copy

`sources/repository/…/observers/pressure/controlled_pressure_isolator.py` is the pre-CR-004 isolator (OR-8, 15/15 self-test). It is preserved unchanged as historical source because the repository archive must stay byte-identical.

**It is not an authoritative gate.** It admits nested payloads that claim `disposition: PROMOTED`, `confidence_status: FACT` or `claim_ceiling: CANONICAL` (Seat C finding, 2026-11-29).

**Authoritative isolator:** the corrected version inside the frozen unified package,
`animal_kingdom/engine/observers/pressure/controlled_pressure_isolator.py`
SHA-256 `68c43edf651b00761987d7537ea62c8c42ffd8f540705b577c93319f29c9b868`

**Enforcement:** `verify.py` runs the repository observer chain only on a gated working copy where the corrected isolator replaces the superseded one, and checks that SHA-256 before running. If it doesn't match, the chain does not run. Any other runtime path that applies pressure must load an isolator with that SHA-256 or refuse to run.
