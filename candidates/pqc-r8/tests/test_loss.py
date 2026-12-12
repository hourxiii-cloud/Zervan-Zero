import unittest

from helpers import Pair, crypto, C, S  # noqa
from zpqc import genesis, handshake as H
from zpqc.enc import u8, u16, u32


def ok(p):
    return p.I.state == "ADMITTED" and p.R.state == "ADMITTED"


class Loss(unittest.TestCase):
    def test_T_LOSS_01_handshake_under_loss(self):
        for loss in (0.05, 0.10, 0.20):
            for seed in range(1, 26):
                p = Pair(loss=loss, seed=seed)
                p.run_until(lambda: p.I.state in ("ADMITTED", "TERMINATED"), limit=3000)
                self.assertEqual(p.I.state, "ADMITTED", "loss %s seed %d: %s" % (loss, seed, p.I.reason))
                p.run(60)
                self.assertTrue(ok(p), "loss %s seed %d" % (loss, seed))

    def test_T_LOSS_02_rekey_under_loss(self):
        for seed in range(1, 21):
            p = Pair(loss=0.10, seed=seed)
            p.run_until(lambda: ok(p), limit=3000)
            p.run(20)
            self.assertTrue(p.I.start_rekey())
            p.run_until(lambda: p.I.state == "TERMINATED" or p.R.state == "TERMINATED" or
                        (p.I.send.epoch == 1 and p.R.send.epoch == 1 and p.I.drain is None and p.R.drain is None),
                        limit=3000)
            self.assertEqual((p.I.send.epoch, p.R.send.epoch), (1, 1), "seed %d" % seed)
            self.assertEqual(p.I.rk_fails + p.R.rk_fails, 0)

    def test_T_LOSS_03_one_second_burst_each_stage(self):
        burst = int(1.0 / C.SLOT_SECONDS)
        for stage in ("M1", "M2", "M3", "RK1", "RK2", "RK3"):
            p = Pair(start=False)
            st = {"until": -1}
            drop = lambda i, e: p.clock.slot < st["until"]  # noqa
            p.L.ab.drop_fn = drop
            p.L.ba.drop_fn = drop

            def arm(slot, p=p, st=st, stage=stage):
                if st["until"] >= 0:
                    return
                car = p.I.ctl_car if stage in ("M1", "M3") else p.R.ctl_car if stage == "M2" else None
                if stage.startswith("RK"):
                    car = p.I.rk_car if stage in ("RK1", "RK3") else p.R.rk_car
                if car is not None and car.kind == stage and car.start is not None:
                    st["until"] = slot + burst
            p.L.hooks.append(arm)
            p.I.start(p.ops)
            p.run_until(lambda: ok(p), limit=3000)
            p.run(10)
            if stage.startswith("RK"):
                p.I.start_rekey()
                p.run_until(lambda: p.I.state != "ADMITTED" or (p.I.send.epoch == 1 and p.R.send.epoch == 1),
                            limit=3000)
                self.assertEqual((p.I.send.epoch, p.R.send.epoch), (1, 1), stage)
            self.assertTrue(st["until"] >= 0, "burst armed for %s" % stage)
            self.assertTrue(ok(p), stage)

    def test_T_LOSS_04_duplicates_and_conflicting_fragment(self):
        p = Pair(dup=0.3, seed=5)
        p.run_until(lambda: ok(p), limit=3000)
        self.assertGreater(p.R.reasm.discarded + p.I.reasm.discarded, 0)
        # forged first copy of M1 fragment 0 (same hs_id) reaches R before the genuine one
        q = Pair(start=False)
        q.I.start(q.ops)
        genuine = q.I.ctl_car.items[0]
        forged = bytearray(genuine)
        forged[40] ^= 0xFF
        q.R.receive(b"\x00" * 127, bytes(forged), b"\x00" * 4)
        q.run(600)
        self.assertNotEqual(q.R.state, "ADMITTED")
        self.assertEqual(q.I.state, "TERMINATED")
        self.assertGreater(q.R.reasm.conflicts + q.R.reasm.discarded, 0)
        self.assertIn("hs_abort", [e[1] for e in q.R.events])

    def test_T_LOSS_05_stale_and_future_rk_fragments_discarded(self):
        p = Pair()
        p.run_until(lambda: ok(p), limit=3000)
        p.I.start_rekey()
        p.run(300)
        self.assertEqual(p.I.send.epoch, 1)
        before = p.I.rk_reasm.discarded
        for ep in (1, 0, 9):
            p.I._on_rk_fragment(u8(C.RK1) + u32(ep) + u16(0) + u16(14) + b"x" * 345)
        self.assertEqual(p.I.rk_reasm.discarded, before + 3)
        self.assertEqual(p.I.state, "ADMITTED")

    def test_T_LOSS_06_cross_handshake_fragments_ignored(self):
        p = Pair()
        other = Pair(start=False, gate=p.gate)
        other.I.peer_kid = p.kR
        other.I.link_id, w = p.gate.link(other.kI, p.kR)  # R7: a certificate p.R has never seen
        other.tsI.accept_issue(w, p.gate.t0)
        other.I.start(other.ops)
        p.run_until(lambda: p.R.hs.get("stage") == "WAIT_M3", limit=500)
        for f in other.I.ctl_car.items:
            p.R.receive(b"\x00" * 127, f, b"\x00" * 4)
        p.run_until(lambda: ok(p), limit=3000)
        self.assertTrue(ok(p))
        self.assertGreater(p.R.reasm.discarded, 0)

    def test_T_LOSS_07_nonce_unique_with_carousel_repeats(self):
        p = Pair(loss=0.08, seed=11)
        p.run_until(lambda: ok(p), limit=3000)
        p.I.nonce_log, p.R.nonce_log = [], []
        for e in range(1, 4):
            for i in range(50):
                p.I.send_app(1, b"n")
            (p.I if e % 2 else p.R).start_rekey()
            p.run_until(lambda: p.I.send.epoch == e and p.R.send.epoch == e and p.I.drain is None and
                        p.R.drain is None, limit=5000)
        logs = p.I.nonce_log + p.R.nonce_log
        self.assertEqual(len(logs), len(set(logs)))
        self.assertGreater(len(logs), 300)

    def test_T_LOSS_08_control_leftovers_in_session(self):
        p = Pair()
        p.run_until(lambda: ok(p), limit=3000)
        frag = S.ctl_fragments(C.M3, b"\x01" * 8, b"z" * 400)[0]
        base, fails = p.R.ctl_dropped_in_session, p.R.fail_total  # real M3 carousel leftovers may already count
        for _ in range(100):
            p.R.receive(b"\x00" * 127, frag, b"\x00" * 4)
        self.assertEqual(p.R.ctl_dropped_in_session - base, 100)
        self.assertEqual(p.R.fail_total, fails)
        self.assertEqual(p.R.state, "ADMITTED")

    def test_T_LOSS_09_monotonic_deadlines(self):
        p = Pair(start=False)
        p.L.ab.drop_fn = lambda i, e: True  # nothing reaches R
        p.I.start(p.ops)
        p.run(3)
        car = p.I.ctl_car
        d0, hs0 = car.deadline, p.I.hs_deadline
        self.assertAlmostEqual(d0, car.start + C.T_MSG)
        self.assertAlmostEqual(hs0, car.start + C.T_HS)
        p.run(100)
        self.assertEqual((car.deadline, p.I.hs_deadline), (d0, hs0))  # repetition never extends
        p.run(int(6 / C.SLOT_SECONDS))
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("M1 carousel deadline", p.I.reason)

    def test_T_LOSS_10_hs_id_bound_H1(self):
        """A rewritten header hs_id on every fragment yields a message whose signed hs_id mismatches: abort."""
        p = Pair(start=False)
        p.I.start(p.ops)
        new = b"\x77" * 8
        p.I.ctl_car = S.Carousel("M1", [f[:2] + new + f[10:] for f in p.I.ctl_car.items], C.T_MSG)
        p.run(60)
        self.assertNotEqual(p.R.state, "ADMITTED")
        self.assertTrue(any("hs_id mismatch" in str(e[2]) for e in p.R.events))


if __name__ == "__main__":
    unittest.main()
