"""R-19 / O-1: PQC candidate R8 (O-6 key custody + H-5, native vault) run over this Rev-B transport (candidate R3).
R3: every simulated Link is built from the O-6 admissions of the two PQC endpoints, and its link id is the
gate-issued O-6 link id the handshake signs (one id, end to end).
The PQC package is imported read-only, after its own SHA256SUMS is checked and that file's hash matches the pin.
The PQC vault library is taken from ZPQC_VAULT_LIB (the runner builds it from the pinned package, production build).
Gate keys and link ids for the simulated links come from tests/testkeys.py (TEST ONLY); the transport refuses to run
without them.
Usage: r19_integration.py <pqc package dir> <out.json> [trials]"""
import hashlib, json, os, statistics, sys

PQC_SUMS_PIN = "f9ed1f77127a5094003c782f897bc801b929dc9bcd0935accd94f159d2d753a2"  # candidates/pqc-r8/SHA256SUMS.txt (PQC R8)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from gtx import constants as GC, transport as GT  # noqa: E402
from testkeys import test_keys  # noqa: E402  (TEST ONLY)
from fractions import Fraction  # noqa: E402


def verify_pqc(d):
    sums_path = os.path.join(d, "SHA256SUMS.txt")
    if hashlib.sha256(open(sums_path, "rb").read()).hexdigest() != PQC_SUMS_PIN:
        raise SystemExit("PQC SHA256SUMS.txt does not match the pinned PQC R8 value")
    n, listed = 0, set()
    for line in open(sums_path, encoding="utf-8"):
        h, p = line.rstrip("\n").split("  ", 1)
        if hashlib.sha256(open(os.path.join(d, p), "rb").read()).hexdigest() != h:
            raise SystemExit("PQC file changed: " + p)
        listed.add(p)
        n += 1
    for dp, dn, fn in os.walk(d):  # R2 correction 2: nothing unlisted (e.g. a planted build.rs) may sit in the tree
        for f in fn:
            rel = os.path.relpath(os.path.join(dp, f), d).replace(os.sep, "/")
            if rel != "SHA256SUMS.txt" and rel not in listed:
                raise SystemExit("PQC tree has an unlisted file: " + rel)
    return n


def stats(xs):
    xs = sorted(xs)
    if not xs:
        return None
    pct = lambda p: xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]
    return {"n": len(xs), "mean": statistics.fmean(xs), "p50": pct(50), "p99": pct(99), "max": xs[-1]}


def main(pqc_dir, out, trials):
    files = verify_pqc(pqc_dir)
    sys.path.insert(0, pqc_dir)
    sys.path.insert(0, os.path.join(pqc_dir, "tests"))
    from helpers import Pair  # noqa: E402
    from zpqc import constants as PC  # noqa: E402
    vlib = os.environ.get("ZPQC_VAULT_LIB", "")
    rep = {"pqc_package": {"sha256sums_pin": PQC_SUMS_PIN, "candidate": "PQC R8 (candidates/pqc-r8)", "files_verified": files,
                           "modified": False, "vault_library": vlib,
                           "vault_library_sha256": hashlib.sha256(open(vlib, "rb").read()).hexdigest() if vlib and os.path.isfile(vlib) else None},
           "transport": "gtx Rev-B candidate R3 (full 512 B per direction; O-6 admission at Link construction)"}
    agree = {"ENVELOPE": (PC.ENVELOPE, GC.ENVELOPE_BYTES), "IDENTITY": (PC.IDENTITY, GC.IDENTITY_BYTES),
             "PAYLOAD": (PC.PAYLOAD, GC.PAYLOAD_BYTES), "TURNOVER": (PC.TURNOVER, GC.TURNOVER_BYTES),
             "TURNOVER_SLOT": (PC.TURNOVER_SLOT, GC.TURNOVER_SLOT), "MOVEMENT_HZ": (PC.MOVEMENT_HZ, float(GC.MOVEMENT_HZ)),
             "REVOLUTION_HZ": (PC.REVOLUTION_HZ, float(GC.REVOLUTION_HZ))}
    rep["constants_agree"] = {k: a == b for k, (a, b) in agree.items()}
    results = {}

    from zpqc import session as S  # noqa: E402

    def admissions(p, sI, sR, kI, kR):
        now = p.clock.now_ms() // 1000
        return ((sI.admission(p.link_id, kI, kR, now), sI), (sR.admission(p.link_id, kR, kI, now), sR)), now

    def glink(p, seed, **chan):
        adm, now = admissions(p, p.tsI, p.tsR, p.kI, p.kR)
        return GT.Link(p.I, p.R, p.clock, seed=seed, keys=test_keys(seed), link_id=p.link_id, admissions=adm,
                       now=now, **chan)

    def pair(seed, **chan):
        p = Pair(seed=seed)  # builds its own simulator link, which is replaced before any envelope moves
        p.L = glink(p, seed, **chan)
        return p

    # 1. Rate, order and content: one data record per revolution I->R over 1,542 revolutions (32 s)
    p = pair(1)
    ok = p.establish()
    t0 = p.L.rev
    sent = []
    for k in range(1542):
        msg = bytes([1]) + k.to_bytes(4, "big") + hashlib.sha256(k.to_bytes(4, "big")).digest()
        p.I.send_app(1, msg[1:])
        sent.append(msg)
        p.run(1)
    p.run(8)
    got = [d for _, d in p.R.delivered]
    ab_log = [r for r in p.L.delivery_log[GC.STREAM_AB] if r > t0]
    window = ab_log[:1542]
    rate = Fraction(len(window)) / (Fraction(window[-1] - window[0] + 1) / GC.REVOLUTION_HZ) if window else 0
    unified = p.L.link_id == p.link_id == p.R.link_id == p.I.link_id and p.L.o6_binding == p.I.o6_bind == p.R.o6_bind
    results["rate_order_content"] = {
        "result": "PASS" if ok and got == sent and rate == GC.REVOLUTION_HZ and unified else "FAIL",
        "link_id_unified_and_binding_signed": unified, "protocol_version": PC.VERSION,
        "session_established": ok, "records_sent": len(sent), "records_delivered_in_order_exact": got == sent,
        "envelopes_per_second_I_to_R": float(rate), "expected": float(GC.REVOLUTION_HZ)}

    # 2. Handshake and first-attempt rekey under transaction loss (envelope loss = 1 - (1 - q)^4)
    loss_rows = {}
    all_ok = True
    for L_env in (0.0, 0.01, 0.05, 0.10, 0.20):
        q = 1 - (1 - L_env) ** 0.25
        hs, rk, hs_fail, rk_fail = [], [], 0, 0
        for k in range(trials):
            p = pair(1000 + k, txn_loss=q)
            t = p.clock.now()
            p.run_until(lambda: p.I.state in ("ADMITTED", "TERMINATED") and p.R.state in ("ADMITTED", "TERMINATED", "PRE"), limit=4000)
            if p.I.state != "ADMITTED":
                hs_fail += 1
                continue
            hs.append(p.clock.now() - t)
            p.run(5)
            t = p.clock.now()
            p.I.start_rekey()
            p.run_until(lambda: p.I.state == "TERMINATED" or p.R.state == "TERMINATED" or p.I.rk_fails > 0 or p.R.rk_fails > 0
                        or (p.I.send.epoch == 1 and p.R.send.epoch == 1 and p.I.drain is None and p.R.drain is None),
                        limit=4000)
            # R2 correction 2: success only if both stay admitted, both switched, both drains done, no rekey failure
            if (p.I.state == "ADMITTED" and p.R.state == "ADMITTED" and p.I.send.epoch == 1 and p.R.send.epoch == 1
                    and p.I.drain is None and p.R.drain is None and p.I.rk_fails == 0 and p.R.rk_fails == 0):
                rk.append(p.clock.now() - t)
            else:
                rk_fail += 1
        hs_rate = (trials - hs_fail) / trials
        rk_rate = len(rk) / (trials - hs_fail) if trials > hs_fail else 0.0
        hs_s, rk_s = stats(hs), stats(rk)
        row_ok = hs_rate >= 0.999 and rk_rate >= 0.999 and (hs_s is None or hs_s["max"] <= PC.T_HS) and (rk_s is None or rk_s["max"] <= PC.T_RK_TOTAL)
        all_ok &= row_ok
        loss_rows["%g%%_envelope_loss" % (L_env * 100)] = {
            "transaction_loss": q, "trials": trials, "handshake_success": hs_rate, "rekey_first_attempt_success": rk_rate,
            "handshake_s": hs_s, "rekey_s": rk_s, "meets_human_gate_99_9": row_ok}
    results["loss_recovery"] = {"result": "PASS" if all_ok else "FAIL", "acceptance": "Human Gate threshold >= 99.9% (ruled 2026-12-11); maxima within T_HS 15 s / T_RK_TOTAL 45 s", "rows": loss_rows}

    # 3. Duplication and delay
    p = pair(7, dup=0.5)
    ok_d = p.establish()
    for k in range(200):
        p.I.send_app(1, k.to_bytes(4, "big")); p.run(1)
    p.run(8)
    dup_ok = ok_d and [d for _, d in p.R.delivered] == [bytes([1]) + k.to_bytes(4, "big") for k in range(200)]
    p = pair(8, max_delay=2)
    ok_l = p.establish(limit=6000)
    for k in range(200):
        p.I.send_app(1, k.to_bytes(4, "big")); p.run(1)
    p.run(12)
    dl = [int.from_bytes(d[1:], "big") for _, d in p.R.delivered]
    delay_ok = (ok_l and len(dl) >= 100 and dl == sorted(set(dl)) and set(dl) <= set(range(200))
                and p.I.state == "ADMITTED")  # R2 correction 2: an empty or foreign delivery is not a pass
    results["duplication"] = {"result": "PASS" if dup_ok else "FAIL", "no_duplicate_delivery": dup_ok}
    results["delay"] = {"result": "PASS" if delay_ok else "FAIL", "in_order_no_duplicates": delay_ok,
                        "acceptance": "in order, no duplicates, only sent records, at least 100 of 200 delivered",
                        "delivered_of_200": len(dl), "late_dropped_by_transport": p.L.rx[GC.STREAM_AB].stats["duplicate_or_late"],
                        "session_state": p.I.state}

    # 4. Restart: both streams restarted mid-session, and once mid-handshake
    p = pair(9)
    ok_r = p.establish()
    base = p.L.rev
    p.L.restarts = {GC.STREAM_AB: {(base + 3) * 32 + 10}, GC.STREAM_BA: {(base + 3) * 32 + 20}}
    for k in range(100):
        p.I.send_app(1, k.to_bytes(4, "big")); p.run(1)
    p.run(10)
    rs = [int.from_bytes(d[1:], "big") for _, d in p.R.delivered]
    restart_ok = ok_r and p.I.state == "ADMITTED" and p.R.state == "ADMITTED" and rs == sorted(set(rs)) and len(rs) >= 98
    p2 = Pair(seed=10)
    p2.L = glink(p2, 10, restarts={GC.STREAM_AB: {2 * 32 + 5}, GC.STREAM_BA: {4 * 32 + 5}})
    hs_restart_ok = p2.establish()
    results["restart"] = {"result": "PASS" if restart_ok and hs_restart_ok else "FAIL",
                          "mid_session_session_survives": restart_ok, "records_delivered_of_100": len(rs),
                          "mid_handshake_recovers": hs_restart_ok}

    # 5. Gate denial on a live session withdraws one envelope; the session continues
    p = pair(11)
    ok_g = p.establish()
    target = p.L.rev + 5
    from dataclasses import replace
    p.L.tamper = lambda s, req: replace(req, tag=bytes(48)) if (s == GC.STREAM_AB and req.revolution == target and req.phase == 20) else req
    r0 = p.L.rev
    for k in range(50):
        p.I.send_app(1, k.to_bytes(4, "big")); p.run(1)
    p.run(10)
    gd = [int.from_bytes(d[1:], "big") for _, d in p.R.delivered]
    withdrawn = target - r0  # the record carried in the denied revolution's envelope
    gate_ok = (ok_g and p.L.denied[GC.STREAM_AB] == 1 and p.I.state == "ADMITTED"
               and gd == [k for k in range(50) if k != withdrawn])  # R2 correction 2: exact expected records
    results["live_gate_denial"] = {"result": "PASS" if gate_ok else "FAIL", "records_delivered_of_50": len(gd),
                                   "withdrawn_record": withdrawn, "exact_expected_records": gate_ok,
                                   "denials": p.L.denied[GC.STREAM_AB]}

    # 6. R3 / H-5 across the transport: a K3-op block ends the session at its next rekey and stops any new Link;
    #    a gate-root lift (with its decision reference) restores the same link id, and a new session runs on it.
    p = pair(12)
    ok_b = p.establish()
    now = p.clock.now_ms() // 1000
    held_adm, held_now = admissions(p, p.tsI, p.tsR, p.kI, p.kR)  # evidence taken before the block
    blk = p.gate.next_addition(now, blocked=[p.link_id])
    for st in (p.tsI, p.tsR):
        st.accept_addition(blk, now)
    rekey_refused = (not p.I.start_rekey()) and p.I.state == "TERMINATED" and "O-6" in (p.I.reason or "")
    from zpqc.custody import TrustError
    try:  # earlier evidence no longer confirms: the constructor refuses
        GT.Link(p.I, p.R, p.clock, seed=12, keys=test_keys(12), link_id=p.link_id, admissions=held_adm,
                now=p.clock.now_ms() // 1000)
        stale_refused = False
    except ValueError:
        stale_refused = True
    try:  # and the trust store issues no new evidence for a blocked link
        glink(p, 12)
        fresh_refused = False
    except TrustError:
        fresh_refused = True
    new_link_refused = stale_refused and fresh_refused
    ref = hashlib.sha384(b"Human Gate review record: block on this link was raised in error").digest()
    base2 = p.gate.root.base_list(2, now, now + 20 * 86400, lifts=[(p.link_id, ref)])
    for st in (p.tsI, p.tsR):
        st.accept_base_list(base2, now)
    hb = p.gate.op.addition(p.gate.delegation, 2, 1, p.tsI.add_hash, now, now + 86400)
    for st in (p.tsI, p.tsR):
        st.accept_addition(hb, now)
    p.I = S.Endpoint("I", "I", p.skI, p.pkI, p.ink, p.bouncer, p.clock, peer_kid=p.kR, auth_ref=p.auth, ops=p.ops,
                     custody=p.tsI, link_id=p.link_id)
    p.R = S.Endpoint("R", "R", p.skR, p.pkR, p.ink, p.bouncer, p.clock, custody=p.tsR)
    p.L = glink(p, 13)
    p.I.start(p.ops)
    ok_after = p.establish()
    p.I.send_app(1, b"after lift")
    p.run(6)
    resumed = ok_after and p.R.link_id == p.link_id and [d for _, d in p.R.delivered] == [bytes([1]) + b"after lift"]
    results["h5_block_and_lift"] = {
        "result": "PASS" if ok_b and rekey_refused and new_link_refused and resumed and p.tsI.lifts else "FAIL",
        "block_ends_session_at_rekey": rekey_refused, "block_refuses_new_link": new_link_refused,
        "root_lift_restores_same_link_id": resumed, "lift_decision_ref_recorded": bool(p.tsI.lifts)}

    rep["results"] = results
    rep["O-1_answer"] = {
        "streams": "one envelope stream per direction at 48.1875 Hz (Human Gate 2026-12-11)",
        "order": "in order per stream (late envelopes dropped by the transport, never reordered)",
        "duplication": "at most once per stream (duplicates suppressed by revolution)",
        "loss": "lossy: an envelope is delivered only if all four transactions arrive; per-transaction loss q gives envelope loss 1-(1-q)^4",
        "profile_I": "stays disabled: I-1 requires no loss, and this transport is lossy by contract"}
    rep["R-19"] = "PASS" if all(v["result"] == "PASS" for v in results.values()) and all(rep["constants_agree"].values()) else "FAIL"
    json.dump(rep, open(out, "w"), indent=2)
    print(json.dumps({"R-19": rep["R-19"], **{k: v["result"] for k, v in results.items()}}))
    return 0 if rep["R-19"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 200))
