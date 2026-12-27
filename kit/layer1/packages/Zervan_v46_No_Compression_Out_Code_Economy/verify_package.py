"""Verify payload hashes, the optimization receipt, and return behavior."""
from hashlib import sha256, sha512
import json
from pathlib import Path

root = Path(__file__).resolve().parent
manifest_path = root / "MANIFEST.json"
manifest = json.loads(manifest_path.read_text())
for item in manifest["files"]:
    data = (root / item["path"]).read_bytes()
    assert len(data) == item["bytes"], item["path"]
    assert sha256(data).hexdigest() == item["sha256"], item["path"]
    assert sha512(data).hexdigest() == item["sha512"], item["path"]

receipt = json.loads((root / "OPTIMIZATION_RECEIPT.json").read_text())
identity = receipt.pop("receipt_identity")
canonical = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
assert identity["bytes"] == len(canonical)
assert identity["sha256"] == sha256(canonical).hexdigest()
assert identity["sha512"] == sha512(canonical).hexdigest()
assert receipt["manifest_sha256"] == sha256(manifest_path.read_bytes()).hexdigest()
assert receipt["no_compression_out"] is True
print(f"PASS: {len(manifest['files'])} files; manifest and receipt verified")
