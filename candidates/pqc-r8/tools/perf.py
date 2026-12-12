"""T-PERF-01..06 and R3.2 C7 measured criteria M1..M4.
Primitive and AEAD timings are wall-clock on the host that runs this script (recorded in the report).
Protocol latencies (M1..M4) are measured in protocol time on the slot simulator (48.1875 Hz per direction):
they measure the protocol's own logic, not Genesis transport behavior (O-1 remains open).
Usage: perf.py <out.json> [trials]"""
import json
import os
import platform
import random
import resource
import statistics
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
from helpers import Pair, crypto, C  # noqa: E402


def stats(xs):
    xs = sorted(xs)
    n = len(xs)

    def pct(p):
        return xs[min(n - 1, max(0, int(round(p / 100.0 * (n - 1)))))]
    return {"n": n, "mean": statistics.fmean(xs), "p50": pct(50), "p95": pct(95), "p99": pct(99), "max": xs[-1]}


def timeit(fn, n):
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append((time.perf_counter() - t) * 1000.0)
    return stats(out)


def primitives(n):
    """R5: every primitive runs in the native vault (production library when run by the qualification runner)."""
    sk, pk = crypto.dsa_generate()
    sig = crypto.dsa_sign(sk, b"m" * 48, "c")
    dk, ek = crypto.kem_generate()
    ss, ct = crypto.kem_encaps(ek)
    p = Pair()
    p.establish()
    key, pfx = p.I.send.key, p.I.send.pfx  # live traffic key and prefix (handles)
    pt, aad = b"p" * 357, b"a" * 164
    c = crypto.aead_seal(key, pfx, 1, pt, aad)

    def kg():
        crypto.dsa_generate()[0].zeroize()

    def kk():
        crypto.kem_generate()[0].zeroize()

    def ke():
        crypto.kem_encaps(ek)[0].zeroize()

    def kd():
        crypto.kem_decaps(dk, ct).zeroize()
    return {
        "ml_dsa_65_keygen_ms": timeit(kg, n),
        "ml_dsa_65_sign_ms": timeit(lambda: crypto.dsa_sign(sk, b"m" * 48, "c"), n),
        "ml_dsa_65_verify_ms": timeit(lambda: crypto.dsa_verify(pk, sig, b"m" * 48, "c"), n),
        "ml_kem_768_keygen_ms": timeit(kk, n),
        "ml_kem_768_encaps_ms": timeit(ke, n),
        "ml_kem_768_decaps_ms": timeit(kd, n),
        "aes_256_gcm_seal_per_envelope_ms": timeit(lambda: crypto.aead_seal(key, pfx, 1, pt, aad), n * 10),
        "aes_256_gcm_open_per_envelope_ms": timeit(lambda: crypto.aead_open(key, pfx, 1, c, aad), n * 10),
        "note": "each call crosses into the vault thread (hand-off + post-operation stack scrub included)",
    }


def envelope_path(n):
    p = Pair()
    p.establish()
    ident, turn = b"\x00" * 127, b"\x00" * 4
    seal = []
    for _ in range(n):
        t = time.perf_counter()
        pl = p.I._seal(C.REC_DATA, b"\x01" + b"x" * 353, ident, turn)
        seal.append((time.perf_counter() - t) * 1000.0)
        p.R.receive(ident, pl, turn)
    return {"envelope_seal_full_path_ms": stats(seal), "slot_budget_ms": C.SLOT_SECONDS * 1000.0}


def handshake_wall(n):
    out, rk = [], []
    for _ in range(n):
        t = time.perf_counter()
        p = Pair()
        p.establish()
        out.append((time.perf_counter() - t) * 1000.0)
        t = time.perf_counter()
        p.I.start_rekey()
        p.run_until(lambda: p.I.send.epoch == 1 and p.R.send.epoch == 1, limit=500)
        rk.append((time.perf_counter() - t) * 1000.0)
    return {"handshake_compute_and_sim_wall_ms": stats(out), "rekey_compute_and_sim_wall_ms": stats(rk)}


def m1_m2_revocation(trials, rng):
    T, E, D = [], [], []
    for k in range(trials):
        p = Pair(seed=k + 1)
        p.establish()
        p.run(rng.randint(0, 96))
        t_rev = p.clock.now()
        p.bouncer.revoke(p.auth)
        p.L.hooks.append(lambda s, p=p: p.I.state == "ADMITTED" and p.I.app_q.append(b"\x01m"))
        p.run_until(lambda: p.R.state == "TERMINATED", limit=500)
        # D: first detection at either endpoint (the detecting side sends a close record to its peer).
        # T: when R (the side accepting I's traffic) stops accepting.
        det = min(x for x in (p.R.metrics.get("detected_at"), p.I.metrics.get("detected_at")) if x is not None)
        term = p.R.metrics["terminated_at"]
        T.append(term - t_rev)
        D.append(det - t_rev)
        E.append(term - det)
    return stats(T), stats(D), stats(E)


def m3_unreachable(trials, rng):
    res, ok = [], 0
    for k in range(trials):
        p = Pair(seed=k + 7)
        p.establish()
        p.run(rng.randint(0, 96))
        t0 = p.clock.now()
        p.bouncer.reachable = False
        state = {"susp": None, "accepted_susp": 0}
        base = [len(p.R.delivered)]

        def hook(s, p=p, state=state):
            if p.I.state == "ADMITTED":
                p.I.app_q.append(b"\x01u")
            if p.R.state == "SUSPENDED":
                if state["susp"] is None:
                    state["susp"] = p.clock.now()
                    base[0] = len(p.R.delivered)
                state["accepted_susp"] = len(p.R.delivered) - base[0]
        p.L.hooks.append(hook)
        p.run_until(lambda: p.R.state == "TERMINATED", limit=1000)
        res.append(p.R.metrics["terminated_at"] - t0)
        if state["susp"] is not None and state["susp"] - t0 <= C.POLL_SECONDS + 1e-9 \
                and state["accepted_susp"] == 0 and "t_suspend" in p.R.reason:
            ok += 1
    return stats(res), ok


def m4_completion(trials, rng, loss):
    hs, rk, fails, hs_fail, rk_fail = [], [], 0, 0, 0
    for k in range(trials):
        p = Pair(seed=k + 101, loss=loss)
        t0 = p.clock.now()
        p.run_until(lambda: p.I.state in ("ADMITTED", "TERMINATED") and p.R.state in ("ADMITTED", "TERMINATED", "PRE"),
                    limit=4000)
        if p.I.state != "ADMITTED":
            fails += 1
            hs_fail += 1
            continue
        hs.append(p.clock.now() - t0)
        p.run(5)
        t1 = p.clock.now()
        p.I.start_rekey()
        p.run_until(lambda: p.I.state == "TERMINATED" or p.R.state == "TERMINATED" or p.I.rk_fails > 0 or
                    p.R.rk_fails > 0 or (p.I.send.epoch == 1 and p.R.send.epoch == 1 and p.I.drain is None),
                    limit=4000)
        if p.I.state == "ADMITTED" and p.I.send.epoch == 1 and p.R.send.epoch == 1:
            rk.append(p.clock.now() - t1)
        else:
            fails += 1
            rk_fail += 1
    return {"loss": loss, "handshake_s": stats(hs) if hs else None, "rekey_to_both_switched_and_drained_s":
            stats(rk) if rk else None, "failures": fails, "handshake_failures": hs_fail,
            "rekey_attempt_failures": rk_fail, "handshake_success_rate": (trials - hs_fail) / trials,
            "rekey_first_attempt_success_rate": (len(rk) / (trials - hs_fail)) if trials > hs_fail else None,
            "trials": trials}


def main(out, trials=1000):
    rng = random.Random(2026)
    t_start = time.time()
    from zpqc import vault as V
    rep = {"host": {"python": sys.version.split()[0], "platform": platform.platform(),
                    "machine": platform.machine(), "cpus": os.cpu_count()}, "vault_library": V.lib_path(),
           "note": "Wall-clock figures are for this host only; they are not Genesis GPU measurements."}
    rep["T-PERF-01_primitives"] = primitives(200)
    rep["T-PERF-02_envelope_path"] = envelope_path(5000)
    rep["T-PERF-03_handshake_rekey_wall"] = handshake_wall(100)
    Ts, Ds, Es = m1_m2_revocation(trials, rng)
    rep["M1_revocation_T_polling_s"] = {**Ts, "proposed_acceptance": "p99 <= 1.1 s, max <= 1.5 s",
                                       "meets_proposal": Ts["p99"] <= 1.1 and Ts["max"] <= 1.5}
    rep["M1_detection_D_s"] = Ds
    rep["M2_enforcement_E_s"] = {**Es, "proposed_acceptance": "max <= 1 revolution (0.020752 s)",
                                 "meets_proposal": Es["max"] <= C.SLOT_SECONDS + 1e-12}
    m3, ok = m3_unreachable(trials, rng)
    rep["M3_failclosed_unreachable"] = {"termination_after_outage_s": m3, "trials_meeting_all_conditions": ok,
                                        "trials": trials, "meets_requirement": ok == trials,
                                        "conditions": "SUSPENDED within one poll; zero envelopes accepted while "
                                                      "SUSPENDED; TERMINATED by t_suspend"}
    rep["M4_completion_no_loss"] = m4_completion(trials, rng, 0.0)
    for pct in (1, 5, 10, 20):  # T-LOSS-01 / T-LOSS-02 (R3.3 + R3.4)
        rep["M4_completion_%dpct_loss" % pct] = m4_completion(trials, rng, pct / 100.0)
    rep["T-PERF-06_peak_rss_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    rep["runtime_s"] = round(time.time() - t_start, 1)
    json.dump(rep, open(out, "w"), indent=2)
    print("perf done", rep["runtime_s"], "s")


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 1000)
