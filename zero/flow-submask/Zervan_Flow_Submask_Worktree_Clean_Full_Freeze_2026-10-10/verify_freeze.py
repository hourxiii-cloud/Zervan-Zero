#!/usr/bin/env python3
import hashlib, json, sys
from pathlib import Path
root=Path(__file__).resolve().parent
manifest=json.loads((root/"FREEZE_MANIFEST.json").read_text())
for item in manifest["files"]:
 p=root/item["path"]
 if not p.is_file(): raise SystemExit(f"MISSING: {item['path']}")
 b=p.read_bytes()
 if len(b)!=item["bytes"] or hashlib.sha256(b).hexdigest()!=item["sha256"] or hashlib.sha512(b).hexdigest()!=item["sha512"]:
  raise SystemExit(f"MISMATCH: {item['path']}")
print(f"PASS: {len(manifest['files'])} payload files match SHA-256/SHA-512")
