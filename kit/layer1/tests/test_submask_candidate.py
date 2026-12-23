import unittest
from tools.submask_candidate import remask, selected_value


class SubmaskCandidateTests(unittest.TestCase):
    def run_branch(self, raw):
        return remask(raw,16,list(range(8)),list(range(4)),list(range(8,16)),
                      'synthetic:16-bit-register')

    def test_all_65536_raw_states(self):
        for raw in range(65536):
            r=self.run_branch(raw)
            self.assertEqual(r['raw'],raw)
            self.assertEqual(r['baseline_units'],124)
            self.assertEqual((r['old_active_width'],r['new_active_width']), (8,12))
            self.assertEqual(r['active_width_change'],4)
            self.assertEqual(r['old_selected'],raw & 255)
            self.assertEqual(r['new_selected'],raw >> 4)
            self.assertEqual(r['removed_value'],raw & 15)
            self.assertEqual(r['exposed_value'],raw >> 8)
            # All 16 original bits reconstruct from new projection plus removed quartet.
            self.assertEqual((r['new_selected'] << 4)|r['removed_value'],raw)
            self.assertEqual(selected_value(r['raw'],r['old_positions']),r['old_selected'])
            self.assertEqual(r['created_raw_bits'],0)

    def test_eight_exposed_bits_discriminate_old_projection_collision(self):
        a,b=self.run_branch(0x00AB),self.run_branch(0xFFAB)
        self.assertEqual(a['old_selected'],b['old_selected'])
        self.assertNotEqual(a['new_selected'],b['new_selected'])

    def test_removed_bits_can_collide_in_new_projection(self):
        a,b=self.run_branch(0xABC0),self.run_branch(0xABCF)
        self.assertEqual(a['new_selected'],b['new_selected'])
        self.assertNotEqual(a['removed_value'],b['removed_value'])

    def test_invalid_mask_and_missing_source_rejected(self):
        args=dict(raw=0,width=16,active=list(range(8)),remove=list(range(4)),
                  expose=list(range(8,16)),source_ref='synthetic')
        changes=[dict(remove=[0,1,2]),dict(expose=list(range(7,15))),
                 dict(remove=[0,1,2,9]),dict(expose=list(range(9,17))),
                 dict(source_ref=''),dict(baseline=128),dict(width=8),
                 dict(raw=True),dict(expose=[8]*8)]
        for change in changes:
            with self.subTest(change=change),self.assertRaises(ValueError):
                remask(**(args|change))


if __name__ == '__main__':unittest.main()
