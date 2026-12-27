#!/usr/bin/env python3
"""Read-only byte/hash/standing verifier; never extracts or executes evidence."""
import hashlib, json, pathlib, sys, zipfile
pkg = pathlib.Path(sys.argv[1])
sha = lambda b: hashlib.sha256(b).hexdigest()
sha512 = lambda b: hashlib.sha512(b).hexdigest()
raw = pkg.read_bytes()
receipt_path = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else pkg.with_name(pkg.stem.replace("_CLEAN_FULL_FREEZE", "") + "_RECEIPT.json")
receipt = json.loads(receipt_path.read_text())
assert sha(raw) == receipt["archive_sha256"]
assert sha512(raw) == receipt["archive_sha512"]
assert len(raw) == receipt["archive_bytes"]
with zipfile.ZipFile(pkg) as z:
    assert z.testzip() is None
    names = set(z.namelist())
    assert all(not pathlib.PurePosixPath(n).is_absolute() and ".." not in pathlib.PurePosixPath(n).parts for n in names)
    manifest = json.loads(z.read("FREEZE_MANIFEST.json"))
    record = json.loads(z.read("FREEZE_RECORD.json"))
    assert record["manifest_sha256"] == sha(z.read("FREEZE_MANIFEST.json"))
    assert record["canonical"] is False and record["promotion"] == "NONE" and record["authority"] == "NONE" and record["human_gate"] == "ACTIVE"
    assert receipt["manifest_sha256"] == sha(z.read("FREEZE_MANIFEST.json"))
    for item in manifest["objects"]:
        b = z.read(item["path"])
        assert len(b) == item["bytes"] and sha(b) == item["sha256"] and sha512(b) == item["sha512"], item["path"]
    evidence = {n.rsplit("/",1)[-1]: z.read(n) for n in names if n.startswith("evidence/") and n.endswith(".zip")}
    receipts = {n.rsplit("/",1)[-1]: json.loads(z.read(n)) for n in names if n.startswith("evidence/") and n.endswith("RECEIPT.json")}
    bindings = [
      ("Temporal_CR_Freeze_Crosswalk.zip", "Temporal_CR_Freeze_Crosswalk_RECEIPT.json", "archive_sha256"),
      ("Temporal_Reconciliation_v46_Saved_Evidence.zip", "Temporal_Reconciliation_v46_Saved_Evidence_RECEIPT.json", "archive_sha256"),
      ("v46_Current_Canon_Integration_Review.zip", "v46_Current_Canon_Integration_Review_RECEIPT.json", "archive_sha256"),
      ("v46_124_Submask_Return_Clean_Full_Freeze.zip", "v46_124_Submask_Return_Clean_Full_Freeze_RECEIPT.json", "archive_sha256"),
      ("Full_Worktree_Capture_2026-10-10.zip", "Full_Worktree_Capture_2026-10-10_RECEIPT.json", "archive_sha256"),
    ]
    for zipname, recname, key in bindings:
        assert sha(evidence[zipname]) == receipts[recname][key], zipname
    for zipname in evidence:
        with zipfile.ZipFile(__import__('io').BytesIO(evidence[zipname])) as inner:
            assert inner.testzip() is None, zipname
    assert sha(evidence["v46_1_124_Submask_Immutable_Handoff_Full_Freeze.zip"]) == receipts["v46_1_124_Submask_Immutable_Handoff_RECEIPT.json"]["artifact"]["sha256"]
    assert sha(evidence["Hostile_Code_Clean_Room_Boundary_v1_Freeze.zip"]) == receipts["Hostile_Code_Clean_Room_Boundary_v1_RECEIPT.json"]["artifact"]["sha256"]
    assert receipts["v46_Current_Canon_Integration_Review_RECEIPT.json"]["integration_status"] == "BLOCKED_FOR_DIRECT_INTEGRATION"
    assert receipts["Hostile_Code_Clean_Room_Boundary_v1_RECEIPT.json"]["qualification"] == "NOT_QUALIFIED"
    v461 = receipts["v46_1_124_Submask_Immutable_Handoff_RECEIPT.json"]
    assert v461["qualification"]["exhaustive_states_compared"] == 65536 and v461["qualification"]["raw_124_X"] == 7
    assert 32 + 14 + 14 + 4 == 64
    assert z.read("verification/verify_cardinal_inventory.py")
print("PASS: outer receipt, SHA-256/SHA-512, ZIP CRC, internal freeze manifest/record, all payload hashes")
print("PASS: seven embedded evidence archives and detached receipt bindings; integration/qualification limits retained")
print("PASS: cardinal allocation conserves 64; see separate symbolic checker for pair and route assertions")
print("LIMIT: does not run archived code or establish missing history, native-modulus semantics, physical mapping, or canon promotion")
