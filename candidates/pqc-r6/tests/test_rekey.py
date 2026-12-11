import unittest

from helpers import Pair, crypto, C, S  # noqa
from zpqc import genesis


def is_ctl(env):
    return genesis.unpack(env)[1][0] == C.CTL_TYPE


def payload_phase(env):
    return genesis.unpack(env)[1][0] >> 7


class Rekey(unittest.TestCase):
    def test_T_RK_01_basic_rekey_data_continuity(self):
        p = Pair()
        p.establish()
        p.I.start_rekey()
        for i in range(100):
            p.I.send_app(1, i.to_bytes(2, "big"))
            p.R.send_app(2, i.to_bytes(2, "big"))
        p.run(300)
        self.assertEqual((p.I.send.epoch, p.R.send.epoch), (1, 1))
        self.assertEqual(sorted(int.from_bytes(d[1][1:], "big") for d in p.R.delivered), list(range(100)))
        self.assertEqual(sorted(int.from_bytes(d[1][1:], "big") for d in p.I.delivered), list(range(100)))
        self.assertEqual(getattr(p.R, "fail_total", 0) + getattr(p.I, "fail_total", 0), 0)

    def test_T_RK_02_repeated_rekeys_alternate_phase(self):
        p = Pair()
        p.establish()
        for e in range(1, 6):
            starter = p.I if e % 2 else p.R  # either side may initiate
            self.assertTrue(starter.start_rekey())
            p.run(200)
            self.assertEqual((p.I.send.epoch, p.R.send.epoch), (e, e))
            self.assertEqual(sorted(p.I.recv), [0, 1])
            self.assertNotIn(e - 1, p.I.epoch_keys)  # drained
        self.assertEqual(p.I.state, "ADMITTED")

    def test_T_RK_03_time_trigger(self):
        p = Pair()
        p.establish()
        p.clock.slot += int(C.REKEY_TRIGGER_SECONDS / C.SLOT_SECONDS) + 1
        p.run(200)
        self.assertEqual((p.I.send.epoch, p.R.send.epoch), (1, 1))

    def test_T_RK_05_old_epoch_keys_zeroized_after_drain(self):
        p = Pair()
        p.establish()
        ek0_I, ek0_R = p.I.epoch_keys[0], p.R.epoch_keys[0]
        p.I.start_rekey()
        p.run(200)
        for ek in (ek0_I, ek0_R):
            self.assertFalse(ek.key_i2r.alive or ek.key_r2i.alive or ek.pfx_i2r.alive or ek.rekey_secret.alive)

    def test_T_RK_06_delayed_rk2_abandon_D1(self):
        p = Pair()
        p.establish()
        state = {"block": False}

        def drop(index, env):
            return state["block"]
        p.L.ba.drop_fn = drop
        p.I.start_rekey()
        state["block"] = True
        p.run(int(16.5 / C.SLOT_SECONDS))
        state["block"] = False
        p.run(int(17 / C.SLOT_SECONDS))
        ev = [e[1] for e in p.I.events]
        self.assertIn("rk_abandon", ev)
        # R (B) also abandoned on RK3 timeout (D2); both remain in epoch 0 or the session fails closed
        self.assertTrue(p.I.state == "TERMINATED" or p.I.send.epoch == 0)
        if p.I.state == "ADMITTED":
            self.assertEqual(p.R.send.epoch, 0)

    def test_T_RK_07_late_rk3_after_abandon_D4(self):
        p = Pair()
        p.establish()
        st = {"delay": False}

        def delay(index, env):
            return int(16 / C.SLOT_SECONDS) if st["delay"] else 0
        p.L.ab.delay_fn = delay
        p.I.start_rekey()
        p.run_until(lambda: p.I.rk is not None and p.I.rk.get("stage") == "WAIT_B_E", limit=500)
        st["delay"] = True  # RK3 fragments now delayed 16 s
        p.run(int(20 / C.SLOT_SECONDS))
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertIn(p.R.reason, ("rekey failure: RK3 after abandon (D4)",))
        self.assertEqual(p.I.state, "TERMINATED")

    def test_T_RK_08_no_epoch_e_from_B_D3_D8(self):
        p = Pair()
        p.establish()
        st = {"block": False}
        p.L.ba.drop_fn = lambda i, e: st["block"] and payload_phase(e) == 1
        p.L.ab.drop_fn = lambda i, e: st["block"] and payload_phase(e) == 1
        p.I.start_rekey()
        st["block"] = True
        p.run(int(20 / C.SLOT_SECONDS))
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("(D3)", p.I.reason)
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertIn("RB4", p.R.reason)

    def test_T_RK_09_simultaneous_rekey_tie(self):
        p = Pair()
        p.establish()
        self.assertTrue(p.I.start_rekey())
        self.assertTrue(p.R.start_rekey())
        p.run(300)
        self.assertEqual((p.I.state, p.R.state), ("ADMITTED", "ADMITTED"))
        self.assertEqual((p.I.send.epoch, p.R.send.epoch), (1, 1))
        winner = p.I if p.I.kid < p.R.kid else p.R
        self.assertIn("RK1_tie_won", [e[1] for e in winner.events])

    def test_T_RK_10_T_RK_11_epoch_boundary_reorder_and_stragglers(self):
        for seed in range(1, 6):
            p = Pair(max_delay=20, seed=seed)
            self.assertTrue(p.establish(limit=5000))
            sent = 0
            for e in range(1, 4):
                for i in range(120):
                    p.I.send_app(1, sent.to_bytes(3, "big"))
                    sent += 1
                (p.I if e % 2 else p.R).start_rekey()
                p.run(300)
            p.run(200)
            got = sorted(int.from_bytes(d[1][1:], "big") for d in p.R.delivered)
            self.assertEqual(got, list(range(sent)), "seed %d" % seed)
            self.assertEqual((p.I.send.epoch, p.R.send.epoch), (3, 3))
            # no envelope was ever sent under a key the receiver lacked
            self.assertEqual(getattr(p.R, "fail_total", 0), 0)
            self.assertEqual(getattr(p.I, "fail_total", 0), 0)

    def test_T_RK_12_rk1_held_until_drain_T6(self):
        p = Pair()
        p.establish()
        p.I.start_rekey()
        p.run_until(lambda: p.I.drain is not None, limit=500)
        # R starts e+1 immediately after its own drain? It may not until T5; force I's peer to send RK1 now
        self.assertFalse(p.I.start_rekey())  # I is draining: may not start (T6)
        p.run_until(lambda: p.R.drain is not None, limit=200)
        p.R._finish_drain()  # R completes its drain early; R may now start e+1
        self.assertIsNotNone(p.I.drain)  # I is still draining
        self.assertTrue(p.R.start_rekey())
        p.run_until(lambda: p.I.rk_held is not None or p.I.drain is None, limit=400)
        self.assertIn("RK1_held", [e[1] for e in p.I.events])
        p.run(300)
        self.assertEqual((p.I.send.epoch, p.R.send.epoch), (2, 2))
        self.assertEqual((p.I.state, p.R.state), ("ADMITTED", "ADMITTED"))


if __name__ == "__main__":
    unittest.main()
