#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path, PurePosixPath
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
SUMS = ROOT / "SHA256SUMS.txt"
REGISTER = ROOT / "ZERO_REGISTER.json"

# Independent pins for frozen component bytes. These are intentionally duplicated
# outside ZERO_REGISTER.json so a register edit cannot redefine the expected core.
COMPONENT_PINS = {
    "components/01_RevB_Protocol_Image_Freeze_R3.zip": "73c6a5b02dd28a31c363f2961e31d59aab3db54a45d97903aebad6f19b0e6ef4",
    "components/02_Azimuth_RevB_R3.zip": "d1d97fc5972eb2e57c892e100b0bc3fb36142e62fc9c7eab83f6b312fb03b188",
    "components/03_Skyfall_RevB_R2.zip": "f8432c7fd666cbc20f43bb927eab76033fb642010e6d6bddadea31cb53c740d6",
    "components/04_Honeybee_RevB_FULL_PACKAGE.zip": "19ca518e07ef45d7bb6e366995c9f115b63d595e064b21a11b4403bcdd37c907",
    "components/05_Room_Hallway_RevB.zip": "00fd7a58db731829d03ebf731f1d96384574c5e3f47b26ceff4cb061f1eb88c1",
    "components/06_Cerberus_R10_Honeybee_DataCore_RevB.zip": "52ee823891e1e549eb41c9669b5f87848fe065c57603e44fdcae860b5d621f6c",
}

# Pins for Zero governance/bootstrap documents. verify_zero.py is covered by
# SHA256SUMS.txt but is not self-pinned (a verifier cannot cryptographically
# authenticate its own replacement without an external trust anchor).
ZERO_DOC_PINS = {
    "START.md": "4aeae0a05e3329818faf6dee1e4273702851a8a4dfe5bc252baae8525ebd68ae",
    "COMPONENT_INDEX.md": "e74bd98b3e2986249a4f44467e0e006abf3863c609c049eed1e03296e647a79f",
    "PROVENANCE_GRAPH.json": "e8ed759bc8323729e933fdfcc3e26fe67ffd343460e321b1d826ffbeb7591627",
    "ZERO_REGISTER.json": "877c774d56458edccb8ca024b439049c430d198de6540c301ee49ab4053ba3d6",
}

# Room/Hallway predates strict all-file manifests. Preserve the frozen ZIP exactly,
# but explicitly pin its one known legacy unlisted metadata file so no inner file
# is silently accepted.
ROOM_LEGACY_PINS = {
    "FREEZE_RECORD.txt": "7f2d9e16925e522a818c5be4c3149a47b268489732627f4a7f8036b4e9341a52",
}


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(2)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def valid_relpath(value: str) -> bool:
    p = PurePosixPath(value)
    return bool(value) and not p.is_absolute() and ".." not in p.parts and value == p.as_posix()


def parse_sums(path: Path) -> dict[str, str]:
    if not path.is_file():
        fail(f"missing {path.name}")
    out: dict[str, str] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not raw.strip():
            continue
        try:
            expected, rel = raw.split(None, 1)
        except ValueError:
            fail(f"malformed checksum line {path.name}:{lineno}")
        rel = rel.strip().lstrip("*")
        if len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected.lower()):
            fail(f"invalid sha256 at {path.name}:{lineno}")
        if not valid_relpath(rel):
            fail(f"unsafe checksum path at {path.name}:{lineno}: {rel}")
        if rel in out:
            fail(f"duplicate checksum path: {rel}")
        out[rel] = expected.lower()
    return out


def outer_integrity() -> dict[str, str]:
    # Refuse compiled bytecode/cache artifacts anywhere in the Zero package.
    for p in ROOT.rglob("*"):
        if "__pycache__" in p.parts or (p.is_file() and p.suffix == ".pyc"):
            fail(f"compiled bytecode/cache artifact present: {p.relative_to(ROOT)}")

    expected = parse_sums(SUMS)
    actual_files = {
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("*")
        if p.is_file() and p != SUMS
    }
    missing = sorted(set(expected) - actual_files)
    extra = sorted(actual_files - set(expected))
    if missing:
        fail("outer manifest missing files: " + ", ".join(missing))
    if extra:
        fail("outer unmanifested files: " + ", ".join(extra))

    for rel, expected_hash in expected.items():
        got = sha256_file(ROOT / rel)
        if got != expected_hash:
            fail(f"outer hash mismatch {rel}: {got} != {expected_hash}")

    # Pin governance/bootstrap documents independently of the editable sums file.
    for rel, pin in ZERO_DOC_PINS.items():
        if expected.get(rel) != pin or sha256_file(ROOT / rel) != pin:
            fail(f"Zero document pin mismatch: {rel}")

    # Pin component bytes independently of register and checksum manifest.
    for rel, pin in COMPONENT_PINS.items():
        if expected.get(rel) != pin or sha256_file(ROOT / rel) != pin:
            fail(f"component pin mismatch: {rel}")

    print(f"PASS outer manifest: {len(expected)}/{len(expected)} files")
    return expected


def check_register() -> dict:
    try:
        reg = json.loads(REGISTER.read_text(encoding="utf-8"))
    except Exception as exc:
        fail(f"ZERO_REGISTER.json unreadable: {exc}")

    if reg.get("human_gate") != "AJ":
        fail("register human_gate must equal AJ")
    if reg.get("authority") != "AJ sole Human Gate":
        fail("register authority mismatch")
    if reg.get("canon_promotion") is not False:
        fail("register canon_promotion must be false")
    if reg.get("candidate_status") != "ASSEMBLED — pending Human Gate Zero freeze":
        fail("register candidate_status mismatch")
    if reg.get("table") != ["Seat B", "Seat C"]:
        fail("register Table mismatch")
    if reg.get("gemini") != "No Seat":
        fail("register Gemini seat mismatch")

    comps = reg.get("components")
    if not isinstance(comps, list) or len(comps) != len(COMPONENT_PINS):
        fail("register component set/count mismatch")
    seen: set[str] = set()
    for item in comps:
        if not isinstance(item, dict):
            fail("register component entry must be an object")
        rel = item.get("file")
        got_hash = item.get("sha256")
        if rel in seen:
            fail(f"register duplicate component: {rel}")
        seen.add(rel)
        if rel not in COMPONENT_PINS:
            fail(f"register unknown component: {rel}")
        if got_hash != COMPONENT_PINS[rel]:
            fail(f"register component hash mismatch: {rel}")
    if seen != set(COMPONENT_PINS):
        fail("register component set mismatch")

    print("PASS register governance: AJ sole Human Gate · canon_promotion=false")
    return reg


def safe_extract(zp: Path, dest: Path) -> None:
    with zipfile.ZipFile(zp) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            fail(f"duplicate ZIP member name in {zp.name}")
        bad_crc = z.testzip()
        if bad_crc:
            fail(f"CRC failure {zp.name}::{bad_crc}")
        for info in z.infolist():
            name = info.filename.rstrip("/")
            if not name:
                continue
            if not valid_relpath(name):
                fail(f"unsafe ZIP member {zp.name}::{info.filename}")
        z.extractall(dest)


def strict_inner_manifest(
    zp: Path,
    manifest_rel: str,
    legacy_pins: dict[str, str] | None = None,
) -> None:
    legacy_pins = legacy_pins or {}
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        safe_extract(zp, td)
        manifest_path = td / manifest_rel
        if not manifest_path.is_file():
            fail(f"{zp.name}: missing {manifest_rel}")
        inner = parse_sums(manifest_path)
        base = manifest_path.parent

        # Manifest paths are interpreted exactly relative to the manifest's directory.
        expected_root_paths: dict[str, str] = {}
        for rel, h in inner.items():
            exact = (base / rel).relative_to(td).as_posix()
            expected_root_paths[exact] = h
        for rel, h in legacy_pins.items():
            exact = (base / rel).relative_to(td).as_posix()
            if exact in expected_root_paths:
                fail(f"{zp.name}: legacy pin duplicates manifest entry {rel}")
            expected_root_paths[exact] = h

        manifest_root_rel = manifest_path.relative_to(td).as_posix()
        allowed = set(expected_root_paths) | {manifest_root_rel}
        actual = {
            p.relative_to(td).as_posix()
            for p in td.rglob("*")
            if p.is_file()
        }
        missing = sorted(allowed - actual)
        extra = sorted(actual - allowed)
        if missing:
            fail(f"{zp.name}: inner missing files: {', '.join(missing)}")
        if extra:
            fail(f"{zp.name}: inner unmanifested files: {', '.join(extra)}")
        for rel, h in expected_root_paths.items():
            got = sha256_file(td / rel)
            if got != h:
                fail(f"{zp.name}: inner hash mismatch {rel}")
        print(f"PASS strict inner manifest: {zp.name}")


def run_child_verifier(zp: Path) -> None:
    with tempfile.TemporaryDirectory() as td_s:
        td = Path(td_s)
        safe_extract(zp, td)
        verifiers = sorted(td.rglob("verify.py"))
        if len(verifiers) != 1:
            fail(f"{zp.name}: expected exactly one verify.py, found {len(verifiers)}")
        verifier = verifiers[0]
        package_root = verifier.parent.resolve()
        launcher = (
            "import runpy,sys; "
            f"sys.path.insert(0,{str(package_root)!r}); "
            f"sys.argv=[{str(verifier)!r}]; "
            f"runpy.run_path({str(verifier)!r},run_name='__main__')"
        )
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        # -I isolates user/site/environment import paths; -B prevents bytecode writes.
        cp = subprocess.run(
            [sys.executable, "-I", "-B", "-c", launcher],
            cwd=package_root,
            env=env,
            text=True,
            capture_output=True,
        )
        if cp.returncode != 0:
            if cp.stdout:
                print(cp.stdout)
            if cp.stderr:
                print(cp.stderr, file=sys.stderr)
            fail(f"{zp.name}: child verifier exit {cp.returncode}")
        print(f"PASS isolated child verifier (-I -B): {zp.name}")


def main() -> int:
    print("ZERVAN ZERO verifier")
    print("Baseline: Genesis vTemporal.51.1.0 · Rev-B · GPU Functional Baseline")

    outer_integrity()
    reg = check_register()

    # CRC-check all component ZIPs after the independently pinned outer hashes.
    for rel in COMPONENT_PINS:
        zp = ROOT / rel
        with zipfile.ZipFile(zp) as z:
            bad = z.testzip()
            if bad:
                fail(f"component CRC failure {rel}::{bad}")
        print(f"PASS component bytes/CRC: {rel}")

    strict_inner_manifest(
        ROOT / "components/01_RevB_Protocol_Image_Freeze_R3.zip",
        "SHA256SUMS.txt",
    )
    strict_inner_manifest(
        ROOT / "components/05_Room_Hallway_RevB.zip",
        "SHA256SUMS.txt",
        legacy_pins=ROOM_LEGACY_PINS,
    )
    strict_inner_manifest(
        ROOT / "components/06_Cerberus_R10_Honeybee_DataCore_RevB.zip",
        "ZERVAN_Cerberus_R10_Honeybee_DataCore_RevB_FULL_CLEAN_FREEZE/SHA256SUMS.txt",
    )

    for rel in (
        "components/02_Azimuth_RevB_R3.zip",
        "components/03_Skyfall_RevB_R2.zip",
        "components/04_Honeybee_RevB_FULL_PACKAGE.zip",
    ):
        run_child_verifier(ROOT / rel)

    print("ZERO CORE: PASS")
    print(f"Canon promotion: {reg['canon_promotion']}. Human Gate: {reg['human_gate']} (sole authority).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
