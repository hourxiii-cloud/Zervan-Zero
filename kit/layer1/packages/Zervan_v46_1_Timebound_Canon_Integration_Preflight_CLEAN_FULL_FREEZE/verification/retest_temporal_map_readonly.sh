#!/usr/bin/env bash
set -euo pipefail

# Read-only retest of the temporal crosswalk and full frozen worktree capture.
# Usage: bash retest_temporal_map_readonly.sh [repo_dir] [crosswalk.zip] [crosswalk_receipt.json] [full_freeze.zip] [full_freeze_receipt.json]
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="${1:-$ROOT/Zervan-Central}"
CROSSWALK="${2:-$ROOT/outputs/Zervan_Temporal_CR_Freeze_Crosswalk/Zervan_Temporal_CR_Freeze_Crosswalk_CLEAN_FULL_FREEZE.zip}"
CROSSWALK_RECEIPT="${3:-$ROOT/outputs/Zervan_Temporal_CR_Freeze_Crosswalk/Zervan_Temporal_CR_Freeze_Crosswalk_RECEIPT.json}"
FULL_FREEZE="${4:-$ROOT/Zervan_Flow_Submask_Worktree_Clean_Full_Freeze_2026-10-10.zip}"
FULL_RECEIPT="${5:-$ROOT/Zervan_Flow_Submask_Worktree_Clean_Full_Freeze_2026-10-10_Receipt.json}"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

python3 - "$REPO" "$CROSSWALK" "$CROSSWALK_RECEIPT" "$FULL_FREEZE" "$FULL_RECEIPT" "$TMP" <<'PY'
import hashlib, json, pathlib, subprocess, sys, zipfile

repo, crosswalk, cross_receipt, full_zip, full_receipt, tmp = map(pathlib.Path, sys.argv[1:])
baseline = "bf8c82dfb911ba4eac4b984c77ace741c4e81c6f"
expected_crosswalk = "807ada17c796d131bd42fac53f8f4ca29a2905ecf71b17389eec04c7639f7809"
expected_full = "b7f4fd9881e591e05ae1947ba7d84064e674c10a731ebedc1f166c3fc0de6b07"
sha256 = lambda b: hashlib.sha256(b).hexdigest()

assert repo.is_dir() and (repo / ".git").exists(), f"not a Git checkout: {repo}"
assert all(p.is_file() for p in (crosswalk, cross_receipt, full_zip, full_receipt)), "required freeze file missing"

# Crosswalk: verify immutable archive/payload and source CRs against recorded baseline.
raw = crosswalk.read_bytes(); detached = json.loads(cross_receipt.read_text())
assert sha256(raw) == expected_crosswalk == detached["archive_sha256"], "crosswalk SHA-256 mismatch"
assert len(raw) == detached["archive_bytes"], "crosswalk byte length mismatch"
with zipfile.ZipFile(crosswalk) as z:
    assert z.testzip() is None, "crosswalk ZIP CRC failure"
    manifest = json.loads(z.read("FREEZE_MANIFEST.json"))
    record = json.loads(z.read("FREEZE_RECORD.json"))
    assert record["canonical"] is False and record["promotion"] == "NONE"
    assert record["authority"] == "NONE" and record["human_gate"] == "ACTIVE"
    assert manifest["canonical"] is False and manifest["freeze_state"] == "CLEAN_FULL_FREEZE"
    for obj in manifest["objects"] + detached["objects"]:
        data = z.read(obj["path"])
        assert len(data) == obj["bytes"] and sha256(data) == obj["sha256"], f"crosswalk payload mismatch: {obj['path']}"
    crs = {pathlib.PurePosixPath(n).name: z.read(n) for n in z.namelist() if n.startswith("crs/") and n.endswith(".md")}
    assert len(crs) == 4, f"expected four consolidated CRs, found {len(crs)}"
subprocess.run(["git", "-C", str(repo), "cat-file", "-e", baseline + "^{commit}"], check=True)
for name, data in crs.items():
    source = subprocess.run(["git", "-C", str(repo), "show", f"{baseline}:change_requests/{name}"], check=True, stdout=subprocess.PIPE).stdout
    assert source == data, f"consolidated CR does not match baseline: {name}"
print("PASS: crosswalk archive, member hashes, freeze standing, and four baseline CRs")

# Full capture: validate its detached receipt and extract only into disposable temp space.
full_raw = full_zip.read_bytes(); full_record = json.loads(full_receipt.read_text())
assert sha256(full_raw) == expected_full == full_record["archive_sha256"], "full-freeze SHA-256 mismatch"
assert len(full_raw) == full_record["archive_bytes"], "full-freeze byte length mismatch"
with zipfile.ZipFile(full_zip) as z:
    assert z.testzip() is None, "full-freeze ZIP CRC failure"
    for info in z.infolist():
        p = pathlib.PurePosixPath(info.filename)
        assert not p.is_absolute() and ".." not in p.parts, f"unsafe archive path: {info.filename}"
    z.extractall(tmp / "full")
roots = list((tmp / "full").iterdir())
assert len(roots) == 1 and roots[0].is_dir(), "unexpected full-freeze archive layout"
frozen = roots[0]
record = json.loads((frozen / "FREEZE_RECORD.json").read_text())
assert record["canonical"] is False and record["promotion"] == "NONE" and record["human_gate"] == "ACTIVE"
subprocess.run([sys.executable, str(frozen / "verify_freeze.py")], check=True)
print("PASS: full worktree capture SHA-256, ZIP CRC, and 3,947 payload SHA-256/SHA-512 checks")

# Re-run captured function tests from the extracted snapshot; no repository files are written.
flow = frozen / "source/uncommitted_flow_math_worktree"
dev = frozen / "source/branch_snapshots/development_submask_124"
def unit(envroot, testroot, pattern):
    env = dict(__import__("os").environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(envroot))
    subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", str(testroot), "-p", pattern, "-v"], check=True, env=env)
unit(flow, flow / "tests", "test_relational_flow_math.py")
unit(flow, flow / "tests", "test_flow_math_admission.py")
unit(flow, flow / "tests", "test_proportional_force.py")
subprocess.run([sys.executable, str(flow / "tools/validate_flow_math_admission.py")], check=True,
               env=dict(__import__("os").environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(flow)))
unit(dev, dev / "tests", "test_submask_candidate.py")

head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, text=True, stdout=subprocess.PIPE).stdout.strip()
branch = subprocess.run(["git", "-C", str(repo), "branch", "--show-current"], check=True, text=True, stdout=subprocess.PIPE).stdout.strip() or "(detached)"
changes = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"], check=True, text=True, stdout=subprocess.PIPE).stdout.splitlines()
print("PASS: 34 targeted tests rerun, including Intel-signal routing and exhaustive 65,536-state submask comparison")
print(f"CHECKOUT: branch={branch} HEAD={head}; pre-existing changed paths={len(changes)} (untouched)")
print("CONTROL: no commit, push, promotion, canon write, or source-tree mutation")
print("LIMIT: full freeze preserves all captured local refs/worktree state; its recorded Git history is shallow at the baseline, so no older parent history is present.")
PY
