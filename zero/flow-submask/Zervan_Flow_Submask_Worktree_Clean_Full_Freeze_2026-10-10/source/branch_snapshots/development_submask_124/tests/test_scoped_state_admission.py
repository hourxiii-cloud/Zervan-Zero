import json
import tempfile
import unittest
from pathlib import Path
from tools.validate_scoped_state_admission import ROOT, ROUTE, validate


class ScopedAdmissionTests(unittest.TestCase):
    def copied(self, dest):
        a=json.loads((ROOT/ROUTE).read_text()); v=json.loads((ROOT/'VERSION.json').read_text())
        for rel in [ROUTE,'VERSION.json',v['canonical_entry'],v['initiation_call'],
                    *[i['path'] for i in a['bindings']]]:
            p=dest/rel;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((ROOT/rel).read_bytes())

    def test_actual_candidate(self):
        self.assertFalse(validate()['original_modulus_recovered'])

    def test_changed_source_or_predecessor_or_checker_rejected(self):
        for rel in ['change_requests/source/TEMPORAL_RESONANCE_EQUATIONS_2026_10_09.md',
                    'tools/validate_world_box_v42_5_2.py','tools/scoped_state_math.py']:
            with self.subTest(path=rel), tempfile.TemporaryDirectory() as temp:
                d=Path(temp);self.copied(d);p=d/rel;p.write_bytes(p.read_bytes()+b'changed\n')
                with self.assertRaisesRegex(ValueError,'artifact mismatch'):validate(d)

    def test_missing_load_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);self.copied(d)
            v=json.loads((d/'VERSION.json').read_text());p=d/v['canonical_entry']
            p.write_text(p.read_text().replace('/canonical/geometry/SCOPED_STATE_MATHEMATICS.md','/missing'))
            with self.assertRaisesRegex(ValueError,'entry load missing'):validate(d)

    def test_false_recovery_claim_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);self.copied(d);p=d/ROUTE;a=json.loads(p.read_text())
            a['original_modulus_recovered']=True;p.write_text(json.dumps(a))
            with self.assertRaisesRegex(ValueError,'unsupported execution claim'):validate(d)

    def test_removed_binding_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            d=Path(temp);self.copied(d);p=d/ROUTE;a=json.loads(p.read_text())
            a['bindings'].pop();p.write_text(json.dumps(a))
            with self.assertRaisesRegex(ValueError,'binding set incomplete'):validate(d)


if __name__ == '__main__':unittest.main()
