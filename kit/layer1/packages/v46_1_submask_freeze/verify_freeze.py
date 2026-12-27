import hashlib,json
from pathlib import Path
root=Path(__file__).resolve().parent
m=json.loads((root/"FREEZE_MANIFEST.json").read_text())
for x in m["files"]:
 d=(root/x["path"]).read_bytes()
 assert len(d)==x["bytes"] and hashlib.sha256(d).hexdigest()==x["sha256"] and hashlib.sha512(d).hexdigest()==x["sha512"]
r=json.loads((root/"FREEZE_RECEIPT.json").read_text()); i=r.pop("receipt_identity")
b=json.dumps(r,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()
assert i=={"bytes":len(b),"sha256":hashlib.sha256(b).hexdigest(),"sha512":hashlib.sha512(b).hexdigest()}
assert r["manifest_sha256"]==hashlib.sha256((root/"FREEZE_MANIFEST.json").read_bytes()).hexdigest()
print(f"PASS: {len(m['files'])} outer freeze payloads verified")
