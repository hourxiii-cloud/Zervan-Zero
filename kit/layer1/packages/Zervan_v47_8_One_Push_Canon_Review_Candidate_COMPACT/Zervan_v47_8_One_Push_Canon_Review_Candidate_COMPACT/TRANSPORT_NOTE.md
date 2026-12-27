# v47.8 Compact transport note

This transport candidate retains the complete v47.7 archive and detached receipt as its parent evidence. The v47.7 archive already contains the exact v47.6 archive and the v47.2 record/receipt, so v47.8 omits redundant top-level duplicate copies. `verification/verify_v47_2_provenance.py` descends into that immutable parent chain and verifies the original hashes. No CR content, prior evidence bytes, or lineage is discarded.

This repackaging exists to make a four-part GitHub web-upload sequence feasible. It does not change Canon standing or perform a repository write.
