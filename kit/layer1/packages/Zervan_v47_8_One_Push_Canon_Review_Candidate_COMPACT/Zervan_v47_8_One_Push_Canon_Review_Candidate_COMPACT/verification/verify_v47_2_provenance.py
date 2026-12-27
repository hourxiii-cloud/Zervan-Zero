#!/usr/bin/env python3
"""Verify v47.2 provenance through the complete immutable v47.7 parent ZIP."""
from hashlib import sha256, sha512
from io import BytesIO
import json
from pathlib import Path
import zipfile
ROOT = Path(__file__).resolve().parents[1]
parent_path = ROOT / "EVIDENCE/Zervan_v47_7_One_Push_Canon_Review_Candidate.zip"
parent_bytes = parent_path.read_bytes()
parent_receipt = json.loads((ROOT / "EVIDENCE/Zervan_v47_7_One_Push_Canon_Review_Candidate_RECEIPT.json").read_text())
assert len(parent_bytes) == parent_receipt["archive_bytes"]
assert sha256(parent_bytes).hexdigest() == parent_receipt["archive_sha256"]
assert sha512(parent_bytes).hexdigest() == parent_receipt["archive_sha512"]

def read_suffix(data: bytes, suffix: str) -> bytes:
    with zipfile.ZipFile(BytesIO(data)) as z:
        assert z.testzip() is None
        matches = [n for n in z.namelist() if n.endswith(suffix)]
        assert len(matches) == 1, f"expected one {suffix!r}, found {len(matches)}"
        return z.read(matches[0])

with zipfile.ZipFile(BytesIO(parent_bytes)) as z:
    assert z.testzip() is None
    manifest_bytes = read_suffix(parent_bytes, "/MANIFEST.json")
    parent_manifest = json.loads(manifest_bytes)
    evid = {x["path"]: x for x in parent_manifest["evidence"]}
    def verified_evidence(path: str) -> bytes:
        item = evid[path]
        data = read_suffix(parent_bytes, "/" + path)
        assert len(data) == item["bytes"]
        assert sha256(data).hexdigest() == item["sha256"]
        assert sha512(data).hexdigest() == item["sha512"]
        return data
    parent46 = verified_evidence("EVIDENCE/Zervan_v47_6_One_Push_Canon_Review_Candidate.zip")
    v472_receipt_bytes = verified_evidence("EVIDENCE/Zervan_v47_2_Acoustic_Cavern_Clean_Full_Freeze_RECEIPT.json")
    verified_evidence("EVIDENCE/Zervan_v47_2_Acoustic_Cavern_Clean_Full_Freeze_FREEZE_RECORD.json")

v472_receipt = json.loads(v472_receipt_bytes)
data = read_suffix(parent46, "Zervan_v47_5_One_Push_Canon_Review_Candidate_PREVIOUS.zip")
data = read_suffix(data, "Zervan_v47_3_One_Push_Review_Handoff_Candidate.zip")
data = read_suffix(data, v472_receipt["archive_name"])
assert len(data) == v472_receipt["archive_bytes"]
assert sha256(data).hexdigest() == v472_receipt["archive_sha256"]
with zipfile.ZipFile(BytesIO(data)) as z:
    assert z.testzip() is None
print("PASS: v47.7 parent archive and receipt hashes verified.")
print("PASS: v47.2 source receipt/record and v47.6 ancestor verified within v47.7.")
print("PASS: original v47.2 freeze bytes match the detached receipt through nested ancestry.")
