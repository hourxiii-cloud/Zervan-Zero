"""R9: TIMING record (Chronos inter-node sync carrier for wire test W1). T-TIM-01..04."""
import unittest

from helpers import Pair, C
from zpqc.enc import u64


class Timing(unittest.TestCase):
    def test_T_TIM_01_timing_round_trip_inside_session(self):
        p = Pair()
        self.assertTrue(p.establish())
        got, stamps = [], []
        p.R.on_timing = got.append

        def make():
            stamps.append(p.clock.now_ms())
            return b"T" + u64(stamps[-1])
        p.I.send_timing(make)
        p.run(5)
        self.assertEqual(got, [b"T" + u64(stamps[0])])  # built at seal time, delivered once, intact
        self.assertEqual(p.R.timing_in, got)
        self.assertEqual(p.R.delivered, [])  # not application data

    def test_T_TIM_02_timing_goes_before_data(self):
        p = Pair()
        self.assertTrue(p.establish())
        order = []
        p.R.on_timing = lambda d: order.append("T")
        p.I.send_app(1, b"d1")
        p.I.send_timing(lambda: b"probe")
        p.run(6)
        self.assertEqual(order, ["T"])
        self.assertEqual([d for _, d in p.R.delivered], [b"\x01d1"])
        # TIMING was sealed in the first envelope: R saw it before the data record
        self.assertEqual(p.R.timing_in, [b"probe"])

    def test_T_TIM_03_size_limits(self):
        p = Pair()
        self.assertTrue(p.establish())
        p.I.send_timing(lambda: b"x" * (C.TIMING_MAX + 1))
        with self.assertRaises(ValueError):
            p.run(3)
        self.assertLessEqual(C.TIMING_MAX, C.USABLE_E)  # one record, no fragmentation
        q = Pair()
        q.establish()
        q.R._on_record(C.REC_TIMING, b"y" * (C.TIMING_MAX + 1), q.R.send.epoch)
        self.assertEqual(q.R.state, "TERMINATED")
        self.assertIn("TIMING record size", q.R.reason)

    def test_T_TIM_04_timing_needs_admitted_session_and_is_not_scoped(self):
        p = Pair(start=False)
        with self.assertRaises(ValueError):
            p.I.send_timing(lambda: b"x")
        q = Pair(ops=(1,))
        self.assertTrue(q.establish())
        q.I.send_timing(lambda: b"x")  # outside op scope by design: not application data
        q.run(4)
        self.assertEqual(q.R.state, "ADMITTED")
        self.assertEqual(q.R.timing_in, [b"x"])


if __name__ == "__main__":
    unittest.main()
