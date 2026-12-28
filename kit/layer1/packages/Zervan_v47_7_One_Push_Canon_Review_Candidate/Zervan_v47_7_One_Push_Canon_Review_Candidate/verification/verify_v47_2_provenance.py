#!/usr/bin/env python3
"""Find the exact v47.2 acoustic freeze nested in the preserved parent chain."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
receipt = json.loads((ROOT / "EVIDENCE/Zervan_v47_2_Acoustic_Cavern_Clean_Full_Freeze_RECEIPT.json").read_text())
outer_parent = ROOT / "EVIDENCE/Zervan_v47_6_One_Push_Canon_Review_Candidate.zip"
data = outer_parent.read_bytes()

def extract_named(zdata: bytes, suffix: str) -> bytes:
    with zipfile.ZipFile(BytesIO(zdata)) as z:
        assert z.testzip() is None
        matches = [name for name in z.namelist() if name.endswith(suffix)]
        assert len(matches) == 1, f"expected one member ending {suffix!r}, found {len(matches)}"
        return z.read(matches[0])

data = extract_named(data, "Zervan_v47_5_One_Push_Canon_Review_Candidate_PREVIOUS.zip")
data = extract_named(data, "Zervan_v47_3_One_Push_Review_Handoff_Candidate.zip")
data = extract_named(data, receipt["archive_name"])
assert len(data) == receipt["archive_bytes"]
assert sha256(data).hexdigest() == receipt["archive_sha256"]
with zipfile.ZipFile(BytesIO(data)) as z:
    assert z.testzip() is None
print("PASS: v47.2 freeze archive is present in the immutable parent chain.")
print("PASS: nested archive bytes match the v47.2 detached freeze receipt.")
