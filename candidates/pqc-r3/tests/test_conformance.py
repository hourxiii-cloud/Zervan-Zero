import unittest

import hashlib
import hmac

from helpers import crypto, C, V, import_secret, secret_bytes  # noqa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand
from zpqc import handshake as H
from zpqc.enc import lp


class Conformance(unittest.TestCase):
    def test_T_DSA_01_sizes_and_roundtrip(self):
        sk, pk = crypto.dsa_generate()
        self.assertEqual(len(pk), C.MLDSA65_PK)
        sig = crypto.dsa_sign(sk, b"msg", "ctx-a")
        self.assertEqual(len(sig), C.MLDSA65_SIG)
        crypto.dsa_verify(pk, sig, b"msg", "ctx-a")

    def test_T_DSA_02_context_mismatch_rejected(self):
        sk, pk = crypto.dsa_generate()
        sig = crypto.dsa_sign(sk, b"msg", "ZERVAN-PQC-R3 hs1")
        with self.assertRaises(crypto.CryptoFailure):
            crypto.dsa_verify(pk, sig, b"msg", "ZERVAN-PQC-R3 hs2")
        with self.assertRaises(crypto.CryptoFailure):
            crypto.dsa_verify(pk, sig, b"msh", "ZERVAN-PQC-R3 hs1")

    def test_T_DSA_03_hedged_signing_randomized(self):
        sk, pk = crypto.dsa_generate()
        self.assertNotEqual(crypto.dsa_sign(sk, b"m", "c"), crypto.dsa_sign(sk, b"m", "c"))

    def test_T_KEM_01_sizes_and_roundtrip(self):
        dk, ek = crypto.kem_generate()
        self.assertEqual(len(ek), C.MLKEM768_EK)
        ss, ct = crypto.kem_encaps(ek)
        self.assertEqual((len(secret_bytes(ss)), len(ct)), (C.MLKEM_SS, C.MLKEM768_CT))
        self.assertEqual(secret_bytes(crypto.kem_decaps(dk, ct)), secret_bytes(ss))

    def test_T_KEM_02_invalid_ek_rejected(self):
        dk, ek = crypto.kem_generate()
        bad = bytearray(ek)
        bad[0] = 0xFF
        bad[1] |= 0x0F  # first 12-bit coefficient = 4095 >= q = 3329 (FIPS 203 modulus check)
        with self.assertRaises(crypto.CryptoFailure):
            crypto.kem_encaps(bytes(bad))
        with self.assertRaises(crypto.CryptoFailure):
            crypto.kem_encaps(ek[:-1])

    def test_T_KEM_03_invalid_ct_implicit_rejection(self):
        dk, ek = crypto.kem_generate()
        ss, ct = crypto.kem_encaps(ek)
        t = bytearray(ct)
        t[10] ^= 1
        ss2 = secret_bytes(crypto.kem_decaps(dk, bytes(t)))
        self.assertEqual(len(ss2), 32)
        self.assertNotEqual(ss2, secret_bytes(ss))  # implicit rejection: pseudo-random secret, no error signal
        with self.assertRaises(crypto.CryptoFailure):
            crypto.kem_decaps(dk, ct[:-1])

    def test_T_KDF_01_hkdf_sha384_cross_implementation(self):
        """The vault's key schedule equals an independent reference: RFC 5869 Extract = HMAC-SHA-384(salt, ikm)
        (hashlib/hmac) and Expand = cryptography's HKDFExpand. Covers PRK_hs, PRK_rk (lp(ss) || lp(rekey)), PRK_app,
        session id, finished MACs and all five epoch outputs."""
        def ext(salt, ikm):
            return hmac.new(salt or bytes(48), ikm, hashlib.sha384).digest()

        def exp(prk, info, n):
            return HKDFExpand(hashes.SHA384(), n, info).derive(prk)
        for trial in range(4):
            ss_b, ni, nr = crypto.random_bytes(32), crypto.random_bytes(32), crypto.random_bytes(32)
            prk = H.prk_hs(import_secret(V.K_SS, ss_b), ni, nr)
            prk_ref = ext(lp(ni) + lp(nr), ss_b)
            self.assertEqual(secret_bytes(prk), prk_ref)
            th, data = crypto.random_bytes(48), crypto.random_bytes(48)
            self.assertEqual(H.fin_r(prk, th, data),
                             hmac.new(exp(prk_ref, crypto.label("finished R") + lp(th), 48), data, hashlib.sha384).digest())
            self.assertEqual(H.fin_i(prk, th, data),
                             hmac.new(exp(prk_ref, crypto.label("finished I") + lp(th), 48), data, hashlib.sha384).digest())
            m1, m2, m3 = b"m1" * (trial + 1), b"m2", b"m3"
            kid_i, kid_r, ah = b"I" * 48, b"R" * 48, b"A" * 48
            sid, ek = H.epoch0(prk, m1, m2, m3, kid_i, kid_r, ah)
            th_full = crypto.sha384(m1, m2, m3)
            app = ext(th_full, prk_ref)
            self.assertEqual(sid, exp(app, crypto.label("session id") + lp(th_full), 16))
            c = H.ctx(sid, kid_i, kid_r, ah, 0)
            for name, sec, n in (("key i2r", ek.key_i2r, 32), ("key r2i", ek.key_r2i, 32), ("iv i2r", ek.pfx_i2r, 4),
                                 ("iv r2i", ek.pfx_r2i, 4), ("rekey", ek.rekey_secret, 48)):
                self.assertEqual(secret_bytes(sec), exp(app, crypto.label(name) + c, n), name)
            ss2, na, nb = crypto.random_bytes(32), crypto.random_bytes(32), crypto.random_bytes(32)
            prk2 = H.prk_rk(import_secret(V.K_SS, ss2), ek.rekey_secret, na, nb)
            prk2_ref = ext(lp(na) + lp(nb), lp(ss2) + lp(secret_bytes(ek.rekey_secret)))
            self.assertEqual(secret_bytes(prk2), prk2_ref)
            self.assertEqual(H.fin_b_rk(prk2, th, 5, data), hmac.new(
                exp(prk2_ref, crypto.label("rk finished B") + lp(th) + (5).to_bytes(4, "big"), 48), data,
                hashlib.sha384).digest())
            self.assertEqual(H.fin_a_rk(prk2, th, 5, data), hmac.new(
                exp(prk2_ref, crypto.label("rk finished A") + lp(th) + (5).to_bytes(4, "big"), 48), data,
                hashlib.sha384).digest())
            e1 = H.epoch_rk(prk2, m1, m2, m3, sid, kid_i, kid_r, ah, 1)
            app1 = ext(th_full, prk2_ref)
            self.assertEqual(secret_bytes(e1.key_r2i), exp(app1, crypto.label("key r2i") + H.ctx(sid, kid_i, kid_r, ah, 1), 32))

    def test_T_AEAD_01_aes256gcm_known_vectors(self):
        # McGrew & Viega GCM test cases 13 and 14 (AES-256, zero key, zero 96-bit IV = zero prefix, seq 0)
        k, pfx = import_secret(V.K_KEY, bytes(32)), import_secret(V.K_PFX, bytes(4))
        self.assertEqual(crypto.aead_seal(k, pfx, 0, b"", b"").hex(), "530f8afbc74536b9a963b4f1c4cb738b")
        self.assertEqual(crypto.aead_seal(k, pfx, 0, bytes(16), b"").hex(),
                         "cea7403d4d606b6e074ec5d3baf39d18" + "d0d1c8a799996bf0265b98b5d48ab919")
        self.assertEqual(crypto.aead_open(k, pfx, 0, bytes.fromhex("cea7403d4d606b6e074ec5d3baf39d18"
                                                                   "d0d1c8a799996bf0265b98b5d48ab919"), b""), bytes(16))

    def test_T_AEAD_02_tag_and_aad_rejection(self):
        k, pfx = import_secret(V.K_KEY, crypto.random_bytes(32)), import_secret(V.K_PFX, crypto.random_bytes(4))
        c = crypto.aead_seal(k, pfx, 7, b"p" * 357, b"aad")
        self.assertEqual(crypto.aead_open(k, pfx, 7, c, b"aad"), b"p" * 357)
        for mutate in (lambda x: x[:-1] + bytes([x[-1] ^ 1]), lambda x: bytes([x[0] ^ 1]) + x[1:]):
            with self.assertRaises(crypto.CryptoFailure):
                crypto.aead_open(k, pfx, 7, mutate(c), b"aad")
        with self.assertRaises(crypto.CryptoFailure):
            crypto.aead_open(k, pfx, 7, c, b"aaD")
        with self.assertRaises(crypto.CryptoFailure):
            crypto.aead_open(k, pfx, 8, c, b"aad")  # sequence number is part of the nonce

if __name__ == "__main__":
    unittest.main()
