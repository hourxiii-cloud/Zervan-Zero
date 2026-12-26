"""Verify manifest and receipt identities for an extracted candidate package."""
from hashlib import sha256, sha512
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
manifest = json.loads((ROOT / "MANIFEST.json").read_text())
for entry in manifest["files"]:
    path = ROOT / entry["path"]
    payload = path.read_bytes()
    assert len(payload) == entry["bytes"], entry["path"]
    assert sha256(payload).hexdigest() == entry["sha256"], entry["path"]
    assert sha512(payload).hexdigest() == entry["sha512"], entry["path"]

receipt = json.loads((ROOT / "QUALIFICATION_RECEIPT.json").read_text())
identity = receipt.pop("receipt_identity")
canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
assert identity["sha256"] == sha256(canonical).hexdigest()
assert identity["sha512"] == sha512(canonical).hexdigest()
assert identity["bytes"] == len(canonical)
assert receipt["manifest_sha256"] == sha256((ROOT / "MANIFEST.json").read_bytes()).hexdigest()
assert receipt["candidate_status"] == "CANDIDATE_NOT_CANON"
assert receipt["publication"] == "NOT_PERFORMED"
print(f"PASS: {len(manifest['files'])} manifested files; receipt identity and candidate status verified")
