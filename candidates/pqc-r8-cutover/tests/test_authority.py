import base64
import json
import unittest

from helpers import Pair, crypto, C, S  # noqa
from zpqc import g5
from zpqc.enc import canonical_json


class Revocation(unittest.TestCase):
    def _revoke_at(self, push, offset_slots, seed=1):
        p = Pair(seed=seed)
        p.establish()
        p.bouncer.push_enabled = push
        p.run(offset_slots)
        t_rev = p.clock.now()
        p.bouncer.revoke(p.auth)
        last_accept = {"t": None}
        base = len(p.R.delivered)

        def hook(slot):
            if p.I.state == "ADMITTED":
                p.I.app_q.append(b"\x01v")
            if len(p.R.delivered) > base:
                last_accept["t"] = p.clock.now()
        p.L.hooks.append(hook)
        p.run_until(lambda: p.R.state == "TERMINATED" and p.I.state == "TERMINATED", limit=2000)
        det = p.R.metrics.get("detected_at")
        term = p.R.metrics["terminated_at"]
        accepted_after = [d for d in p.R.delivered[base:]]
        return p, t_rev, det, term, last_accept["t"]

    def test_T_REV_01_polling_termination_latency(self):
        worst = 0.0
        for off in (0, 7, 23, 47, 60):
            p, t_rev, det, term, last = self._revoke_at(False, off)
            T = term - t_rev
            worst = max(worst, T)
            self.assertLessEqual(T, 1.1 + 1e-9)
            if last is not None:
                self.assertLessEqual(last - t_rev, T + C.SLOT_SECONDS)
        self.assertGreater(worst, 0)

    def test_T_REV_02_push_immediate(self):
        p, t_rev, det, term, last = self._revoke_at(True, 11)
        self.assertEqual(det, t_rev)
        self.assertLessEqual(term - t_rev, C.SLOT_SECONDS)

    def test_T_REV_03_expiry_enforced_locally(self):
        p = Pair(ttl=2.0)
        p.establish()
        for _ in range(200):
            p.I.app_q.append(b"\x01e")
        p.run(int(3 / C.SLOT_SECONDS))
        self.assertEqual(p.R.state, "TERMINATED")
        self.assertTrue("expired" in p.R.reason or "EXPIRED" in p.R.reason)


class G5(unittest.TestCase):
    def setUp(self):
        self.hg_sk, self.hg_pk = crypto.dsa_generate()
        self.tbr = g5.make_tbr(self.hg_pk, "2026-12-11T00:00:00Z")
        self.pkg, self.verifier = b"PACKAGE-BYTES", b"VERIFIER-BYTES"
        self.rb = "a" * 64
        self.ar = g5.make_ar(self.tbr, crypto.kid_of(self.hg_pk), self.pkg, self.verifier, self.rb,
                             "2026-12-11T00:00:00Z")
        self.offline = g5.sha256_hex(self.ar)
        self.rec = g5.make_record("activate", self.ar, g5.sha256_hex(self.pkg), self.rb, 100, 200)
        self.sig = g5.sign_record(self.hg_sk, self.rec, g5.CTX_CUTOVER)

    def kw(self, **over):
        d = dict(offline_ar_sha256=self.offline, ar=self.ar, tbr=self.tbr, pkg=self.pkg, verifier=self.verifier,
                 record=self.rec, sig=self.sig, now=150)
        d.update(over)
        return d

    def test_T_G5_04_valid_activation(self):
        self.assertEqual(g5.verify_activation(**self.kw())["result"], "ACTIVATE")

    def test_T_G5_01_tbr_mismatch(self):
        sk2, pk2 = crypto.dsa_generate()
        with self.assertRaisesRegex(g5.G5Failure, "V1"):
            g5.verify_activation(**self.kw(tbr=g5.make_tbr(pk2, "2026-12-11T00:00:00Z")))

    def test_T_G5_02_non_anchored_signer(self):
        sk2, pk2 = crypto.dsa_generate()
        with self.assertRaisesRegex(g5.G5Failure, "V2"):
            g5.verify_activation(**self.kw(sig=g5.sign_record(sk2, self.rec, g5.CTX_CUTOVER)))

    def test_T_G5_03_expired_window(self):
        with self.assertRaisesRegex(g5.G5Failure, "V3"):
            g5.verify_activation(**self.kw(now=201))

    def test_T_G5_05_verifier_hash_mismatch(self):
        with self.assertRaisesRegex(g5.G5Failure, "V0"):
            g5.verify_activation(**self.kw(verifier=b"TROJAN"))

    def test_T_G5_06_tbr_and_new_ar_replaced(self):
        sk2, pk2 = crypto.dsa_generate()
        tbr2 = g5.make_tbr(pk2, "2026-12-11T00:00:00Z")
        ar2 = g5.make_ar(tbr2, crypto.kid_of(pk2), self.pkg, self.verifier, self.rb, "2026-12-11T00:00:00Z")
        rec2 = g5.make_record("activate", ar2, g5.sha256_hex(self.pkg), self.rb, 100, 200)
        sig2 = g5.sign_record(sk2, rec2, g5.CTX_CUTOVER)
        with self.assertRaisesRegex(g5.G5Failure, "RT5"):
            g5.verify_activation(**self.kw(ar=ar2, tbr=tbr2, record=rec2, sig=sig2))

    def test_T_G5_07_record_names_other_ar(self):
        other = g5.make_ar(self.tbr, crypto.kid_of(self.hg_pk), self.pkg, self.verifier, self.rb, "2027-01-01T00:00:00Z")
        rec = g5.make_record("activate", other, g5.sha256_hex(self.pkg), self.rb, 100, 200)
        with self.assertRaisesRegex(g5.G5Failure, "V2"):
            g5.verify_activation(**self.kw(record=rec, sig=g5.sign_record(self.hg_sk, rec, g5.CTX_CUTOVER)))

    def test_T_G5_08_rollback_context_separation(self):
        with self.assertRaises(g5.G5Failure):
            g5.verify_activation(**self.kw(sig=g5.sign_record(self.hg_sk, self.rec, g5.CTX_ROLLBACK)))

    def test_T_COMP_01_endpoint_key_cannot_authorize_G5(self):
        """A compromised transport endpoint (its ML-DSA key and session keys) cannot produce Human Gate authority."""
        p = Pair()
        p.establish()
        with self.assertRaisesRegex(g5.G5Failure, "V2"):
            g5.verify_activation(**self.kw(sig=g5.sign_record(p.skI, self.rec, g5.CTX_CUTOVER)))

    def test_T_PROV_01_signed_manifest_rfc8785(self):
        m = {"artifact_id": "x", "version": "r3", "sha384": "00" * 48, "sha256_legacy": "11" * 32,
             "origin_kid": "aa", "scope": {"ops": [1]}, "policy": "p", "created_utc": "2026-12-11T00:00:00Z",
             "big": str(2 ** 60)}
        body, sig = g5.sign_manifest(self.hg_sk, self.hg_pk, m)
        self.assertEqual(body, canonical_json(json.loads(body)))
        g5.verify_manifest(self.hg_pk, body, sig)
        with self.assertRaises(Exception):
            g5.verify_manifest(self.hg_pk, body.replace(b'"r3"', b'"r4"'), sig)
        with self.assertRaises(ValueError):
            canonical_json({"n": 2 ** 60})
        self.assertEqual(canonical_json({"b": 1, "a": [True, None, "é\n"]}), '{"a":[true,null,"é\\n"],"b":1}'.encode())


if __name__ == "__main__":
    unittest.main()
