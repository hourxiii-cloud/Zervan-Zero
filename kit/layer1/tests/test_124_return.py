import json, sys, unittest, hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"implementation"))
from tools.submask_candidate import remask, FrozenRecord

class ReturnBoundaryTests(unittest.TestCase):
 def make(self, raw=124):
  return remask(raw,16,list(range(8)),list(range(4)),list(range(8,16)),"fixture:raw-124")
 def test_projection_reconstructs(self):
  r=self.make()
  self.assertEqual((r["new_selected"],r["removed_value"],r["exposed_value"]),(7,12,0))
  self.assertEqual((r["new_selected"]<<4)|r["removed_value"],124)
  self.assertEqual(r["created_raw_bits"],0)
 def test_record_and_nested_positions_are_immutable(self):
  r=self.make()
  with self.assertRaises(TypeError): r["raw"]=0
  with self.assertRaises(TypeError): r["new_positions"][0]=9
  detached=r.to_dict(); detached["raw"]=0; detached["new_positions"][0]=9
  self.assertEqual((r["raw"],r["new_positions"][0]),(124,4))
 def test_handoff_checks_digest_and_semantics(self):
  r=self.make(); env=r.to_envelope()
  self.assertEqual(FrozenRecord.from_envelope(env),r)
  d=json.loads(env); d["payload"]["raw"]=0
  b=json.dumps(d,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
  with self.assertRaisesRegex(ValueError,"digest mismatch"): FrozenRecord.from_envelope(b)
  d=json.loads(env); d["payload"]["raw"]=0
  body=json.dumps(d["payload"],sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
  d["sha256"]=hashlib.sha256(body).hexdigest(); d["sha512"]=hashlib.sha512(body).hexdigest()
  with self.assertRaisesRegex(ValueError,"selected value"): FrozenRecord.from_envelope(json.dumps(d,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode())

if __name__=="__main__": unittest.main(verbosity=2)
