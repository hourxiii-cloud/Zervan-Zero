"""Regression tests for the three implementation policies that the spec does not dictate (README (a)-(c)).
Requested by Seat B in the R2 review. Each test pins the policy's observable behaviour so a later change cannot
silently remove it."""
import unittest

from helpers import Pair, C, S  # noqa


def frags(hs_id, mt=C.M1, chunks=3, fill=b"\xa5"):
    # A syntactically valid control message of `chunks` fragments whose body is not a valid M1.
    return S.ctl_fragments(mt, hs_id, fill * (C.CTL_CHUNK * chunks))


def ticks(seconds):
    return int(seconds / C.SLOT_SECONDS) + 1


class Policy(unittest.TestCase):
    def test_T_POL_01_dead_hs_suppressed_for_replay_window(self):
        """(a) After an abort, R discards that hs_id's fragments for REPLAY_CACHE_SECONDS, then accepts them again."""
        p = Pair(start=False)
        R, hs = p.R, b"\x11" * C.HS_ID
        for f in frags(hs):
            R._receive_ctl(f)
        self.assertIn(hs, R.dead_hs, "a completed but invalid M1 must abort and record its hs_id")
        aborts = [e for e in R.events if e[1] == "hs_abort"]
        self.assertEqual(len(aborts), 1)
        reason = R.reason
        # A still-running carousel replays the whole message: every fragment is discarded, nothing is reprocessed,
        # and the first abort reason is not overwritten (the R2 defect this policy fixed).
        before = R.reasm.discarded
        for _ in range(3):
            for f in frags(hs):
                R._receive_ctl(f)
        self.assertEqual(R.reasm.discarded - before, 3 * len(frags(hs)))
        self.assertEqual(len([e for e in R.events if e[1] == "hs_abort"]), 1)
        self.assertEqual(R.reason, reason)
        self.assertEqual(R.reasm.parts, {})
        # Just inside the window: still suppressed.
        p.clock.slot += ticks(C.REPLAY_CACHE_SECONDS) - 2
        R._receive_ctl(frags(hs)[0])
        self.assertIn(hs, R.dead_hs)
        self.assertEqual(R.reasm.parts, {})
        # Past the window: the entry expires and the hs_id is processed again.
        p.clock.slot += 4
        R._receive_ctl(frags(hs)[0])
        self.assertNotIn(hs, R.dead_hs)
        self.assertIn((hs, C.M1), R.reasm.parts)

    def test_T_POL_01b_other_hs_id_unaffected(self):
        """(a) Suppression is per hs_id: a fresh handshake from the real initiator still completes."""
        p = Pair(start=False)
        for f in frags(b"\x22" * C.HS_ID):
            p.R._receive_ctl(f)
        self.assertEqual(len(p.R.dead_hs), 1)
        p.I.start(p.ops)
        self.assertTrue(p.establish())

    def test_T_POL_02_rekey_retry_backoff(self):
        """(b) After an abandoned rekey the initiator waits RK_RETRY_BACKOFF before retrying; D6 still applies."""
        p = Pair()
        self.assertTrue(p.establish())
        I = p.I
        self.assertTrue(I.start_rekey())
        t0 = p.clock.now()
        I._abandon_rk("test")
        self.assertIsNone(I.rk)
        self.assertEqual(I.rk_fails, 1)
        self.assertAlmostEqual(I.rk_retry_after, t0 + C.RK_RETRY_BACKOFF)
        I.send.seq = C.REKEY_TRIGGER_SEQ  # trigger condition met
        I._maybe_rekey()
        self.assertIsNone(I.rk, "must not retry inside the backoff")
        p.clock.slot += ticks(C.RK_RETRY_BACKOFF) - 2
        I._maybe_rekey()
        self.assertIsNone(I.rk, "must not retry inside the backoff")
        p.clock.slot += 2
        I._maybe_rekey()
        self.assertIsNotNone(I.rk, "must retry once the backoff has passed")
        # D6: the third abandoned rekey terminates, backoff or not.
        I._abandon_rk("test")
        self.assertEqual(I.state, "ADMITTED")
        p.clock.slot += ticks(C.RK_RETRY_BACKOFF)
        self.assertTrue(I.start_rekey())
        I._abandon_rk("test")
        self.assertEqual(I.rk_fails, C.MAX_REKEY_FAILS)
        self.assertEqual(I.state, "TERMINATED")

    def test_T_POL_03_partial_m1_cap(self):
        """(c) In PRE, R keeps at most MAX_PARTIAL_M1 partial M1 reassemblies; the oldest is dropped first."""
        p = Pair(start=False)
        R = p.R
        ids = [bytes([0x30 + k]) * C.HS_ID for k in range(C.MAX_PARTIAL_M1 + 3)]
        for hs in ids:
            R._receive_ctl(frags(hs)[0])  # first fragment only: every reassembly stays partial
            self.assertLessEqual(len(R.reasm.parts), C.MAX_PARTIAL_M1)
        kept = [k[0] for k in R.reasm.parts]
        self.assertEqual(kept, ids[-C.MAX_PARTIAL_M1:])
        # The cap bounds memory, not correctness: a genuine handshake still completes afterwards.
        p.I.start(p.ops)
        self.assertTrue(p.establish())


if __name__ == "__main__":
    unittest.main()
