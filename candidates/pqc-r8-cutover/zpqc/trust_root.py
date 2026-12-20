"""O-6 build-time trust pins (P7 / O6-B-06 / B-LC.5).

A node accepts exactly one gate root per environment, pinned here. A root is never accepted or changed in-band: a new
root is a new build carrying a new pin, committed and frozen (git tag) by the Human Gate, verified by hash out of band
and deployed by re-provisioning.

PROD_ROOT_FP is deliberately empty in this candidate: the real gate root (K3) is generated offline by the Human Gate
with tools/gate_keytool.py, sealed as two ZGK1 copies (H-1), and its fingerprint is pinned here in the cutover build.
Until then a production trust store refuses to start (fail closed).

TEST_ROOT_FP pins the deterministic test root used by the test suite (tests/testpki.py, TEST ONLY). TEST_DENY lists
the fingerprints of every deterministic test signing key; a production store refuses any of them in any role, even
if one were pinned by mistake (defense in depth)."""

PROD_ROOT_FP = bytes.fromhex("ab1a333dc13f62aab7db3a66266919c9ae8ab394bcb79ba83a8502fe4da7c3cf098ae5f84cd08a30fd698f7ea1b929ec")  # Human Gate cutover build: master gate key (K3) fingerprint

# SHA-384 of the test root public key (seed = SHA-384("ZERVAN-O6 TEST ROOT")[:32]); checked by T-O6-17.
TEST_ROOT_FP = bytes.fromhex(
    "b38712594f0bfc7ec037c44ae70d8107af9f29f82ea1e853"
    "41703f8cadfe2ead5d9de9b728c6274ae8da6e4ec80dc480")
# Test root and test operational signers (tests/testpki.py), checked by T-O6-17.
TEST_DENY = frozenset(bytes.fromhex(h) for h in (
    "b38712594f0bfc7ec037c44ae70d8107af9f29f82ea1e85341703f8cadfe2ead5d9de9b728c6274ae8da6e4ec80dc480",
    "3b84d8caeb2344a7209953a79ea552fc08238db4fc91ebd948fd157508ddb32c2075b14496f5c08b0b5cfe78206957b5",
))
