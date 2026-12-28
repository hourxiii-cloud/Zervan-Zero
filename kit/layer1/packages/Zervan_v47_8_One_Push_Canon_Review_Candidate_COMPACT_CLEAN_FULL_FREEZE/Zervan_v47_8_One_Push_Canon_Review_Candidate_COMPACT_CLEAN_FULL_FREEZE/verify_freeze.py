#!/usr/bin/env python3
from pathlib import Path
import hashlib,json,zipfile
r=Path(__file__).resolve().parent;m=json.loads((r/"FREEZE_MANIFEST.json").read_text())
for x in m["members"]:
 p=r/x["path"];b=p.read_bytes();assert len(b)==x["bytes"] and hashlib.sha256(b).hexdigest()==x["sha256"] and hashlib.sha512(b).hexdigest()==x["sha512"]
 if p.suffix==".zip":
  with zipfile.ZipFile(p) as z:assert z.testzip() is None
with zipfile.ZipFile(r.with_suffix(".zip")) as z:assert z.testzip() is None
print("PASS: freeze hashes, sizes, and candidate ZIP CRC.")
