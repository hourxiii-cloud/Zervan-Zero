"""W1 orchestrator: provisions two node processes per pair from a TEST gate root, starts the impairment relay, drives the
scenarios over the control ports and writes w1_report.json. Everything runs in real time on this machine.

Usage: run_w1.py --pqc <pqc-r9> --gtx <genesis-transport-r3> --vectors <repo vectors dir> --out <dir>
                 --lib-a <prod lib A> --lib-b <prod lib B> --te-a <test-export lib A> --te-b <test-export lib B>
                 [--trials N]
The orchestrator itself signs O-6 records with the deterministic TEST root (tests/testpki.py of the PQC candidate),
which needs a test-export vault (--te-a). The production master key is never involved."""
import argparse
import json
import os
import socket
import subprocess
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAY = 86400


class Ctl:
    def __init__(self, port):
        self.addr = ("127.0.0.1", port)
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.settimeout(2.0)
        self.lock = threading.Lock()

    def __call__(self, cmd, **kw):
        with self.lock:
            for _ in range(5):
                try:
                    self.s.sendto(json.dumps({"cmd": cmd, **kw}).encode(), self.addr)
                    while True:
                        data, _ = self.s.recvfrom(1 << 20)
                        return json.loads(data)
                except socket.timeout:
                    continue
            raise RuntimeError("no reply from %s to %s" % (self.addr, cmd))


def wait(pred, timeout, poll=0.05):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        v = pred()
        if v:
            return v, time.monotonic() - t0
        time.sleep(poll)
    return None, time.monotonic() - t0


class Pair:
    """Two nodes (A = I phase, initiator; B = Q phase, responder) and their relay, provisioned by one TEST gate."""

    def __init__(self, idx, a, gate_mod, O, crypto, base_port):
        self.idx, self.a = idx, a
        self.wd = os.path.join(a.out, "pair%d" % idx)
        os.makedirs(os.path.join(self.wd, "records"), exist_ok=True)
        for f in os.listdir(os.path.join(self.wd, "records")):
            os.remove(os.path.join(self.wd, "records", f))
        for f in ("provision.json", "A.pk", "B.pk"):
            if os.path.exists(os.path.join(self.wd, f)):
                os.remove(os.path.join(self.wd, f))
        p = base_port + 10 * idx
        self.ports = {"A": p, "B": p + 1, "relay": p + 2, "ctlA": p + 3, "ctlB": p + 4, "ctlR": p + 5}
        self.O, self.crypto = O, crypto
        self.procs = []
        logs = os.path.join(self.wd, "logs")
        os.makedirs(logs, exist_ok=True)
        rcfg = {"port": self.ports["relay"], "ctl_port": self.ports["ctlR"], "a_port": self.ports["A"],
                "b_port": self.ports["B"], "seed": 1000 + idx,
                "ab": {"delay_ns": 2e6, "jitter_ns": 2e5}, "ba": {"delay_ns": 2e6, "jitter_ns": 2e5}}
        json.dump(rcfg, open(os.path.join(self.wd, "relay.json"), "w"))
        self.procs.append(subprocess.Popen([sys.executable, "-I", "-B", os.path.join(ROOT, "w1", "relay.py"),
                                            os.path.join(self.wd, "relay.json")],
                                           stdout=open(os.path.join(logs, "relay.out"), "w"), stderr=subprocess.STDOUT))
        for role, ppm, off, lib in (("A", 0.0, 0.0, a.lib_a), ("B", 60.0, 7_654_321.0, a.lib_b)):
            ncfg = {"role": role, "port": self.ports[role], "relay_port": self.ports["relay"],
                    "ctl_port": self.ports["ctl" + role], "workdir": self.wd, "ppm": ppm, "offset_ns": off,
                    "asym_ns": 2e5, "pqc_dir": a.pqc, "gtx_dir": a.gtx}
            json.dump(ncfg, open(os.path.join(self.wd, role + ".json"), "w"))
            env = dict(os.environ, ZPQC_VAULT_LIB=lib)
            self.procs.append(subprocess.Popen([sys.executable, "-I", "-B", os.path.join(ROOT, "w1", "node.py"),
                                                os.path.join(self.wd, role + ".json")], env=env,
                                               stdout=open(os.path.join(logs, role + ".out"), "w"),
                                               stderr=subprocess.STDOUT))
        ok, _ = wait(lambda: all(os.path.exists(os.path.join(self.wd, r + ".pk")) for r in "AB"), 30)
        if not ok:
            raise RuntimeError("nodes did not publish their keys")
        self.pk = {r: bytes.fromhex(open(os.path.join(self.wd, r + ".pk")).read()) for r in "AB"}
        self.kid = {r: crypto.kid_of(self.pk[r]) for r in "AB"}
        now = int(time.time())
        self.g = gate_mod.Gate(env="test", t0=now)  # TEST root (deterministic seed); never the production key
        self.link_id, issue = self.g.link(self.kid["A"], self.kid["B"], nb=now - 60, na=now + 20 * DAY)
        self.nrec = 0
        self.base_seq, self.base_wire = 1, self.g.base
        self.add_seq, self.add_prev = 1, O.record_hash(self.g.adds[-1])
        for w in (self.g.delegation, self.g.base, self.g.adds[0], issue):
            self.publish(w)
        gk = {1: os.urandom(48), 2: os.urandom(48)}  # Genesis stream gate keys for this link
        prov = {"env": "test", "root_pk": self.g.root.pk.hex(), "link_id": self.link_id.hex(),
                "pk_A": self.pk["A"].hex(), "pk_B": self.pk["B"].hex(), "gate_key_1": gk[1].hex(),
                "gate_key_2": gk[2].hex()}
        json.dump(prov, open(os.path.join(self.wd, "provision.tmp"), "w"))
        os.replace(os.path.join(self.wd, "provision.tmp"), os.path.join(self.wd, "provision.json"))
        self.A, self.B, self.R = Ctl(self.ports["ctlA"]), Ctl(self.ports["ctlB"]), Ctl(self.ports["ctlR"])
        ok, _ = wait(lambda: self._ready(), 30, 0.2)
        if not ok:
            raise RuntimeError("nodes did not come up")

    def _ready(self):
        try:
            return self.A("status")["admission"] == "confirmed" and self.B("status")["admission"] == "confirmed"
        except RuntimeError:
            return False

    def publish(self, w):
        self.nrec += 1
        path = os.path.join(self.wd, "records", "%04d.hex" % self.nrec)
        open(path + ".tmp", "w").write(w.hex())
        os.replace(path + ".tmp", path)

    def addition(self, blocked=(), revoked=()):
        now = int(time.time())
        w = self.g.op.addition(self.g.delegation, self.base_seq, self.add_seq + 1, self.add_prev, now - 5,
                               now + 6 * DAY, revoked, blocked)
        self.add_seq += 1
        self.add_prev = self.O.record_hash(w)
        self.publish(w)

    def lift(self, ref):
        now = int(time.time())
        self.base_seq += 1
        w = self.g.root.base_list(self.base_seq, now - 5, now + 20 * DAY, lifts=[(self.link_id, ref)])
        self.publish(w)
        self.add_seq, self.add_prev = 0, self.O.record_hash(w)
        self.addition()  # heartbeat for the new base list

    def reload(self):
        return self.A("reload"), self.B("reload")

    def relay(self, ab, ba, seed=None):
        m = {"ab": ab, "ba": ba}
        if seed is not None:
            m["seed"] = seed
        return self.R("set", **m)

    def both(self, cmd, **kw):
        return self.A(cmd, **kw), self.B(cmd, **kw)

    def establish(self, timeout=20):
        self.both("reset")
        self.A("start")
        return wait(lambda: (lambda a, b: a["state"] == "ADMITTED" and b["state"] == "ADMITTED")(
            self.A("status"), self.B("status")), timeout, 0.05)

    def aligned(self, timeout=20):
        return wait(lambda: (lambda a, b: a["aligned"] and b["aligned"] and a["open"] and b["open"])(
            self.A("status"), self.B("status")), timeout, 0.05)

    def stop(self):
        for c in (self.A, self.B, self.R):
            try:
                c("stop")
            except RuntimeError:
                pass
        for p in self.procs:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


def data_exact(p, seconds):
    p.both("clear_data")
    p.both("data", on=True)
    time.sleep(seconds)
    p.both("data", on=False)
    time.sleep(1.0)
    la, lb = p.A("data_log"), p.B("data_log")
    ab = la["sent"] == lb["recv"] and len(la["sent"]) > 0
    ba = lb["sent"] == la["recv"] and len(lb["sent"]) > 0
    return {"a_to_b_sent": len(la["sent"]), "a_to_b_received": len(lb["recv"]), "b_to_a_sent": len(lb["sent"]),
            "b_to_a_received": len(la["recv"]), "exact_in_order_both_ways": ab and ba}


def sync_summary(st):
    m = st["sync"]
    return {k: m.get(k) for k in ("warn", "suspend", "align", "align_fail_unprovable", "max_abs_e_ns", "last_e_ns",
                                  "u_ns", "ppm", "one_way_ns", "identity_ambiguous")}


def scenarios(p):
    """Single pair, sequential scenarios S1..S5. Steady-state acceptance: no suspension and the filtered phase error
    stays below the suspension bound (2 movements); warnings (>= 1 movement, corrected) are reported, not failures."""
    res = {}
    mv = 1e9 / 1542
    # S1 baseline: 2 ms each way, 0.2 ms jitter, B clock +60 ppm and offset
    p.relay({"delay_ns": 2e6, "jitter_ns": 2e5}, {"delay_ns": 2e6, "jitter_ns": 2e5}, seed=11)
    hs, t_hs = p.establish()
    al, t_al = p.aligned()
    d1 = data_exact(p, 6)
    rk1 = p.A("rekey")["ok"]
    rk_ok, _ = wait(lambda: p.A("status")["epoch"] == 1 and p.B("status")["epoch"] == 1, 20)
    d2 = data_exact(p, 6)
    a, b = p.A("status"), p.B("status")
    kstamp = a["rx_stamp_fallback"] == 0 and b["rx_stamp_fallback"] == 0  # every arrival carried a kernel timestamp
    s1 = bool(hs and al and kstamp and d1["exact_in_order_both_ways"] and rk1 and rk_ok and d2["exact_in_order_both_ways"]
              and a["sync"]["suspend"] == 0 and b["sync"]["suspend"] == 0 and a["ident_conflict"] == 0
              and b["ident_conflict"] == 0 and a["link_id"] == b["link_id"] and a["o6_bind"] == b["o6_bind"]
              and a["protocol_version"] == 4 and max(a["sync"]["max_abs_e_ns"], b["sync"]["max_abs_e_ns"]) < 2 * mv)
    res["S1_baseline"] = {"result": "PASS" if s1 else "FAIL", "handshake_s": round(t_hs, 3),
                          "alignment_s": round(t_al, 3), "data_before_rekey": d1, "rekey_ok": bool(rk_ok),
                          "data_after_rekey": d2, "sync_A": sync_summary(a), "sync_B": sync_summary(b),
                          "ident_conflict": [a["ident_conflict"], b["ident_conflict"]],
                          "kernel_rx_timestamps_all": kstamp,
                          "late_boundary_ms_max": [a["late_boundary_ms_max"], b["late_boundary_ms_max"]],
                          "link_id_unified": a["link_id"] == b["link_id"], "binding_equal": a["o6_bind"] == b["o6_bind"]}
    # S2 delay longer than a revolution (35 ms each way), 0.5 ms jitter, 0.1 ms asymmetry
    p.relay({"delay_ns": 35.1e6, "jitter_ns": 5e5}, {"delay_ns": 35.0e6, "jitter_ns": 5e5}, seed=12)
    hs, t_hs = p.establish(30)
    al, t_al = p.aligned(30)
    d = data_exact(p, 8)
    a, b = p.A("status"), p.B("status")
    s2 = bool(hs and al and d["exact_in_order_both_ways"] and a["sync"]["suspend"] == 0 and b["sync"]["suspend"] == 0
              and max(a["sync"]["max_abs_e_ns"], b["sync"]["max_abs_e_ns"]) < 2 * mv)
    res["S2_delay_beyond_revolution"] = {"result": "PASS" if s2 else "FAIL", "handshake_s": round(t_hs, 3),
                                         "alignment_s": round(t_al, 3), "data": d, "sync_A": sync_summary(a),
                                         "sync_B": sync_summary(b)}
    # S3 clock faults on B: +0.8 ms step (1.23 movements; |e| + u provably under 2 movements, B-W1-01) -> warn/correct;
    # +3.0 ms -> suspend, realign
    p.relay({"delay_ns": 2e6, "jitter_ns": 2e5}, {"delay_ns": 2e6, "jitter_ns": 2e5}, seed=13)
    hs, _ = p.establish()
    al, _ = p.aligned()
    p.both("clear_data")
    p.both("data", on=True)
    time.sleep(3)
    w0 = p.A("status")["sync"]["warn"] + p.B("status")["sync"]["warn"]
    p.B("step_clock", ns=0.8e6)
    time.sleep(4)
    a, b = p.A("status"), p.B("status")
    warned = a["sync"]["warn"] + b["sync"]["warn"] > w0 and a["sync"]["suspend"] == 0 and b["sync"]["suspend"] == 0
    t_step = time.monotonic()
    p.B("step_clock", ns=3.0e6)
    sus, t_sus = wait(lambda: p.A("status")["sync"]["suspend"] >= 1 and p.B("status")["sync"]["suspend"] >= 1, 15, 0.02)
    rec, t_rec = wait(lambda: (lambda a, b: a["open"] and b["open"] and a["sync"]["align"] >= 2
                               and b["sync"]["align"] >= 2)(p.A("status"), p.B("status")), 30, 0.02)
    time.sleep(3)
    p.both("data", on=False)
    time.sleep(1)
    la, lb = p.A("data_log"), p.B("data_log")
    a, b = p.A("status"), p.B("status")
    # B-W1-02: data in flight across the suspension may be withheld (no proven identity). Acceptance: what was
    # delivered is in order, never duplicated or fabricated, and every item not delivered is a counted withholding
    wa, wb = sum(a["app_withheld"].values()), sum(b["app_withheld"].values())
    exact = in_order_subset(la["sent"], lb["recv"]) and in_order_subset(lb["sent"], la["recv"]) \
        and len(la["sent"]) - len(lb["recv"]) == wb and len(lb["sent"]) - len(la["recv"]) == wa
    s3 = bool(hs and al and warned and sus and rec and exact)
    res["S3_drift_faults"] = {"result": "PASS" if s3 else "FAIL", "step_0_8ms_warned_no_suspend": bool(warned),
                              "three_ms_step_suspended_both": bool(sus), "suspension_latency_s": round(t_sus, 3),
                              "recovered": bool(rec), "recovery_time_s": round(t_rec, 3),
                              "data_exact_through_suspension": exact,
                              "app_withheld": {"A": a["app_withheld"], "B": b["app_withheld"]}, "sync_A": sync_summary(a),
                              "sync_B": sync_summary(b), "events_B": b["sync"]["events"][-8:],
                              "elapsed_since_step_s": round(time.monotonic() - t_step, 1)}
    # S4 unprovable bound: a stated asymmetry bound of 4 ms -> alignment must fail closed, data never opens
    p.both("set_asym", ns=4e6)
    hs, _ = p.establish()
    time.sleep(6)
    a, b = p.A("status"), p.B("status")
    s4 = bool(hs and not a["aligned"] and not b["aligned"] and not a["open"] and not b["open"]
              and b["sync"]["align_fail_unprovable"] + a["sync"]["align_fail_unprovable"] >= 1)
    res["S4_unprovable_bound_fails_closed"] = {"result": "PASS" if s4 else "FAIL", "aligned": [a["aligned"], b["aligned"]],
                                               "align_fail_unprovable": [a["sync"]["align_fail_unprovable"],
                                                                         b["sync"]["align_fail_unprovable"]],
                                               "u_ns": [a["sync"]["u_ns"], b["sync"]["u_ns"]]}
    p.both("set_asym", ns=2e5)
    # S5 O-6 across processes: block idle -> next rekey ends the session; new session refused; K3 lift restores it;
    #    block published between rekey messages ends the session; second lift restores it again.
    hs, _ = p.establish()
    al, _ = p.aligned()
    p.addition(blocked=[p.link_id])
    p.reload()
    p.A("rekey")
    ended, _ = wait(lambda: p.A("status")["state"] == "TERMINATED", 10)
    a = p.A("status")
    refused = p.A("start")
    idle_ok = bool(hs and al and ended and "O-6" in (a["reason"] or "") and not refused.get("ok", True))
    p.lift(os.urandom(48))
    p.reload()
    hs2, _ = p.establish()
    al2, _ = p.aligned()
    d = data_exact(p, 4)
    lifted_ok = bool(hs2 and al2 and d["exact_in_order_both_ways"] and p.A("status")["lifts"] >= 1)
    p.A("rekey")
    time.sleep(0.15)  # rekey messages in flight
    p.addition(blocked=[p.link_id])
    p.reload()
    ended2, _ = wait(lambda: (lambda a, b: a["state"] == "TERMINATED" or b["state"] == "TERMINATED")(
        p.A("status"), p.B("status")), 20)
    a, b = p.A("status"), p.B("status")
    during_ok = bool(ended2 and any("O-6" in (s["reason"] or "") for s in (a, b)))
    p.lift(os.urandom(48))
    p.reload()
    hs3, _ = p.establish()
    s5 = idle_ok and lifted_ok and during_ok and bool(hs3)
    res["S5_o6_block_and_lift"] = {"result": "PASS" if s5 else "FAIL", "idle_block_ends_session_at_rekey": idle_ok,
                                   "lift_restores_same_link_and_data": lifted_ok, "data_after_lift": d,
                                   "block_during_rekey_ends_session": during_ok,
                                   "reasons": [a["reason"], b["reason"]], "second_lift_restores": bool(hs3)}
    return res


def in_order_subset(sent, recv):
    """recv is sent with some items left out: same order, no duplicates, nothing that was not sent."""
    it = iter(sent)
    return len(set(recv)) == len(recv) and all(any(x == y for y in it) for x in recv)


def loss_level(p, loss, trials, out):
    """R-19 bars on the real sockets: handshake and first-attempt rekey under per-envelope loss."""
    p.relay({"delay_ns": 2e6, "jitter_ns": 2e5, "loss": loss}, {"delay_ns": 2e6, "jitter_ns": 2e5, "loss": loss},
            seed=int(loss * 1000) + 7)
    hs_ok = rk_ok = 0
    hs_t, rk_t = [], []
    for k in range(trials):
        ok, t = p.establish(16)
        if not ok:
            continue
        hs_ok += 1
        hs_t.append(t)
        p.A("rekey")
        ok, t = wait(lambda: (lambda a, b: (a["epoch"] == 1 and b["epoch"] == 1 and not a["drain"] and not b["drain"]
                                            and a["rk_fails"] == 0 and b["rk_fails"] == 0)
                              or a["state"] == "TERMINATED" or b["state"] == "TERMINATED"
                              or (a["rk_fails"] or 0) > 0 or (b["rk_fails"] or 0) > 0)(p.A("status"), p.B("status")),
                     46, 0.05)
        a, b = p.A("status"), p.B("status")
        if ok and a["epoch"] == 1 and b["epoch"] == 1 and a["state"] == "ADMITTED" and b["state"] == "ADMITTED" \
                and a["rk_fails"] == 0 and b["rk_fails"] == 0:
            rk_ok += 1
            rk_t.append(t)
    hs_rate = hs_ok / trials
    rk_rate = rk_ok / hs_ok if hs_ok else 0.0
    out["%g%%_envelope_loss" % (loss * 100)] = {
        "trials": trials, "handshake_success": hs_rate, "rekey_first_attempt_success": rk_rate,
        "handshake_s_max": round(max(hs_t), 3) if hs_t else None, "rekey_s_max": round(max(rk_t), 3) if rk_t else None,
        "meets_99_9": hs_rate >= 0.999 and rk_rate >= 0.999}


def kats(a, lib, tag, out_dir):
    env = dict(os.environ, ZPQC_VAULT_LIB=lib)
    res = {}
    for tool, arg, fn in (("acvp_kat.py", os.path.join(a.vectors, "acvp"), "acvp_%s.json" % tag),
                          ("wycheproof_kat.py", os.path.join(a.vectors, "wycheproof"), "wycheproof_%s.json" % tag)):
        r = subprocess.run([sys.executable, "-I", "-B", os.path.join(a.pqc, "tools", tool), arg,
                            os.path.join(out_dir, fn)], env=env, capture_output=True, text=True, timeout=1800)
        j = json.load(open(os.path.join(out_dir, fn))) if os.path.exists(os.path.join(out_dir, fn)) else {}
        if tool == "acvp_kat.py":  # ACVP reports per standard
            ok = j.get("vectors_integrity") == "PASS" and j.get("result_fips203") == "PASS" \
                and j.get("result_fips204") == "PASS"
            res[tool] = {"rc": r.returncode, "result": "PASS" if ok else "FAIL",
                         "summary": {"fips203": j.get("summary_fips203"), "fips204": j.get("summary_fips204")}}
        else:
            res[tool] = {"rc": r.returncode, "result": j.get("result"), "summary": j.get("summary")}
    return res


def main():
    ap = argparse.ArgumentParser()
    for k in ("pqc", "gtx", "vectors", "out", "lib-a", "lib-b", "te-a", "te-b"):
        ap.add_argument("--" + k, required=True)
    ap.add_argument("--trials", type=int, default=200)
    ap.add_argument("--base-port", type=int, default=47100)
    a = ap.parse_args()
    a.out = os.path.abspath(a.out)
    os.makedirs(a.out, exist_ok=True)
    os.environ["ZPQC_VAULT_LIB"] = a.te_a  # the orchestrator signs with the deterministic TEST root
    sys.path.insert(0, a.pqc)
    sys.path.insert(0, os.path.join(a.pqc, "tests"))
    import testpki
    from zpqc import crypto, custody as O
    rep = {"test": "W1 wire test: two node processes, real UDP sockets, one Codespace",
           "boundary": "process isolation and real sockets with independently scheduled clocks and injected ppm/steps;"
                       " not independent hardware clocks (W2 repeats qualification on two machines)",
           "assumption_asymmetry_bound_ns": 2e5, "thresholds": {"warn_movements": 1, "suspend_movements": 2}}
    pairs = []
    try:
        p0 = Pair(0, a, testpki, O, crypto, a.base_port)
        pairs.append(p0)
        rep["scenarios"] = scenarios(p0)
        p0.stop()
        losses = (0.0, 0.01, 0.05, 0.10, 0.20)
        lp = [Pair(i + 1, a, testpki, O, crypto, a.base_port) for i in range(len(losses))]
        pairs += lp
        rows, th, errs = {}, [], {}

        def guarded(p, q):
            try:
                loss_level(p, q, a.trials, rows)
            except Exception as ex:  # a level that cannot finish is a FAIL, never a missing row
                errs["%g%%_envelope_loss" % (q * 100)] = "%s: %s" % (type(ex).__name__, ex)
        for p, q in zip(lp, losses):
            t = threading.Thread(target=guarded, args=(p, q))
            t.start()
            th.append(t)
        for t in th:
            t.join()
        want = {"%g%%_envelope_loss" % (q * 100) for q in losses}
        complete = set(rows) == want and not errs  # every level must report; a missing level is a FAIL
        rep["loss_recovery"] = {"result": "PASS" if complete and all(r["meets_99_9"] for r in rows.values())
                                else "FAIL", "levels_expected": len(want), "levels_reported": len(rows),
                                "errors": errs,
                                "acceptance": "Human Gate threshold >= 99.9% handshake and first-attempt rekey",
                                "rows": dict(sorted(rows.items(), key=lambda kv: float(kv[0].split("%")[0])))}
    finally:
        for p in pairs:
            p.stop()
    rep["kats"] = {"node_A_build": kats(a, a.te_a, "A", a.out), "node_B_build": kats(a, a.te_b, "B", a.out)}
    kok = all(v["result"] == "PASS" for n in rep["kats"].values() for v in n.values())
    rep["kats"]["result"] = "PASS" if kok else "FAIL"
    items = [v["result"] for v in rep.get("scenarios", {}).values()] + [rep.get("loss_recovery", {}).get("result"),
                                                                         rep["kats"]["result"]]
    rep["result"] = "PASS" if items and all(x == "PASS" for x in items) else "FAIL"
    json.dump(rep, open(os.path.join(a.out, "w1_report.json"), "w"), indent=2)
    print(json.dumps({"W1": rep["result"], **{k: v["result"] for k, v in rep.get("scenarios", {}).items()},
                      "loss_recovery": rep.get("loss_recovery", {}).get("result"), "kats": rep["kats"]["result"]}))
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
