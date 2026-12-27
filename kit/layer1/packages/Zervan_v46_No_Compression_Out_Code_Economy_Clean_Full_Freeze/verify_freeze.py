"""Verify all frozen bytes and the freeze receipt identity."""
from hashlib import sha256,sha512
import json
from pathlib import Path
r=Path(__file__).resolve().parent;m=r/"FREEZE_MANIFEST.json";manifest=json.loads(m.read_text())
for f in manifest["files"]:
 b=(r/f["path"]).read_bytes();assert len(b)==f["bytes"] and sha256(b).hexdigest()==f["sha256"] and sha512(b).hexdigest()==f["sha512"],f["path"]
x=json.loads((r/"FREEZE_RECEIPT.json").read_text());ident=x.pop("receipt_identity");body=json.dumps(x,sort_keys=True,separators=(",",":")).encode()
assert ident["bytes"]==len(body) and ident["sha256"]==sha256(body).hexdigest() and ident["sha512"]==sha512(body).hexdigest()
assert x["manifest_sha256"]==sha256(m.read_bytes()).hexdigest() and x["freeze_state"]=="CLEAN_FULL_FREEZE" and x["canonical"] is False
print(f"PASS: {len(manifest['files'])} frozen files; identities verified")
