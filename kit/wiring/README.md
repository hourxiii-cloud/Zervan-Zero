# kit/wiring: what the 51 restored files are used for

On 2026-12-29, 51 files came back from Central: the 48 in `kit/RESTORED_FILES.tsv` and the 3 FastCDC files. This folder records what
each one is for, connects what can be connected truthfully, and names what is still open. No restored file was changed, and no
check of Layer 1 was changed.

**None of the 51 is functional: no code that Zero runs needs one of them to do its job.** They are checked, which is evidence and
not use. The one new part that needs a restored file to work is the AC-08 record writer, and nothing calls it yet.

| File | Purpose |
|---|---|
| `WIRING.tsv` | One row for each file: hash, origin or contract, consumer, call path, positive test, negative test, CI, functional, final state |
| `proof_record.py` | Writes the AC-08 Historical Proof Record that the contract requires. It needs the restored schema, fills nothing in and refuses what it cannot state |
| `examples/` | Two admission declarations in today's format. Central's two older ones stay unchanged as history |
| `REFERENCES.tsv` | Every file that the restored documents name, labeled live, historical, unavailable or intentionally empty |
| `test_wiring.py` | The checks, each repeated on damaged copies. Run by `verify_slim.py`. Needs `jsonschema` 4.26.0, the version that every job which runs `verify_slim.py` already installs |

## Decisions of the Human Gate, 2026-12-30

| | Decision |
|---|---|
| D-1 | Where a schema and a check disagree, the contract decides. Where the contract is silent, the difference stays open and is named |
| D-2 | The old LeafcutterAnt examples stay as history. New ones that meet the schema stand beside them |
| D-3 | What was described and never built is recorded as not built. Each may be built later as its own piece of work |
| D-4 | The Human Gate looks for the original crypto policy. PQC R8 governs until then |
| D-5 | Records are checked against schemas with `jsonschema`, pinned |

## Open

| ID | What |
|---|---|
| C-PR28-01 | AC-10: the contract knows `RETRACTED` and `CORRELATION`, and the check does not. It stops with an error on either word, so nothing passes by mistake. Correcting it changes a required unit and needs its own approved step |
| W-03 | AC-10: the schema has no `CORRELATION` and has a causal `UNKNOWN` that the contract does not list. For uncertainty and truth posture the contract gives no word list, and code and schema differ. For polarity the check takes any word and the schema takes four. No word is translated |
| W-02 | AC-11: the schema requires a `state_id` that no contract explains and allows the decision `NOT_REQUIRED`, which the contract excludes. The check carries the authority and Human Gate state in each state; the schema has them once |
| C-WIRE-04 | The crypto policy itself is missing |
| C-WIRE-05 | `crypto/policies/crypto_policy.yaml` holds the Python code of a verifier |
| C-WIRE-06 | Described and never built: a Run Plan compiler, the operator `noop.echo`, a FastCDC chunker, and a writer of freeze manifests and of admission declarations |
| C-WIRE-07 | An admission route must hold the hash of the declaration, and the declaration the hash of the route. No pair can hold both truly. The new examples say that they have no route |
| C-WIRE-08 | AC-08: the proof ID covers the object, the revision, the state root, the coordinate and the reasons. Two proofs about different questions can have the same ID |
| C-WIRE-09 | AC-08: a missing state root, a missing witness and a missing provenance route are reasons to block, but the schema refuses the record that has one. The writer refuses too, and names the field |
| C-WIRE-10 | Every LeafcutterAnt rule asks for chunks of 64 to 256 MiB. The FastCDC profile that it names allows at most 32 MiB |
| C-WIRE-11 | Two documents stop in the middle, in Central too: the Admission placement note and the Git recovery playbook |
