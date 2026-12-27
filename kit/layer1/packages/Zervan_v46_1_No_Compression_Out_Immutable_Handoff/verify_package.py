import hashlib, json
from pathlib import Path
root=Path(__file__).resolve().parent
manifest=json.loads((root/"MANIFEST.json").read_text())
for item in manifest["files"]:
    data=(root/item["path"]).read_bytes()
    assert len(data)==item["bytes"] and hashlib.sha256(data).hexdigest()==item["sha256"]
    assert hashlib.sha512(data).hexdigest()==item["sha512"]
receipt=json.loads((root/"OPTIMIZATION_RECEIPT.json").read_text())
identity=receipt.pop("receipt_identity")
body=json.dumps(receipt, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
assert identity["bytes"]==len(body) and identity["sha256"]==hashlib.sha256(body).hexdigest()
assert identity["sha512"]==hashlib.sha512(body).hexdigest()
assert receipt["manifest_sha256"]==hashlib.sha256((root/"MANIFEST.json").read_bytes()).hexdigest()
print(f"PASS: {len(manifest['files'])} files; content and receipt verified")
