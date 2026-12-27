#!/usr/bin/env python3
"""Validate all files in this review package against its generated manifest."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "MANIFEST.json").read_text())

for item in MANIFEST["members"]:
    path = ROOT / item["path"]
    data = path.read_bytes()
    assert len(data) == item["bytes"], f"size mismatch: {item['path']}"
    assert hashlib.sha256(data).hexdigest() == item["sha256"], f"SHA-256 mismatch: {item['path']}"

for item in MANIFEST["evidence"]:
    path = ROOT / item["path"]
    data = path.read_bytes()
    assert len(data) == item["bytes"], f"evidence size mismatch: {item['path']}"
    assert hashlib.sha256(data).hexdigest() == item["sha256"], f"evidence SHA-256 mismatch: {item['path']}"
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            assert archive.testzip() is None, f"nested ZIP CRC failure: {item['path']}"

with zipfile.ZipFile(ROOT.with_suffix(".zip")) as archive:
    assert archive.testzip() is None, "outer ZIP CRC failure"

print("PASS: manifest hashes and byte counts match.")
print("PASS: nested evidence ZIPs and outer package ZIP pass CRC checks.")
