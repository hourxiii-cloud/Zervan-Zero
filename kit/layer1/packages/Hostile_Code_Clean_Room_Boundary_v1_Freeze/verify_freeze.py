#!/usr/bin/env python3
import hashlib,json,sys
from pathlib import Path
r=Path(sys.argv[1] if len(sys.argv)>1 else '.')
m=json.loads((r/'FREEZE_MANIFEST.json').read_text())
for n,v in m['files'].items():
 b=(r/n).read_bytes();assert len(b)==v['bytes'],n+' length mismatch';assert hashlib.sha256(b).hexdigest()==v['sha256'],n+' sha256 mismatch';assert hashlib.sha512(b).hexdigest()==v['sha512'],n+' sha512 mismatch'
x=json.loads((r/'FREEZE_RECEIPT.json').read_text());h=x.pop('receipt_identity_sha256')
assert hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()==h
assert x['manifest_sha256']==hashlib.sha256((r/'FREEZE_MANIFEST.json').read_bytes()).hexdigest()
assert x['canonical'] is False and x['qualification']=='NOT_QUALIFIED'
print('PASS: payload hashes, receipt binding, and noncanonical qualification state')
