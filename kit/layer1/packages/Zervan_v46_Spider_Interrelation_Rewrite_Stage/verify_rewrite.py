"""Verify the staged rewrite manifest and self-identified receipt."""
from hashlib import sha256, sha512
import json
from pathlib import Path
root=Path(__file__).resolve().parent
manifest_path=root/"MANIFEST.json"
manifest=json.loads(manifest_path.read_text())
for entry in manifest["files"]:
 data=(root/entry["path"]).read_bytes()
 assert len(data)==entry["bytes"] and sha256(data).hexdigest()==entry["sha256"] and sha512(data).hexdigest()==entry["sha512"],entry["path"]
r=json.loads((root/"REWRITE_RECEIPT.json").read_text())
id=r.pop("receipt_identity")
canonical=json.dumps(r,sort_keys=True,separators=(",",":")).encode()
assert id["bytes"]==len(canonical) and id["sha256"]==sha256(canonical).hexdigest() and id["sha512"]==sha512(canonical).hexdigest()
assert r["manifest_sha256"]==sha256(manifest_path.read_bytes()).hexdigest()
assert r["standing"]=="STAGED_REWRITE_CANDIDATE" and r["qualification_of_new_mapping"]=="NOT_PERFORMED"
print(f"PASS: {len(manifest['files'])} files; manifest, receipt, and standing verified")
