#!/usr/bin/env python3
"""DEV-1 tests: frozen PQC R8 enforces A1.5 scope narrowing by termination and a new handshake.

A1.5 describes narrowing as an authorization refresh record (0x04) followed by a rekey. R8 implements the same
control by a different mechanism: a 0x04 record terminates the session (zpqc/session.py, REC_AUTH_REFRESH), and the
narrower scope takes effect through a new handshake with fresh Bouncer admission. Widening is never in-session.
R8's own suite has no test that sends a 0x04 record; these tests exercise that path on the frozen code.
observations() records how the sending side ends (measured facts, not pass/fail checks).

Run by kit/qualification/run_dev1_auth_refresh.py, never directly against the live checkout:

    python3 -I -B test_dev1_auth_refresh.py <verified_pqc_r8_copy> <results.json>

ZPQC_VAULT_LIB must name the test-export vault built from that copy (as R8's own unit tests use).
"""
import json
import os
import sys
import unittest

R8 = os.path.realpath(sys.argv[1]) if __name__ == "__main__" and len(sys.argv) > 2 else os.environ.get("ZPQC_R8_ROOT", "")
sys.path[:0] = [os.path.join(R8, "tests"), R8]

from helpers import Pair, C, S, sim  # noqa: E402  (R8's own test harness, from the verified copy)


def refresh(p, auth_ref):
    """Send one authorization refresh record (0x04) from I to R inside the established session."""
    p.I.rec_q.append((C.REC_AUTH_REFRESH, auth_ref))
    p.run(3)


def reconnect(old, auth_ref, ops, seed=7):
    """New I/R endpoints with the SAME identities, trust stores, gate-issued link, INK, clock and Bouncer as `old`."""
    I = S.Endpoint("I", "I", old.skI, old.pkI, old.ink, old.bouncer, old.clock, peer_kid=old.kR, auth_ref=auth_ref,
                   ops=ops, custody=old.tsI, link_id=old.link_id)
    R = S.Endpoint("R", "R", old.skR, old.pkR, old.ink, old.bouncer, old.clock, custody=old.tsR)
    L = sim.Link(I, R, old.clock, seed=seed)
    I.start(list(ops))
    L.run(until=lambda: I.state in ("ADMITTED", "TERMINATED") and R.state in ("ADMITTED", "TERMINATED", "PRE"),
          limit=20000)
    L.run(n=4)
    return I, R, L


def live_secrets(ep):
    return [x for ek in ep.epoch_keys.values()
            for x in (ek.key_i2r, ek.key_r2i, ek.pfx_i2r, ek.pfx_r2i, ek.rekey_secret)]


def after(events, name):
    idx = [i for i, e in enumerate(events) if e[1] == name]
    return events[idx[0] + 1:] if idx else []


class Dev1(unittest.TestCase):
    def test_T_DEV1_01_refresh_record_terminates_receiver(self):
        """A 0x04 record ends the session at R and zeroizes its keys; no partial state survives."""
        p = Pair(ops=(1, 2))
        self.assertTrue(p.establish())
        p.I.send_app(1, b"before")
        p.run(3)
        self.assertEqual([d for _, d in p.R.delivered][-1:], [b"\x01before"], "session must carry data before 0x04")
        p.bouncer.grant(b"auth-ref-narrow", p.kI, (1,), 1e9)
        held = live_secrets(p.R)
        self.assertTrue(held and all(x.alive for x in held), "R holds live traffic secrets before 0x04")
        refresh(p, b"auth-ref-narrow")
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertEqual([x for x in held if x.alive], [], "every traffic secret R held is zeroized in the vault")
        self.assertIn("auth refresh", p.R.reason)
        self.assertEqual(p.R.epoch_keys, {})
        self.assertIsNone(p.R.send)
        self.assertEqual(p.R.recv, {})

    def test_T_DEV1_02_no_data_accepted_after_refresh(self):
        """After the 0x04 termination R delivers nothing more, under either scope."""
        p = Pair(ops=(1, 2))
        self.assertTrue(p.establish())
        refresh(p, b"auth-ref-1")
        self.assertEqual(p.R.state, "TERMINATED")
        base = len(p.R.delivered)
        if p.I.state == "ADMITTED":
            p.I.send_app(1, b"after")
            p.I.send_app(2, b"after")
        p.run(20)
        self.assertEqual(len(p.R.delivered), base)

    def test_T_DEV1_03_no_rekey_binds_the_refresh(self):
        """R8 does not rekey on 0x04 (the A1.5 mechanism it replaces): no rekey event at R after the record."""
        p = Pair(ops=(1, 2))
        self.assertTrue(p.establish())
        refresh(p, b"auth-ref-1")
        tail = after(p.R.events, "terminate")
        self.assertEqual([e[1] for e in tail if e[1].startswith(("rekey", "rk"))], [])
        self.assertIsNone(p.R.rk)

    def test_T_DEV1_04_refresh_cannot_widen(self):
        """A 0x04 naming a broader Bouncer grant also terminates; R's admitted scope never grows in-session."""
        p = Pair(ops=(1,))
        self.assertTrue(p.establish())
        self.assertEqual(p.R.ops, {1})
        p.bouncer.grant(b"auth-ref-wide", p.kI, (1, 2, 3), 1e9)
        refresh(p, b"auth-ref-wide")
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertEqual(p.R.ops, {1})

    def test_T_DEV1_05_malformed_refresh_terminates(self):
        """An empty 0x04 record terminates the same way (no parsing path to accept it)."""
        p = Pair(ops=(1, 2))
        self.assertTrue(p.establish())
        refresh(p, b"")
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertIn("auth refresh", p.R.reason)

    def test_T_DEV1_06_in_session_widening_refused(self):
        """Widening is never in-session: the sender refuses an op outside scope, and R terminates if one arrives."""
        p = Pair(ops=(1,))
        self.assertTrue(p.establish())
        with self.assertRaises(PermissionError):
            p.I.send_app(2, b"x")
        p.I.app_q.append(bytes([2]) + b"x")  # bypass the sender check
        p.run(3)
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertIn("out-of-scope", p.R.reason)

    def test_T_DEV1_07_narrowing_takes_effect_by_new_handshake(self):
        """The replacement mechanism, on the same peers, link and Bouncer: after the 0x04 termination the old grant
        is revoked and a narrower one issued; a new handshake under it is admitted with the narrower scope, carries
        in-scope data, and terminates on a now out-of-scope op."""
        old = Pair(ops=(1, 2))
        self.assertTrue(old.establish())
        refresh(old, old.auth)
        self.assertEqual(old.R.state, "TERMINATED")
        old.bouncer.revoke(old.auth)
        old.bouncer.grant(b"auth-ref-narrow", old.kI, (1,), 1e9)
        I, R, L = reconnect(old, b"auth-ref-narrow", (1,))
        self.assertEqual((I.state, R.state), ("ADMITTED", "ADMITTED"), "fresh handshake, fresh Bouncer admission")
        self.assertEqual(R.ops, {1})
        I.send_app(1, b"ok")
        L.run(n=3)
        self.assertIn(b"\x01ok", [d for _, d in R.delivered])
        I.app_q.append(bytes([2]) + b"x")
        L.run(n=3)
        self.assertEqual(R.state, "TERMINATED")
        self.assertIn("out-of-scope", R.reason)

    def test_T_DEV1_08_new_handshake_checks_the_grant(self):
        """Fresh admission is a real Bouncer check: the same peers asking for the OLD wider scope under the narrower
        grant are refused (Bouncer DENY), and so is the revoked old grant."""
        old = Pair(ops=(1, 2))
        self.assertTrue(old.establish())
        refresh(old, old.auth)
        old.bouncer.revoke(old.auth)
        old.bouncer.grant(b"auth-ref-narrow", old.kI, (1,), 1e9)
        I, R, L = reconnect(old, b"auth-ref-narrow", (1, 2), seed=8)
        self.assertNotEqual(R.state, "ADMITTED")
        self.assertNotEqual(I.state, "ADMITTED")
        self.assertTrue(any("Bouncer DENY" in str(e[2]) for e in R.events), "R refused at Bouncer admission")
        I2, R2, L2 = reconnect(old, old.auth, (1,), seed=9)
        self.assertNotEqual(R2.state, "ADMITTED")
        self.assertTrue(any("Bouncer DENY" in str(e[2]) for e in R2.events), "revoked grant refused")

    def test_T_DEV1_09_sender_ended_by_revoking_the_old_grant(self):
        """R terminates on 0x04 without telling I (see observations). Revoking the old grant at the Bouncer ends I
        through its own revocation poll within the A1.5 target T <= 1.1 s."""
        p = Pair(ops=(1, 2))
        self.assertTrue(p.establish())
        refresh(p, p.auth)
        self.assertEqual(p.R.state, "TERMINATED")
        t0 = p.clock.now()
        p.bouncer.revoke(p.auth)
        p.run_until(lambda: p.I.state == "TERMINATED", limit=2000)
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("REVOKED", p.I.reason)
        self.assertLessEqual(p.I.metrics["terminated_at"] - t0, 1.1)


def observations():
    """Measured facts about the sending side (recorded, not pass/fail checks)."""
    p = Pair(ops=(1, 2))
    p.establish()
    refresh(p, p.auth)
    obs = {"receiver_state": p.R.state, "receiver_reason": p.R.reason,
           "sender_state_when_receiver_terminated": p.I.state}
    t0 = p.clock.now()
    p.run_until(lambda: p.I.state == "TERMINATED", limit=int(5000 / C.SLOT_SECONDS))
    obs["sender_received_close_record"] = p.I.reason == "peer close"
    obs["sender_end_without_revocation"] = {"state": p.I.state, "reason": p.I.reason,
                                            "seconds_after_receiver": round((p.I.metrics.get("terminated_at")
                                                                             or p.clock.now()) - t0, 1)}
    q = Pair(ops=(1, 2))
    q.establish()
    refresh(q, q.auth)
    t1 = q.clock.now()
    q.bouncer.revoke(q.auth)
    q.run_until(lambda: q.I.state == "TERMINATED", limit=2000)
    obs["sender_end_after_old_grant_revoked"] = {"state": q.I.state, "reason": q.I.reason,
                                                 "seconds_after_revocation": round((q.I.metrics.get("terminated_at")
                                                                                    or q.clock.now()) - t1, 3)}
    return obs

def main():
    if len(sys.argv) != 3:
        print(__doc__)
        return 64
    results = []

    class R(unittest.TextTestResult):
        def addSuccess(self, t):
            super().addSuccess(t)
            results.append({"test": t.id().split(".")[-1], "result": "PASS", "detail": ""})

        def addFailure(self, t, err):
            super().addFailure(t, err)
            results.append({"test": t.id().split(".")[-1], "result": "FAIL", "detail": str(err[1])[:300]})

        def addError(self, t, err):
            super().addError(t, err)
            results.append({"test": t.id().split(".")[-1], "result": "FAIL", "detail": repr(err[1])[:300]})

    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Dev1)
    unittest.TextTestRunner(resultclass=R, verbosity=2, stream=sys.stdout).run(suite)
    try:
        obs = observations()
    except Exception as exc:  # observations never change the test result
        obs = {"error": repr(exc)[:300]}
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump({"tests": results, "observations": obs, "total": len(results),
                   "passed": sum(1 for r in results if r["result"] == "PASS")}, f, indent=1)
    return 0 if results and all(r["result"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
