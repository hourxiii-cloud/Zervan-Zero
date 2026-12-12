import unittest

from helpers import Pair, crypto, C, S, secret_bytes  # noqa
from zpqc import genesis
from zpqc.authority import UNREACHABLE  # noqa
from zpqc.enc import u32


class Envelope(unittest.TestCase):
    def test_T_ENV_01_profile_e_layout(self):
        self.assertEqual(C.WIRE_SEQ + C.CIPHERTEXT_E + C.TAG, C.PAYLOAD)
        self.assertEqual((C.CIPHERTEXT_E, C.USABLE_E, C.FRAG_CHUNK_IN, C.CTL_CHUNK), (357, 354, 345, 365))
        self.assertEqual(C.PAYLOAD + C.IDENTITY + C.TURNOVER, C.ENVELOPE)
        p = Pair()
        p.establish()
        pl = p.R._seal(C.REC_DATA, b"\x01", b"\x00" * 127, b"\x00" * 4)
        self.assertEqual(len(pl), 381)
        self.assertFalse(C.PROFILE_I_ENABLED)
        with self.assertRaises(ValueError):
            S.Endpoint("x", "I", p.skI, p.pkI, p.ink, p.bouncer, p.clock, profile="I", custody=p.tsI,
                       link_id=p.link_id)

    def test_T_ENV_03_record_size_limits(self):
        p = Pair()
        p.establish()
        p.I.send_app(1, b"z" * 353)  # 1 B op + 353 = 354 usable
        with self.assertRaises(ValueError):
            p.I.send_app(1, b"z" * 354)
        p.run(5)
        self.assertEqual(len(p.R.delivered[-1][1]), 354)

    def test_T_ENV_04_replay_reorder_duplicate(self):
        p = Pair(max_delay=10, dup=0.2, seed=7)
        self.assertTrue(p.establish())
        for i in range(200):
            p.I.send_app(1, i.to_bytes(2, "big"))
        p.run(400)
        got = [int.from_bytes(d[1][1:3], "big") for d in p.R.delivered]
        self.assertEqual(sorted(got), list(range(200)))  # each exactly once despite duplicates
        self.assertEqual(len(got), len(set(got)))
        # explicit replay of a captured envelope, and an out-of-window old envelope
        before = len(p.R.delivered)
        old = [e for (s, d, e) in p.L.ab.log][-150]
        last = p.L.ab.log[-1][2]
        p.R.receive(*genesis.unpack(last))
        p.R.receive(*genesis.unpack(old))
        self.assertEqual(len(p.R.delivered), before)

    def test_T_ENV_05_reflection_rejected(self):
        p = Pair()
        p.establish()
        p.I.send_app(1, b"r")
        p.run(2)
        env = p.L.ab.log[-1][2]
        before = len(p.I.delivered)
        p.I.receive(*genesis.unpack(env))  # I's own envelope reflected back
        self.assertEqual(len(p.I.delivered), before)
        self.assertGreaterEqual(getattr(p.I, "fail_total", 0), 1)

    def test_T_ENV_06_identity_turnover_authenticated(self):
        p = Pair()
        p.establish()
        p.I.send_app(1, b"t")
        p.run(1)
        env = p.L.ab.q[-1][2] if p.L.ab.q else p.L.ab.log[-1][2]
        i, pl, t = genesis.unpack(env)
        r = S.Endpoint  # noqa
        before = len(p.R.delivered)
        p.R.receive(bytes([i[0] ^ 1]) + i[1:], pl, t)
        p.R.receive(i, pl, bytes([t[0] ^ 1]) + t[1:])
        self.assertEqual(len(p.R.delivered), before)

    def test_T_GEN_01_serialization_matches_frozen_layout(self):
        budget = genesis.per_transaction_budget()
        self.assertEqual([b["identity_bits"] for b in budget], [256, 256, 256, 248])
        self.assertEqual([b["payload_bits"] for b in budget], [768, 768, 768, 744])
        self.assertEqual([b["turnover_bits"] for b in budget], [0, 0, 0, 32])
        ident, pay, turn = bytes(range(127)), bytes((x * 7) & 255 for x in range(381)), b"\xde\xad\xbe\xef"
        env = genesis.pack(ident, pay, turn)
        self.assertEqual(env[127 * 4:], turn)
        self.assertEqual(genesis.unpack(env), (ident, pay, turn))
        self.assertEqual(len(genesis.transactions(env)), 4)

    def test_T_GEN_02_rates_from_frozen_allocation(self):
        r = C.REVOLUTION_HZ
        self.assertEqual(C.MOVEMENT_HZ / 32, r)
        self.assertEqual(C.PAYLOAD * 8 * r, 146875.5)
        self.assertEqual(C.USABLE_E * 8 * r, 136467.0)
        self.assertEqual(C.ENVELOPE * 8 * r, 197376.0)


class Nonce(unittest.TestCase):
    def test_T_NONCE_01_unique_across_epochs(self):
        p = Pair()
        p.establish()
        p.I.nonce_log, p.R.nonce_log = [], []
        for k in range(3):
            for i in range(300):
                p.I.send_app(1, b"n")
                p.R.send_app(2, b"m")
            p.run(320)
            self.assertTrue(p.I.start_rekey())
            p.run(150)
        logs = p.I.nonce_log + p.R.nonce_log
        self.assertEqual(len(logs), len(set(logs)))
        self.assertEqual(p.I.send.epoch, 3)
        # R5: each log entry is (epoch, direction, key handle, seq); nonce = prefix(key) || u64(seq) is built in
        # the vault, so unique (key, seq) means no nonce repeats under any key
        self.assertGreater(len(logs), 1800)

    def test_T_NONCE_02_no_resume_after_crash(self):
        p = Pair()
        p.establish()
        old_key = secret_bytes(p.I.send.key)
        # R crashes: a new R process has no session state
        p.R = S.Endpoint("R", "R", p.skR, p.pkR, p.ink, p.bouncer, p.clock, custody=p.tsR)
        p.L.b = p.R
        for _ in range(60):
            p.I.send_app(1, b"x")
        p.run(70)
        self.assertEqual(p.R.delivered, [])
        # I keeps failing silently at R (R has no keys); I detects nothing; a new handshake is required
        p2 = Pair()
        p2.establish()
        self.assertNotEqual(old_key, secret_bytes(p2.I.send.key))

    def test_T_NONCE_03_rekey_trigger_and_hard_stop(self):
        p = Pair()
        p.establish()
        p.I.send.seq = C.REKEY_TRIGGER_SEQ
        p.I.send_app(1, b"a")
        p.run(2)
        self.assertIsNotNone(p.I.rk)  # rekey started at 2^20
        q = Pair()
        q.establish()
        q.I.send.seq = C.HARD_STOP_SEQ
        q.I.send_app(1, b"a")
        q.run(2)
        self.assertEqual(q.I.state, "TERMINATED")
        self.assertEqual(q.I.reason, "hard_stop")


class FailClosed(unittest.TestCase):
    def test_T_FAIL_01_desync_terminates(self):
        p = Pair()
        p.establish()
        for _ in range(C.DESYNC_FAILURES):
            p.R.receive(b"\x00" * 127, b"\x00" * 381, b"\x00" * 4)
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertEqual(p.R.reason, "desync")

    def test_T_FAIL_02_out_of_scope_terminates(self):
        p = Pair(ops=(1,))
        p.establish()
        with self.assertRaises(PermissionError):
            p.I.send_app(5, b"x")
        p.I.app_q.append(bytes([5]) + b"x")  # bypass sender check (compromised/buggy sender)
        p.run(3)
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertIn("out-of-scope", p.R.reason)

    def test_T_FAIL_03_unknown_record_type(self):
        p = Pair()
        p.establish()
        p.I.rec_q.append((0x7F, b""))
        p.run(3)
        self.assertEqual(p.R.reason, "unknown record type")

    def test_T_FAIL_04_bouncer_unreachable_suspend_then_terminate(self):
        p = Pair()
        p.establish()
        p.bouncer.reachable = False
        accepted_while_suspended = []
        base = len(p.R.delivered)

        def hook(slot):
            if p.R.state == "SUSPENDED" or p.I.state == "SUSPENDED":
                p.I.app_q.append(b"\x01s")
                accepted_while_suspended.append(len(p.R.delivered) - base)
        p.L.hooks.append(hook)
        p.run(int(8 / C.SLOT_SECONDS))
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("t_suspend", p.R.reason)
        self.assertTrue(accepted_while_suspended)
        self.assertEqual(max(accepted_while_suspended), 0)

    def test_T_FAIL_05_handshake_failure_leaves_no_session(self):
        p = Pair(ops=(1, 9), grant_ops=(1,))
        p.run(400)
        self.assertIsNone(p.R.send)
        self.assertEqual(p.I.state, "TERMINATED")


class Ready(unittest.TestCase):
    def test_T_RDY_01_no_data_before_ready_under_reorder(self):
        p = Pair(max_delay=12, seed=3)
        for i in range(20):
            p.I.app_q.append(bytes([1]) + bytes([i]))
        p.establish()
        p.run(100)
        self.assertEqual(sorted(d[1][1] for d in p.R.delivered), list(range(20)))

    def test_T_RDY_02_first_ready_lost(self):
        drops = {"n": 0}

        def drop(index, env):
            i, pl, t = genesis.unpack(env)
            if pl[0] != C.CTL_TYPE and drops["n"] < 3:  # first three AEAD envelopes from R lost
                drops["n"] += 1
                return True
            return False
        p = Pair(ba_drop_fn=drop)
        self.assertTrue(p.establish())
        self.assertEqual(drops["n"], 3)

    def test_T_RDY_03_total_loss_fails_closed(self):
        def drop(index, env):
            return genesis.unpack(env)[1][0] != C.CTL_TYPE
        p = Pair(ba_drop_fn=drop)
        p.run(int(12 / C.SLOT_SECONDS))
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertEqual(p.I.delivered, [])
        self.assertEqual(p.R.delivered, [])

    def test_T_RDY_04_replayed_beacon_ignored(self):
        p = Pair()
        p.establish()
        beacons = [e for (_, _, e) in p.L.ba.log if genesis.unpack(e)[1][0] != C.CTL_TYPE]
        acks_before = p.I.ack_q
        p.I.receive(*genesis.unpack(beacons[0]))
        self.assertEqual(p.I.ack_q, acks_before)
        self.assertEqual(p.I.state, "ADMITTED")

    def test_T_RDY_05_wrong_epoch_in_ready(self):
        p = Pair()
        p.establish()
        p.R.rec_q.append((C.REC_READY, u32(7)))
        p.run(3)
        self.assertEqual(p.I.reason, "ready epoch mismatch")


if __name__ == "__main__":
    unittest.main()
