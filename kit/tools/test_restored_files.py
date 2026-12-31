#!/usr/bin/env python3
"""The 52 Central files put back, 48 on 2026-12-29 and 4 on 2026-12-31 (kit/RESTORED_FILES.tsv): each is Central's file, and those that can be used are used.

    python3 -I -B kit/tools/test_restored_files.py [<assembled layer>]      # started by verify_slim.py

Putting them back restores Central's layout. It adds no behavior: nothing in Zero reads these files except these checks, and
no check compares a live record with the three schemas. That is the later rewiring.
The two scripts among them, `make s5 002.py` and staged/v47.8_abcd/assemble_abcd.py, are compared as bytes and never run or
imported. The v47.8 freeze is joined here in memory instead. Every check is then repeated on damaged copies, where it must fail."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]
AZIMUTH = "candidate/azimuth/CR-001/qualified/"
SKYFALL = "candidate/skyfall/v48.1.3/skyfall_buffer_leap_clean_frozen_v48_1_3/"
FREEZE = "staged/v47.8_abcd/"
PART = "packages/Zervan_v47_8_GitHub_Upload_{}/Zervan_v47_8_FREEZE.part.{}"
MANIFESTS = {AZIMUTH + "rev1/SHA256SUMS": 1, AZIMUTH + "rev2/AZIMUTH_CR001_REV2/MANIFEST.sha256": 3, AZIMUTH + "rev3/MANIFEST.sha256": 2,
             SKYFALL + "MANIFEST.sha256": 13, SKYFALL + "DIRECTORY_RECEIPT.sha256": 1}
SCHEMAS = ("schemas/activation/evidence_ceiling_semantic_enforcement.schema.json",
           "schemas/activation/human_gate_authority_semantic_enforcement.schema.json",
           "schemas/integrity/historical_fidelity_proof.schema.json")
COUNT = 52


def rows() -> list[list[str]]:
    lines = (KIT / "RESTORED_FILES.tsv").read_text(encoding="utf-8").splitlines()
    return [l.split("\t")[:5] for l in lines[1:]]


def exact(root: Path, listed: list[list[str]]) -> str:
    """Every listed file is a regular file with Central's mode, size, SHA-256 and Git object ID."""
    if len(listed) != COUNT or len({r[0] for r in listed}) != COUNT:
        return f"{len(listed)} files listed, expected {COUNT}"
    for path, mode, size, digest, blob in listed:
        p = root / path
        if not os.path.lexists(p):
            return f"missing: {path}"
        st = p.lstat()
        if not stat.S_ISREG(st.st_mode):
            return f"not a regular file: {path}"
        if ("100755" if st.st_mode & 0o100 else "100644") != mode:
            return f"mode differs: {path}"
        data = p.read_bytes()
        if (str(len(data)), hashlib.sha256(data).hexdigest(), hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()) != (size, digest, blob):
            return f"content differs: {path}"
    return ""


def manifests(root: Path) -> str:
    """Azimuth rev1 to rev3 and Skyfall: every line of each set's own manifest."""
    for name, count in MANIFESTS.items():
        lines = [l for l in (root / name).read_text(encoding="utf-8").splitlines() if l.strip()]
        if len(lines) != count:
            return f"{name}: {len(lines)} lines, expected {count}"
        for line in lines:
            digest, file = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line).groups()
            p = (root / name).parent / file
            if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != digest:
                return f"{name}: {file}"
    return ""


def skyfall(root: Path) -> str:
    """The Skyfall checker, run in its own folder, prints exactly the recorded output."""
    cp = subprocess.run([sys.executable, "-I", "-B", "validate_buffer_leap.py"], cwd=root / SKYFALL, text=True, capture_output=True, timeout=300)
    if cp.returncode != 0:
        return f"Skyfall checker exit {cp.returncode}"
    want = json.loads((root / SKYFALL / "validation_output.json").read_text(encoding="utf-8"))
    return "" if json.loads(cp.stdout) == want and want["status"] == "PASS" else "Skyfall checker output differs from the record"


def freeze(root: Path) -> str:
    """The four v47.8 parts, joined in memory in the recorded order, are the frozen archive. Part A is the restored file."""
    m, receipt = (json.loads((root / FREEZE / n).read_text(encoding="utf-8")) for n in ("ASSEMBLY_MANIFEST.json", "FREEZE_RECEIPT.json"))
    if [p["job"] for p in m["parts"]] != list("ABCD") or [p["order"] for p in m["parts"]] != sorted(p["order"] for p in m["parts"]):
        return "v47.8: the manifest does not list parts A to D in order"
    s256, s512, size = hashlib.sha256(), hashlib.sha512(), 0
    for p in m["parts"]:
        j = p["job"]
        data = (root / (FREEZE + "Zervan_v47_8_FREEZE.part.A" if j == "A" else PART.format(j, j))).read_bytes()
        if (len(data), hashlib.sha256(data).hexdigest()) != (p["bytes"], p["sha256"]):
            return f"v47.8: part {j} differs from the manifest"
        s256.update(data), s512.update(data)
        size += len(data)
    got = (size, s256.hexdigest(), s512.hexdigest())
    if got != (m["final_bytes"], m["final_sha256"], m["final_sha512"]) or got != (receipt["bytes"], receipt["sha256"], receipt["sha512"]):
        return "v47.8: the joined archive differs from the manifest or the receipt"
    return ""


def documents(root: Path) -> str:
    """Every restored JSON file loads. The three schemas are sound: declared, and every required name and $ref resolves.
    This is a structural check with the standard library. It does not compare any live record with the schemas."""
    for path in (r[0] for r in rows()):
        if path.endswith(".json"):
            try:
                json.loads((root / path).read_text(encoding="utf-8"))
            except ValueError:
                return f"not JSON: {path}"
    for path in SCHEMAS:
        whole = json.loads((root / path).read_text(encoding="utf-8"))
        if whole.get("$schema") != "https://json-schema.org/draft/2020-12/schema" or whole.get("$id") != "zervan://" + path:
            return f"schema identity: {path}"
        todo = [whole]
        while todo:
            node = todo.pop()
            if isinstance(node, dict):
                if isinstance(node.get("required"), list) and not set(node["required"]) <= set(node.get("properties", {})):
                    return f"required name without a definition: {path}"
                if "$ref" in node:
                    at = whole
                    for step in node["$ref"].removeprefix("#/").split("/"):
                        at = at.get(step) if isinstance(at, dict) else None
                    if not node["$ref"].startswith("#/") or at is None:
                        return f"unresolved $ref: {path}"
                todo += node.values()
            elif isinstance(node, list):
                todo += node
    return ""


CHECKS = {"files": lambda root: exact(root, rows()), "manifests": manifests, "skyfall": skyfall, "freeze": freeze, "documents": documents}


def main() -> int:
    results = []

    def check(name: str, good: bool, got: str = "") -> None:
        results.append(bool(good))
        print(("PASS  " if good else "FAIL  ") + name + (f": {got}" if got and not good else ""))

    with tempfile.TemporaryDirectory() as td:
        copy = Path(td).resolve() / "copy"              # only the files these checks read
        if len(sys.argv) > 1:
            real = [Path(sys.argv[1]).resolve()]
        else:
            real = [KIT.parent / "layer1", KIT / "layer1"]
        want = [r[0] for r in rows()] + [PART.format(j, j) for j in "BCD"]
        want += [f"{SKYFALL}{l.split(None, 1)[1]}" for r in real if (r / SKYFALL / "MANIFEST.sha256").is_file()
                 for l in (r / SKYFALL / "MANIFEST.sha256").read_text().splitlines()]
        for path in dict.fromkeys(want):
            source = next((r / path for r in real if os.path.lexists(r / path)), None)
            if source is not None:
                (copy / path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, copy / path, follow_symlinks=False)
        for name, f in CHECKS.items():
            got = f(copy)
            check(f"RF {name}: {' '.join((f.__doc__ or 'the 52 files are exactly those of Central').split())[:110]}", got == "", got)
        if not all(results):
            print(f"{sum(results)}/{len(results)} checks passed")
            return 1

        def damaged(name: str, path: str, change) -> str:
            p = copy / path
            old, mode = p.read_bytes(), p.lstat().st_mode
            change(p)
            try:
                return CHECKS[name](copy)
            except (OSError, ValueError, KeyError, AttributeError) as e:
                return f"crash {type(e).__name__}"
            finally:
                if os.path.lexists(p):
                    p.unlink()
                p.write_bytes(old)
                p.chmod(stat.S_IMODE(mode))

        def linked(p: Path) -> None:
            q = p.with_name(p.name + ".real")
            shutil.copy2(p, q)
            p.unlink()
            p.symlink_to(q)

        kinds = {"altered": (lambda p: p.write_bytes(p.read_bytes() + b"x"), "content differs"), "missing": (Path.unlink, "missing"),
                 "linked": (linked, "not a regular file"), "made executable": (lambda p: p.chmod(0o755), "mode differs"),
                 "moved": (lambda p: p.rename(p.with_name(p.name + ".moved")), "missing")}
        for kind, (change, words) in kinds.items():
            caught = sum(damaged("files", r[0], change) == f"{words}: {r[0]}" for r in rows())
            check(f"RF each file {kind}: refused by name ({caught}/{COUNT})", caught == COUNT)
        for extra in copy.rglob("*"):
            if extra.name.endswith((".real", ".moved")):
                extra.unlink()

        def swap(old: str, new: str):
            def change(p: Path) -> None:
                text = p.read_text(encoding="utf-8")
                assert old in text, (p, old)
                p.write_text(text.replace(old, new, 1), encoding="utf-8")
            return change
        flip = lambda p: p.write_bytes(p.read_bytes()[:-1] + bytes([p.read_bytes()[-1] ^ 1]))
        for name, path, change, words in (                  # each use notices damage by itself, without the list of hashes
                ("manifests", AZIMUTH + "rev1/AZIMUTH_CR001_FULL_FREEZE.md", flip, "rev1/SHA256SUMS: "),
                ("manifests", AZIMUTH + "rev2/AZIMUTH_CR001_REV2/REVISION_RECEIPT.json", flip, "REV2/MANIFEST.sha256: "),
                ("manifests", AZIMUTH + "rev3/REV2_FROZEN_REFERENCE.md", flip, "rev3/MANIFEST.sha256: "),
                ("manifests", SKYFALL + "skyfall_buffer_leap_v48_1_3.png", flip, "MANIFEST.sha256: skyfall_buffer_leap_v48_1_3.png"),
                ("manifests", SKYFALL + "MANIFEST.sha256", lambda p: p.write_text("".join(p.read_text().splitlines(True)[1:])), "12 lines, expected 13"),
                ("skyfall", SKYFALL + "validation_output.json", swap('"A": 3326', '"A": 3327'), "output differs"),
                ("skyfall", SKYFALL + "buffer_leap_config.json", swap('"required_identity_sha256": "9', '"required_identity_sha256": "8'), "checker exit 1"),
                ("freeze", FREEZE + "Zervan_v47_8_FREEZE.part.A", flip, "part A differs"),
                ("freeze", PART.format("C", "C"), flip, "part C differs"),
                ("freeze", FREEZE + "FREEZE_RECEIPT.json", swap('"sha512": "8', '"sha512": "9'), "joined archive differs"),
                ("freeze", FREEZE + "ASSEMBLY_MANIFEST.json", swap('"job": "B"', '"job": "X"'), "A to D in order"),
                ("documents", "compiler/operators/operator_registry.json", swap("{", "["), "not JSON"),
                ("documents", SCHEMAS[0], swap("#/$defs/semantic_claim", "#/$defs/other"), "unresolved $ref"),
                ("documents", SCHEMAS[1], swap('"source_state"', '"source_stat"'), "required name without"),
                ("documents", SCHEMAS[2], swap("zervan://schemas/integrity", "zervan://other"), "schema identity")):
            got = damaged(name, path, change)
            check(f"RF {name} notices a damaged {Path(path).name}", words in got, got or "accepted")
        check("RF the copy is whole again", all(f(copy) == "" for f in CHECKS.values()))
    print(f"{sum(results)}/{len(results)} restored-file checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
