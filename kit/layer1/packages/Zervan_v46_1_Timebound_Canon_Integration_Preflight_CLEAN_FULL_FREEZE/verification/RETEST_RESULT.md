# Retest result

Run: `bash retest_temporal_map_readonly.sh <repo> <crosswalk.zip> <crosswalk-receipt.json> <full-freeze.zip> <full-freeze-receipt.json>`

Result: PASS. Crosswalk archive hash/length, ZIP CRC, member hashes, noncanonical freeze standing, and four CR byte matches to baseline `bf8c82dfb911ba4eac4b984c77ace741c4e81c6f` passed. Full captured snapshot: 3,947 payload files verified with SHA-256/SHA-512. Targeted tests: 34 passed (15 relational flow, 4 admission, 11 proportional force, 4 submask). Exhaustive submask reference comparison: 65,536 states. Flow-math admission validator passed; physical applicability and independently deployed runtime remain unvalidated.

Checkout: `candidate/hostile-code-clean-room-boundary`, HEAD `bf8c82dfb911ba4eac4b984c77ace741c4e81c6f`; three pre-existing untracked paths were unchanged. No commit, push, canon write, or promotion occurred.

The symbolic cardinal allocation check is a separate, narrow arithmetic test. It does not prove real ID assignment or routing.
