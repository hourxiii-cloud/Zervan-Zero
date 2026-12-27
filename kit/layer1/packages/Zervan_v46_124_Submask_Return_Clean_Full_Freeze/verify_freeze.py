import hashlib, json, sys
from pathlib import Path
root=Path(__file__).resolve().parent
manifest=json.loads((root/"FREEZE_MANIFEST.json").read_text())
for item in manifest["files"]:
    p=root/item["path"]
    data=p.read_bytes()
    assert len(data)==item["bytes"], item["path"]
    assert hashlib.sha256(data).hexdigest()==item["sha256"], item["path"]
    assert hashlib.sha512(data).hexdigest()==item["sha512"], item["path"]
print(f"PASS: {len(manifest['files'])} frozen payload files match SHA-256/SHA-512")
