import tempfile
import unittest
from pathlib import Path
from intake_utils import IntakeObject, SourceChangedError, IntakeError
from human_gate import evaluate_gate, GateDenied


class IntakeTests(unittest.TestCase):
    def test_memory_bytes_hash_and_stream(self):
        item=IntakeObject.from_bytes(b"abc",display_name="x.bin")
        with item.verified_stream() as f:self.assertEqual(f.read(),b"abc")

    def test_path_hash_and_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"x.txt";p.write_bytes(b"before")
            item=IntakeObject.from_path(p)
            with item.verified_stream() as f:self.assertEqual(f.read(),b"before")
            p.write_bytes(b"after!")
            with self.assertRaises(SourceChangedError):
                with item.verified_stream() as f:f.read()

    def test_declared_hash_tampering_is_detected_before_yield(self):
        good=IntakeObject.from_bytes(b"source",display_name="x")
        with self.assertRaises(IntakeError):
            IntakeObject(good.object_id,good.display_name,None,None,good.media_type,
                         good.byte_length,"0"*64,good.sha512_hex,_payload=b"source")

    def test_nested_control_inputs_are_immutable(self):
        source={"nested":{"values":[1,2]}}
        item=IntakeObject.from_bytes(b"x",display_name="x",control_inputs=source)
        source["nested"]["values"].append(3)
        self.assertEqual(item.control_inputs["nested"]["values"],(1,2))
        with self.assertRaises(TypeError):item.control_inputs["new"]=1


def decision(**changes):
    value={"decision_id":"d1","decision":"APPROVE","actor_id":"human:7",
           "issued_at":"2026-10-10T10:00:00+00:00","not_before":"2026-10-10T10:00:00+00:00",
           "expires_at":"2026-10-10T11:00:00+00:00","action":"CLEAN_ROOM_INGEST",
           "room_id":"room:a","object_ids":["sha256:abc"],"purpose":"bounded intake",
           "one_time":True}
    value.update(changes);return value


class HumanGateTests(unittest.TestCase):
    def check(self,d=None,**kw):
        defaults=dict(action="CLEAN_ROOM_INGEST",room_id="room:a",object_ids=["sha256:abc"],
                      purpose="bounded intake",now="2026-10-10T10:30:00+00:00")
        defaults.update(kw);return evaluate_gate(d or decision(),**defaults)

    def test_approved_scoped_decision_only_covers_request(self):
        result=self.check();self.assertEqual(result["execution"],"NOT PERFORMED")
        self.assertEqual(result["actor_authenticity"],"NOT VERIFIED")

    def test_active_gate_is_not_approval(self):
        with self.assertRaises(GateDenied):self.check(decision(decision="PENDING"))

    def test_each_action_requires_matching_approval(self):
        for action in ("CLEAN_ROOM_OPEN","CLEAN_ROOM_EXPORT","FLASH_OVERRIDE"):
            with self.subTest(action=action),self.assertRaises(GateDenied):self.check(action=action)

    def test_scope_mismatch_expiry_and_replay_block(self):
        for args,record,consumed in [
          ({"room_id":"room:b"},decision(),()),
          ({"purpose":"different"},decision(),()),
          ({"now":"2026-10-10T11:00:00+00:00"},decision(),()),
          ({},decision(),("d1",))]:
            with self.subTest(args=args,consumed=consumed),self.assertRaises(GateDenied):
                self.check(record,consumed=consumed,**args)

    def test_naive_time_and_incomplete_receipt_block(self):
        with self.assertRaises(GateDenied):self.check(decision(not_before="2026-10-10T10:00:00"))
        d=decision();d.pop("purpose")
        with self.assertRaises(GateDenied):self.check(d)


if __name__=="__main__":unittest.main()
