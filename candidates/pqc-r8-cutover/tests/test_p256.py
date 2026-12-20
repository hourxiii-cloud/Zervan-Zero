import unittest

from helpers import crypto, C  # noqa
import zpqc


class P256Exclusion(unittest.TestCase):
    def test_T_P256_02_single_suite_registry(self):
        self.assertEqual(C.REGISTERED_SUITES, (0x0001,))
        self.assertEqual(zpqc.SUITE, 0x0001)

    def test_T_P256_04_inert_ec_key_bytes_rejected(self):
        inert = bytes.fromhex("3059301306072a8648ce3d020106082a8648ce3d030107034200") + b"\x04" + bytes(64)  # P256_NEGATIVE_FIXTURE
        with self.assertRaises(crypto.CryptoFailure):
            crypto.dsa_verify(inert, bytes(3309), b"m", "c")
        with self.assertRaises(crypto.CryptoFailure):
            crypto.kem_encaps(inert)


if __name__ == "__main__":
    unittest.main()
