"""Genesis Transport R3: O-6 admission at Link construction (converged H-5 + Transport R3 design, Seat B PASS).

A Link is constructed only from validated O-6 evidence: one Admission per end, each issued by that end's own
TrustStore (zpqc.custody, the pinned PQC candidate R8) and confirmed here by a fresh admit() against that store.
The Link's 48-byte link id must equal the admitted O-6 link id (H-2: one id, end to end), both ends must have been
admitted under the same certificate binding, and each end must name the other. Missing, mismatched, stale or
unverified evidence -> ValueError, and no Link object exists. The transport does not rebuild O-6 authority itself:
it consumes the admission and lets the trust store decide."""


def require(link_id: bytes, admissions, now: int) -> bytes:
    try:
        from zpqc import custody as O
    except ImportError:
        raise ValueError("O-6 trust store (zpqc, PQC candidate R8) not importable: no Link without admission")
    if not isinstance(admissions, (tuple, list)) or len(admissions) != 2:
        raise ValueError("Link requires exactly two O-6 admissions (one per end)")
    if not isinstance(now, int) or isinstance(now, bool):
        raise ValueError("Link requires the current UTC time in seconds (int) to confirm admissions")
    binds, ends = [], []
    for pair in admissions:
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError("each admission is (Admission, TrustStore)")
        adm, store = pair
        if not isinstance(adm, O.Admission) or not isinstance(store, O.TrustStore):
            raise ValueError("Link requires a validated O-6 Admission and its TrustStore (no substitutes)")
        if adm.link_id != link_id:
            raise ValueError("Link id differs from the admitted O-6 link id")
        try:
            binds.append(adm.confirm(store, now))
        except O.TrustError as e:
            raise ValueError("O-6 admission not confirmed: %s" % e)
        ends.append((adm.kid_self, adm.kid_peer))
    if binds[0] != binds[1]:
        raise ValueError("the two ends were admitted under different link certificates")
    if ends[0] != (ends[1][1], ends[1][0]):
        raise ValueError("the two admissions do not name each other as the ends of this link")
    return binds[0]
