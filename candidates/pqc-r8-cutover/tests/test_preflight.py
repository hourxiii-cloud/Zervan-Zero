"""Runtime pre-flight must fail closed (Seat B R3 review): a missing, empty or unreadable version is a mismatch."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import run_qualification as RQ  # noqa: E402

GOOD = {"python": "3.13.18", "cryptography": "50.0.1", "openssl": "OpenSSL 4.0.2 25 Aug 2026",
        "rustc": "rustc 1.97.0 (2d8144b78 2026-07-07)", "cargo": "cargo 1.97.0 (c980f4866 2026-06-30)"}


class Preflight(unittest.TestCase):
    def test_T_PRE_01_qualified_runtime_accepted(self):
        self.assertEqual(RQ.check_runtime(dict(GOOD)), [])

    def test_T_PRE_02_missing_or_empty_values_fail_closed(self):
        for key in GOOD:
            for bad in (None, "", 0):
                rt = dict(GOOD)
                rt[key] = bad
                self.assertTrue(RQ.check_runtime(rt), "%s=%r must fail" % (key, bad))
            rt = dict(GOOD)
            del rt[key]
            self.assertTrue(RQ.check_runtime(rt), "%s absent must fail" % key)

    def test_T_PRE_03_wrong_versions_rejected(self):
        for key, bad in (("python", "3.12.9"), ("python", "3.130.1"), ("cryptography", "46.0.4"),
                         ("cryptography", "50.0.10"), ("openssl", "OpenSSL 4.0.20 1 Jan 2027"),
                         ("openssl", "OpenSSL 3.5.0 8 Apr 2025"), ("openssl", "LibreSSL 4.0.2"),
                         ("rustc", "rustc 1.96.0 (x 2026-05-01)"), ("rustc", "rustc 1.97.01 (x)"),
                         ("cargo", "cargo 1.98.0 (x 2026-08-01)"), ("rustc", "cargo 1.97.0 (x)")):
            rt = dict(GOOD)
            rt[key] = bad
            self.assertTrue(RQ.check_runtime(rt), "%s=%r must fail" % (key, bad))


if __name__ == "__main__":
    unittest.main()
