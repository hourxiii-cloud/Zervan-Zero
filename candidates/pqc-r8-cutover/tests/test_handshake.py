import unittest

from helpers import Pair, crypto, C, S, secret_bytes  # noqa
from zpqc import handshake as H, sim
from zpqc.authority import scope_bytes


def intercept(pair, direction, fn):
    """Rewrite control envelopes in flight: fn(identity, payload, turnover) -> payload."""
    from zpqc import genesis
    ch = pair.L.ab if direction == "ab" else pair.L.ba

    def tamper(index, env):
        i, p, t = genesis.unpack(env)
        return genesis.pack(i, fn(i, p, t), t)
    ch.tamper_fn = tamper


class Handshake(unittest.TestCase):
    def test_T_HS_01_establish_and_agree(self):
        p = Pair()
        self.assertTrue(p.establish())
        self.assertEqual(p.I.sid, p.R.sid)
        self.assertEqual(secret_bytes(p.I.send.key), secret_bytes(p.R.recv[0].key))
        self.assertEqual(secret_bytes(p.R.send.key), secret_bytes(p.I.recv[0].key))
        self.assertNotEqual(secret_bytes(p.I.send.key), secret_bytes(p.R.send.key))  # direction separation
        # 37 handshake slots + session-ready
        self.assertLessEqual(p.I.metrics["ready_at"] / C.SLOT_SECONDS, 37 + 2)

    def test_T_HS_02_wrong_pinned_responder(self):
        p = Pair(start=False)
        sk3, pk3 = crypto.dsa_generate()
        p.I.peer_kid = crypto.kid_of(pk3)
        p.ink.register(p.I.peer_kid, pk3)
        p.I.link_id, w = p.gate.link(p.kI, p.I.peer_kid)  # R7: I holds a valid certificate for the wrong peer
        p.tsI.accept_issue(w, p.gate.t0)
        p.I.start(p.ops)
        p.run(400)  # R rejects M1 (kid_R mismatch); I times out waiting for M2 (t_msg 5 s)
        self.assertNotEqual(p.R.state, "ADMITTED")
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("deadline", p.I.reason)

    def test_T_HS_03_mitm_resign_rejected(self):
        """Attacker replaces ek in M1 and re-signs with its own key while claiming kid_I."""
        p = Pair(start=False)
        ska, pka = crypto.dsa_generate()
        p.I.start(p.ops)
        m1 = H.parse_m1(p.I.hs["m1w"])
        dk, ek = crypto.kem_generate()
        body = H.m1_body(m1.hs_id, m1.kid_i, m1.kid_r, m1.nonce_i, m1.time_ms, m1.auth_ref, m1.scope,
                         m1.link_bind, ek)
        forged = body + crypto.dsa_sign(ska, body, "ZERVAN-PQC-R3 hs1")
        p.I.ctl_car = S.Carousel("M1", S.ctl_fragments(C.M1, m1.hs_id, forged), C.T_MSG)
        p.run(100)
        self.assertEqual(p.R.state, "PRE")
        self.assertIn("signature invalid", p.R.reason)

    def test_T_HS_04_transcript_field_substitution(self):
        p = Pair(start=False)
        p.I.start(p.ops)
        w = bytearray(p.I.hs["m1w"])
        w[200] ^= 1  # inside nonce/time/scope region of M1 body
        p.I.ctl_car = S.Carousel("M1", S.ctl_fragments(C.M1, p.I.hs["hs_id"], bytes(w)), C.T_MSG)
        p.run(100)
        self.assertNotEqual(p.R.state, "ADMITTED")

    def test_T_HS_05_m2_ct_substitution(self):
        """Replacing ct in M2 breaks the responder signature (key substitution)."""
        p = Pair()
        orig = p.I._i_on_m2

        def attacker(wire, hs_id):  # in-transit substitution of the KEM ciphertext
            m2 = H.parse_m2(wire)
            dk, ek = crypto.kem_generate()
            _, ct2 = crypto.kem_encaps(ek)
            return orig(m2.body[:-C.MLKEM768_CT] + ct2 + m2.sig + m2.fin, hs_id)
        p.I._i_on_m2 = attacker
        p.run(100)
        self.assertEqual(p.I.state, "TERMINATED")
        self.assertIn("signature invalid", p.I.reason)

    def test_T_HS_06_m1_replay_and_skew(self):
        p = Pair()
        m1w, hid = p.I.hs["m1w"], p.I.hs["hs_id"]
        p.R._r_on_m1(m1w, hid)
        p.R._reset_listener("test")
        with self.assertRaisesRegex(H.HandshakeError, "replay"):
            p.R._r_on_m1(m1w, hid)  # replay cache
        p2 = Pair()
        p2.clock.slot += int(31 / C.SLOT_SECONDS)
        with self.assertRaisesRegex(H.HandshakeError, "skew"):
            p2.R._r_on_m1(p2.I.hs["m1w"], p2.I.hs["hs_id"])  # 31 s skew

    def test_T_HS_07_version_and_suite_rejected(self):
        p = Pair()
        w = p.I.hs["m1w"]
        for bad in (b"\x00\x02" + w[2:], w[:2] + b"\x00\x02" + w[4:]):
            with self.assertRaises(H.HandshakeError):
                p.R._r_on_m1(bad, p.I.hs["hs_id"])

    def test_T_AUTH_01_bouncer_deny(self):
        p = Pair(ops=(1, 2, 9), grant_ops=(1, 2))  # requests op 9, granted only 1, 2
        p.run(100)
        self.assertNotEqual(p.R.state, "ADMITTED")
        self.assertIn("Bouncer DENY", p.R.reason)

    def test_T_AUTH_03_revoked_initiator_key(self):
        p = Pair(start=False)
        p.ink.revoke(p.kI)
        p.I.start(p.ops)
        p.run(100)
        self.assertIn("not resolvable", p.R.reason)

    def test_T_DOS_01_rate_limit_and_fragment_limits(self):
        p = Pair(start=False)
        for _ in range(4):
            p.I.state = "PRE"
            p.I.start(p.ops)
            p.R._r_on_m1(p.I.hs["m1w"], p.I.hs["hs_id"])
            p.R._reset_listener("t")
        p.I.state = "PRE"
        p.I.start(p.ops)
        with self.assertRaisesRegex(H.HandshakeError, "rate"):
            p.R._r_on_m1(p.I.hs["m1w"], p.I.hs["hs_id"])
        r = S.Reassembler()
        self.assertIsNone(r.add(("k", 1), 0, 23, b"x"))  # over 22 fragments: discarded
        self.assertEqual(r.discarded, 1)
        with self.assertRaises(H.HandshakeError):
            S.ctl_fragments(1, b"\x00" * 8, b"x" * 8193)

    def test_T_FS_01_ephemeral_dk_released(self):
        p = Pair()
        p.run(30)
        self.assertNotIn("dk", p.I.hs)  # I's handshake state replaced after M2; dk reference dropped


if __name__ == "__main__":
    unittest.main()
