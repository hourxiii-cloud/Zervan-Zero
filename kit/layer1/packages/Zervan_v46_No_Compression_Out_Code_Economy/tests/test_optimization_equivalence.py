import hashlib
import json
import random
import unittest

from reference.submask_candidate_reference import remask as reference_remask
from reference.submask_candidate_reference import selected_value as reference_selected_value
from tools.submask_candidate import compile_layout, iter_remask, remask, selected_value


class FullReturnEquivalenceTests(unittest.TestCase):
    def test_every_16_bit_state_matches_every_legacy_return_field(self):
        layout = compile_layout(16, list(range(8)), list(range(4)), list(range(8, 16)))
        old_digest, new_digest = hashlib.sha256(), hashlib.sha256()
        source = "synthetic:16-bit-register"
        for raw in range(1 << 16):
            expected = reference_remask(raw, 16, list(range(8)), list(range(4)),
                                        list(range(8, 16)), source)
            actual = layout.apply(raw, source)
            self.assertEqual(actual, expected)
            packed_expected = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
            packed_actual = json.dumps(actual, sort_keys=True, separators=(",", ":")).encode()
            old_digest.update(len(packed_expected).to_bytes(4, "big")); old_digest.update(packed_expected)
            new_digest.update(len(packed_actual).to_bytes(4, "big")); new_digest.update(packed_actual)
        self.assertEqual(new_digest.digest(), old_digest.digest())

    def test_legacy_entry_point_keeps_exact_output_and_validation(self):
        args = (0xABCD, 16, list(range(8)), list(range(4)), list(range(8, 16)), "source")
        self.assertEqual(remask(*args), reference_remask(*args))
        for changes in ({"raw": True}, {"width": 0}, {"baseline": 125}, {"source_ref": ""}):
            modified = list(args)
            for key, value in changes.items():
                index = {"raw": 0, "width": 1, "source_ref": 5}[key] if key != "baseline" else 6
                if index == 6:
                    modified.append(value)
                else:
                    modified[index] = value
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                remask(*modified)

    def test_iterator_preserves_order_and_all_records(self):
        layout = compile_layout(16, list(range(8)), list(range(4)), list(range(8, 16)))
        values = [0, 1, 255, 256, 65535]
        actual = list(iter_remask(values, layout, "source"))
        expected = [reference_remask(v, 16, list(range(8)), list(range(4)),
                                     list(range(8, 16)), "source") for v in values]
        self.assertEqual(actual, expected)

    def test_noncontiguous_layouts_and_gathers_match_reference(self):
        rng = random.Random(124008)
        for _ in range(100):
            positions = list(range(16))
            active = sorted(rng.sample(positions, 8))
            inactive = sorted(set(positions) - set(active))
            removed = sorted(rng.sample(active, 4))
            exposed = inactive  # eight existing masked-out positions
            layout = compile_layout(16, active, removed, exposed)
            for raw in (rng.randrange(1 << 16) for _ in range(128)):
                expected = reference_remask(raw, 16, active, removed, exposed, "source")
                self.assertEqual(layout.apply(raw, "source"), expected)
            arbitrary = [rng.randrange(16) for _ in range(rng.randrange(17))]
            for raw in (0, 1, 0xABCD, 0xFFFF):
                self.assertEqual(selected_value(raw, arbitrary),
                                 reference_selected_value(raw, arbitrary))


if __name__ == "__main__":
    unittest.main()
