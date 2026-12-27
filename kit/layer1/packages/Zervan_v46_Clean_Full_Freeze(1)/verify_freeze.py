"""Verify the clean-freeze manifest and receipt after extraction."""
from hashlib import sha256, sha512
import json
from pathlib import Path
root=Path(__file__).resolve().parent
manifest=json.loads((root/"FREEZE_MANIFEST.json").read_text())
for entry in manifest["files"]:
 data=(root/entry["path"]).read_bytes()
 assert len(data)==entry["bytes"] and sha256(data).hexdigest()==entry["sha256"] and sha512(data).hexdigest()==entry["sha512"],entry["path"]
r=json.loads((root/"FREEZE_RECEIPT.json").read_text())
id=r.pop("receipt_identity")
canonical=json.dumps(r,sort_keys=True,separators=(",",":")).encode()
assert id["bytes"]==len(canonical) and id["sha256"]==sha256(canonical).hexdigest() and id["sha512"]==sha512(canonical).hexdigest()
assert r["manifest_sha256"]==sha256((root/"FREEZE_MANIFEST.json").read_bytes()).hexdigest()
assert r["freeze_state"]=="CLEAN_FULL_FREEZE" and r["canonical"] is False
print(f"PASS: {len(manifest['files'])} frozen files; manifest and receipt verified")
