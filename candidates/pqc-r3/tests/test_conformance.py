import unittest

from helpers import crypto, C  # noqa
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF, HKDFExpand
from cryptography.hazmat.primitives.asymmetric import mlkem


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
        self.assertEqual((len(ss), len(ct)), (C.MLKEM_SS, C.MLKEM768_CT))
        self.assertEqual(crypto.kem_decaps(dk, ct), ss)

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
        ss2 = crypto.kem_decaps(dk, bytes(t))
        self.assertEqual(len(ss2), 32)
        self.assertNotEqual(ss2, ss)  # implicit rejection: pseudo-random secret, no error signal
        with self.assertRaises(crypto.CryptoFailure):
            crypto.kem_decaps(dk, ct[:-1])

    def test_T_KDF_01_hkdf_sha384_cross_implementation(self):
        for salt, ikm, info, n in [(b"s" * 13, b"i" * 22, b"info", 32), (b"", b"k" * 48, b"", 4),
                                   (b"x" * 100, b"y" * 32, b"z" * 200, 48), (b"a", b"b", b"c", 200)]:
            mine = crypto.hkdf_expand(crypto.hkdf_extract(salt, ikm), info, n)
            ref = HKDF(hashes.SHA384(), n, salt or None, info).derive(ikm)
            self.assertEqual(mine, ref)
            prk = crypto.hkdf_extract(salt, ikm)
            self.assertEqual(crypto.hkdf_expand(prk, info, n), HKDFExpand(hashes.SHA384(), n, info).derive(prk))

    def test_T_AEAD_01_aes256gcm_known_vectors(self):
        # McGrew & Viega GCM test cases 13 and 14 (AES-256, zero key, zero 96-bit IV)
        k, iv = bytes(32), bytes(12)
        self.assertEqual(crypto.aead_seal(k, iv, b"", b"").hex(), "530f8afbc74536b9a963b4f1c4cb738b")
        self.assertEqual(crypto.aead_seal(k, iv, bytes(16), b"").hex(),
                         "cea7403d4d606b6e074ec5d3baf39d18" + "d0d1c8a799996bf0265b98b5d48ab919")

    def test_T_AEAD_02_tag_and_aad_rejection(self):
        k, n = crypto.random_bytes(32), crypto.random_bytes(12)
        c = crypto.aead_seal(k, n, b"p" * 357, b"aad")
        for mutate in (lambda x: x[:-1] + bytes([x[-1] ^ 1]), lambda x: bytes([x[0] ^ 1]) + x[1:]):
            with self.assertRaises(crypto.CryptoFailure):
                crypto.aead_open(k, n, mutate(c), b"aad")
        with self.assertRaises(crypto.CryptoFailure):
            crypto.aead_open(k, n, c, b"aaD")


if __name__ == "__main__":
    unittest.main()
