import unittest
import json
import hashlib

from tools.submask_candidate import FrozenRecord, remask, selected_value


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

    def test_return_record_and_nested_positions_are_immutable(self):
        result = self.run_branch(124)
        with self.assertRaises(TypeError):
            result["raw"] = 0
        with self.assertRaises(TypeError):
            del result["raw"]
        with self.assertRaises((AttributeError, TypeError)):
            result.update(raw=0)
        with self.assertRaises(TypeError):
            result["new_positions"][0] = 99
        with self.assertRaises((AttributeError, TypeError)):
            result["new_positions"].append(99)
        self.assertEqual(result["new_positions"], list(range(4, 16)))
        with self.assertRaises(TypeError):
            result._FrozenRecord__data["raw"] = 0
        with self.assertRaises(TypeError):
            result._FrozenRecord__data = {}

    def test_detached_edit_and_sealed_handoff(self):
        result = self.run_branch(124)
        detached = result.to_dict()
        detached["raw"] = 0
        detached["new_positions"][0] = 99
        self.assertEqual(result["raw"], 124)
        self.assertEqual(result["new_positions"], list(range(4, 16)))

        envelope = result.to_envelope()
        rehydrated = FrozenRecord.from_envelope(envelope)
        self.assertEqual(rehydrated, result)
        self.assertEqual(json.loads(envelope)["sha256"], result.sha256)
        self.assertEqual(json.loads(envelope)["sha512"], result.sha512)

        payload = json.loads(envelope)
        payload["payload"]["raw"] = 0
        tampered = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            FrozenRecord.from_envelope(tampered)

        # An attacker can recompute public hashes; schema validation must still
        # reject a payload whose declared projection no longer matches its raw word.
        payload = json.loads(envelope)
        payload["payload"]["raw"] = 0
        canonical = json.dumps(payload["payload"], sort_keys=True,
                               separators=(",", ":"), ensure_ascii=False).encode()
        payload["sha256"] = hashlib.sha256(canonical).hexdigest()
        payload["sha512"] = hashlib.sha512(canonical).hexdigest()
        forged = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                            ensure_ascii=False).encode()
        with self.assertRaisesRegex(ValueError, "selected value"):
            FrozenRecord.from_envelope(forged)

    def test_invalid_record_cannot_be_sealed(self):
        result = self.run_branch(124).to_dict()
        result["new_selected"] ^= 1
        with self.assertRaisesRegex(ValueError, "selected value"):
            FrozenRecord(result).to_envelope()

    def test_duplicate_or_malformed_envelope_rejected(self):
        result = self.run_branch(124)
        with self.assertRaisesRegex(ValueError, "duplicate JSON"):
            FrozenRecord.from_envelope(b'{"schema":"x","schema":"y"}')
        with self.assertRaisesRegex(ValueError, "bounded byte"):
            FrozenRecord.from_envelope("not bytes")

    def test_constructor_takes_immutable_snapshot_of_supplied_fields(self):
        fields = {"raw": 124, "positions": [4, 5, 6]}
        record = FrozenRecord(fields)
        fields["raw"] = 0
        fields["positions"].append(7)
        fields["extra"] = "changed after construction"
        self.assertEqual(record.to_dict(), {"raw": 124, "positions": [4, 5, 6]})


if __name__ == '__main__':unittest.main()
