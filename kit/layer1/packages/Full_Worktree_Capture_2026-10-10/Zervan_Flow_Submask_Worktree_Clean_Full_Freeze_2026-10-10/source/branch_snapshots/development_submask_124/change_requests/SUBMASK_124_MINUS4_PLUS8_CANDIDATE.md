# 124-unit baseline / four removed / eight exposed — candidate branch

Producer CHAT / Codex; WORK_ID NONE. Authority NONE; Human Gate ACTIVE.
Standing DEVELOPMENTAL; Canonical FALSE. New implementation, not recovered history.

Human steering: “at 124 units. -4, +8 native bits as a new sub mask?” and
“That's the power!!!! We must GO!” The original bit mapping remains unretrieved.
This branch tests one explicit interpretation rather than assigning it to that
missing implementation. It is not admitted by SCOPED_STATE_ADMISSION.json.

Let raw x be an unsigned W-bit word, and A its currently active bit positions.
Choose R subset A, |R|=4, and E subset {0..W-1} minus A, |E|=8.
Define A'=(A minus R) union E. Then |A'|=|A|+4. Position indices are LSB-based;
projection packs ascending source positions into ascending output positions.
The 124-unit lattice baseline is unchanged and is not a register bit width.
Exposed bits come from retained raw x; no unknown or absent raw bits are generated.

The complete return preserves raw input, source reference, W, old/new masks,
removed/exposed bit identities and values, projections and width changes.
No encoding-size, speed, entropy or compression improvement is implied.
Removed positions are not assumed to be padding. Discarding them can lose
information; the raw input and removed values must remain available for replay.

Synthetic test layout: W=16; A=0..7; R=0..3; E=8..15; A'=4..15.
Eight-bit old projection x & 255 becomes twelve-bit projection x >> 4.
Raw reconstruction is (new_projection << 4) | removed_quartet.
All 65,536 raw states are tested against these identities. Old-mask collisions
can be separated by exposed bits; new-mask collisions can be caused by removing
the quartet. This is an information-selection tradeoff with lossless retained
receipts, not proof of universally better discrimination.

Next qualification requires the actual bit-layout mapping, origin and meaning
of all four removed/eight exposed positions, original modulus and inverse/loss
rules, plus an identified downstream observation mission. No physical mechanism,
native performance or full five-module composition is established by this branch.
