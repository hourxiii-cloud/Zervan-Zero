#!/usr/bin/env python3
"""DEV-1 tests: frozen PQC R8 enforces A1.5 scope narrowing by termination and a new handshake.

A1.5 describes narrowing as an authorization refresh record (0x04) followed by a rekey. R8 implements the same
control by a different mechanism: a 0x04 record terminates the session (zpqc/session.py, REC_AUTH_REFRESH), and the
narrower scope takes effect through a new handshake with fresh Bouncer admission. Widening is never in-session.
R8's own suite has no test that sends a 0x04 record; these tests exercise that path on the frozen code.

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

from helpers import Pair, C, S  # noqa: E402  (R8's own test harness, from the verified copy)


def refresh(p, auth_ref):
    """Send one authorization refresh record (0x04) from I to R inside the established session."""
    p.I.rec_q.append((C.REC_AUTH_REFRESH, auth_ref))
    p.run(3)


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
        refresh(p, b"auth-ref-narrow")
        self.assertEqual(p.R.state, "TERMINATED")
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
        """The replacement mechanism: after the 0x04 termination, a new handshake under the narrower grant is
        admitted with the narrower scope, carries in-scope data, and terminates on a now out-of-scope op."""
        old = Pair(ops=(1, 2))
        self.assertTrue(old.establish())
        refresh(old, b"auth-ref-1")
        self.assertEqual(old.R.state, "TERMINATED")
        new = Pair(ops=(1,), grant_ops=(1,), seed=2)
        self.assertTrue(new.establish(), "fresh handshake with fresh Bouncer admission")
        self.assertEqual(new.R.ops, {1})
        new.I.send_app(1, b"ok")
        new.run(3)
        self.assertIn(b"\x01ok", [d for _, d in new.R.delivered])
        new.I.app_q.append(bytes([2]) + b"x")
        new.run(3)
        self.assertEqual(new.R.state, "TERMINATED")
        self.assertIn("out-of-scope", new.R.reason)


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
    with open(sys.argv[2], "w", encoding="utf-8") as f:
        json.dump({"tests": results, "total": len(results),
                   "passed": sum(1 for r in results if r["result"] == "PASS")}, f, indent=1)
    return 0 if results and all(r["result"] == "PASS" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
