from hashlib import sha256, sha512
from pathlib import Path
import json
root = Path(__file__).resolve().parent
manifest = json.loads((root / 'MANIFEST.json').read_text())
for item in manifest['files']:
    data = (root / item['path']).read_bytes()
    assert len(data) == item['bytes'], item['path']
    assert sha256(data).hexdigest() == item['sha256'], item['path']
    assert sha512(data).hexdigest() == item['sha512'], item['path']
record = json.loads((root / 'INTEGRATION_RECORD.json').read_text())
assert record['manifest_sha256'] == sha256((root / 'MANIFEST.json').read_bytes()).hexdigest()
assert record['integration_status'] == 'BLOCKED_FOR_DIRECT_INTEGRATION'
assert record['canonical'] is False
assert record['repository_mutation'] == 'NONE'
print(f"PASS: {len(manifest['files'])} payloads; manifest, record, and noncanonical status verified")
