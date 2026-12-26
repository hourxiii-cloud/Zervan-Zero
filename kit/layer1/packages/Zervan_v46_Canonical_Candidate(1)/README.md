# Zervan v46 canonical candidate package

This is a corrected, reviewable candidate package assembled from the supplied
three-file v46 archive. It is not published and does not claim canonical
standing. The original archive is retained unchanged as `source_original.zip`.

The Human Gate explicitly controls Clean Room open/admit/export actions and
Flash Override. The corrected lattice count is 1,906,624. Intake rechecks both
hashes and length before releasing bytes. The candidate preserves the source
claims and labels unqualified modules HOLD or SOURCE-ONLY.

Validate with `python3 -m unittest discover -s tests -v`. Read `CANONICAL_ENTRY.md`
and `verification/QUALIFICATION_RECEIPT.json` for load order, test results,
scope, preserved distinctions, and unresolved work. ZIP hashes and file bindings
are in the receipt and manifest.
