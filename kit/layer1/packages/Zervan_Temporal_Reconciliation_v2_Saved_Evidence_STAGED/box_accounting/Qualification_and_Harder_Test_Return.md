# QUALIFICATION AND HARDER TEST RETURN — BOX ARITHMETIC ACCOUNTING

Standing: QUALIFIED TO STAGE — document-level design review; bounded synthetic prototype tested.
Canonical: FALSE. Promotion: NONE. Freeze: NONE. Authority: NONE. Human Gate: ACTIVE.
No Compression Out: ACTIVE. Originating-data mutation: DISALLOWED.
Authorization: “Qualify. Then. Test harder.”
Producer: single Chat/Codex author and Python prototype execution. No independent Zervan component or credential issuance is claimed.

## Input and qualification

Input: CR_Box_Arithmetic_Accounting_Auditable_Compression_STAGED.md, preserved unchanged in this package. Its stage-only header remains historical standing; this separate receipt records subsequent qualification.

Document review PASS for explicit scope, typed arithmetic, attributable adjustments, local/cross-Box reconciliation, identity and transformation mapping, dependence, candidate disposition completeness, bounded recheck, partial returns, compression/reconstruction distinction, and authorization limits. Qualification is design completeness/internal consistency within that scope, not complete parent admission or mathematical certification of every Box.

## Test formation

Fresh synthetic seed 1060003; no prior injury example, prior Flow fixture, or prior compression dataset reused. A standalone Python prototype exercises representative rules. It is not the native Zervan interface, scheduler, complete validator, or a live Drone formation.

Ledger: 64 Boxes, 4,096 identified tokens, 20,000 transfers. Location replay checks identity and event order; per-Box balances check quantities; internal transfers cancel in the global account.

Fuzz: 1,000 valid handoffs and 5,000 deliberately injected faults: 2,000 equal-count substitutions/duplicates, 2,000 missing/extra records, and 1,000 omitted candidates concealed by duplicate dispositions. Expected labels arise from explicit fixture construction. Same generator and author supply cases and prototype: these are controlled checks, not independent witnesses or general detection-rate evidence.

Additional cases cover unknown quantities, incompatible units, unsupported balancing adjustments, attributed corrections, stale/mismatched versions, pending acknowledgements, declared/undeclared expansion, NULL/plurality, compensating errors, shared evidence roots, and a bounded stop counter. The stop counter is a minimal budget example, not a complete scheduler test.

## Actual initial failure and correction

Initial run: 6,092/6,095 checks passed; three reconstruction checks failed, one at each codec level. Byte restoration passed. The Python source payload used integer dictionary keys, which JSON decoded as strings. Exact encoded-byte preservation therefore did not establish restoration of the original in-memory typed representation.

Correction: explicitly encode account Box keys as decimal strings and record their mapping to integer-indexed arrays. This fixes the synthetic payload contract before encoding. It does not silently redefine the original input after restoration. The initial results are preserved separately. The staged design remains unchanged; this is implementation evidence for its unresolved typed-schema requirement.

Final rerun: 6,095/6,095 checks passed; zero failed expectations. All 1,000 valid handoffs reconciled. All 5,000 labelled injected faults returned the expected defect classification. Zero observed classification errors in these constructed cases is not a population error rate or a general guarantee.

## What arithmetic alone missed

Each of 2,000 equal-count identity faults preserves the handoff count. A count-only check cannot detect them; multiset identity reconciliation did.

A deliberately compensated +1/-1 corruption preserved the global total, while the two local accounts returned residuals. A deliberately false premise still satisfied its arithmetic equation. Three views with one source root remained one source root. These outcomes bound the claim: arithmetic provides cheap consistency checks; identity, provenance, scope and premise checks remain necessary.

## Auditable compression result

Full synthetic JSON payload: 1225989 bytes. It contains the question, seed, producer/authority, initial locations, complete event log, final locations, accounts, explicit key mapping, units, formulas, scope, dependence and unresolved surface. Byte equality and complete decoded-object equality passed at all tested levels after the mapping correction.

| zlib level | Encoded bytes | Size ratio | Compression ms | Restoration ms |
|---|---:|---:|---:|---:|
| 1 | 262,160 | 4.68× | 8.16 | 3.96 |
| 6 | 206,704 | 5.93× | 67.92 | 4.49 |
| 9 | 193,196 | 6.35× | 260.68 | 3.21 |

Times are medians of three local codec repetitions, exclude dataset generation, audit comparison and end-to-end scheduling, and are not confidence estimates. Size compression is not time compression. No net runtime improvement is claimed.

A one-bit damaged stream was rejected or failed exact comparison; a truncated stream was rejected. A deliberately incomplete summary round-tripped successfully but lacked the required event log, demonstrating why byte-codec success alone cannot certify complete analytical preservation. These are selected damage cases, not an exhaustive corruption model.

## Remaining surface and termination

Not tested: arbitrary semantic transformations; full audit-schema obligation validation; inaccessible/version-changed external references; numerical tolerance calibration; actual concurrent scheduling or cyclic dependencies; empirical observation truth; native Room/Net admission; authorization enforcement in production; reset/state destruction; full-system deployment or canonical integration.

Return: stage design qualification PASS; selected synthetic arithmetic/identity/codec checks PASS after an exposed and corrected representation defect. Initial failure retained. Original stage object preserved. No freeze, promotion, reset or independent component execution. Bounded test operation complete.
