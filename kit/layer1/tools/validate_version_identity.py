#!/usr/bin/env python3

from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess

TOKEN_RE = re.compile(
    r"\b(?:vTemporal\.\d+(?:[._]\d+){0,3}|v\d+(?:[._]\d+){0,3})\b"
)

TEXT_SUFFIXES = {
    ".md", ".json", ".py", ".txt", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".sh"
}

SCAN_EXCLUDE = {
    "VERSION_REFERENCES.json",
    "tools/validate_version_identity.py",
    "tools/regenerate_version_references.py",
    "tests/test_version_identity.py",
}


# Tokens the Human Gate ruled are not version references. An entry holds for one token in one file with exactly these bytes;
# the token stays in the inventory under its own classification.
NOT_A_VERSION = {
    # HG-2026-12-27-V1: a Python variable name in a frozen package script.
    ("packages/Zervan_v46_1_Timebound_Canon_Integration_Preflight_CLEAN_FULL_FREEZE/verification/verify_preflight_package.py",
     "v461"): "f0067f75e105121a48079a739a654cf9c04e242dd6906e13a1aa25863f8f2b0b",
}


def _version_parts(token):
    normalized = token.replace("_", ".")
    if normalized.startswith("vTemporal."):
        normalized = normalized.removeprefix("vTemporal.")
    elif normalized.startswith("v"):
        normalized = normalized[1:]
    try:
        return tuple(int(part) for part in normalized.split("."))
    except ValueError:
        return ()


def classify(token, native_version, parent_version=None):
    normalized = token.replace("_", ".")
    short_native_version = "v" + native_version.removeprefix("vTemporal.")
    if normalized in {native_version, short_native_version}:
        return "CURRENT_NATIVE_VERSION"

    # Compact spelling without separators (e.g. "v4813" in CR-2026-10-15-v4813-GOLD for
    # vTemporal.48.1.3). Accepted only as an exact match to the active or parent release;
    # any other separator-free token is classified normally below.
    if re.fullmatch(r"v\d+", normalized):
        native_compact = "v" + "".join(native_version.removeprefix("vTemporal.").split("."))
        if normalized == native_compact:
            return "CURRENT_NATIVE_VERSION"
        if parent_version:
            parent_compact = "v" + "".join(parent_version.removeprefix("vTemporal.").split("."))
            if normalized == parent_compact:
                return "PARENT_RELEASE_FAMILY"

    if parent_version:
        parent_short = "v" + parent_version.removeprefix("vTemporal.")
        parent_family = ".".join(parent_short.split(".")[:3])
        if normalized in {parent_version, parent_short} or normalized.startswith(parent_family + "."):
            return "PARENT_RELEASE_FAMILY"

    current_parts = _version_parts(native_version)
    token_parts = _version_parts(normalized)
    if not current_parts or not token_parts:
        return "REVIEW_REQUIRED"

    current_major = current_parts[0]
    token_major = token_parts[0]
    if token_major == current_major:
        return "CURRENT_RELEASE_FAMILY"
    if token_major < current_major:
        return f"HISTORICAL_V{token_major}_FAMILY"
    return "FUTURE_VERSION_REFERENCE"


def git_files(root):
    result = subprocess.check_output(
        ["git", "-C", str(root), "ls-files", "--cached"],
        text=True,
    )
    return sorted(set(filter(None, result.splitlines())))


def scan(root, native_version, parent_version=None):
    entries = []
    for rel in git_files(root):
        if rel in SCAN_EXCLUDE:
            continue
        path = root / rel
        if not path.is_file():
            continue
        if path.name != "VERSION" and path.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            for match in TOKEN_RE.finditer(line):
                token = match.group(0)
                ruled = NOT_A_VERSION.get((rel, token))
                exempt = ruled is not None and hashlib.sha256(path.read_bytes()).hexdigest() == ruled
                entries.append({
                    "path": rel,
                    "line": line_no,
                    "token": token,
                    "classification": "RULED_NOT_A_VERSION" if exempt else classify(token, native_version, parent_version),
                })
    return sorted(entries, key=lambda x: (x["path"], x["line"], x["token"]))


def validate(root):
    errors = []
    version_path = root / "VERSION"
    json_path = root / "VERSION.json"
    authority_path = root / "VERSION_AUTHORITY.md"
    inventory_path = root / "VERSION_REFERENCES.json"

    for path in (version_path, json_path, authority_path, inventory_path):
        if not path.exists():
            errors.append(f"missing required version-governance artifact: {path.name}")
    if errors:
        return errors

    native_version = version_path.read_text(encoding="utf-8").strip()
    if not re.fullmatch(r"vTemporal\.\d+\.\d+\.\d+", native_version):
        errors.append(f"VERSION is not a valid release identity: {native_version!r}")
        return errors

    try:
        metadata = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"VERSION.json invalid: {exc}")
        return errors

    if metadata.get("version") != native_version:
        errors.append(
            "VERSION and VERSION.json disagree: "
            f"{native_version!r} != {metadata.get('version')!r}"
        )
    if metadata.get("inferred_versioning_allowed") is not False:
        errors.append("inferred versioning must be false")
    if metadata.get("mixed_version_identity_allowed") is not False:
        errors.append("mixed version identity must be false")

    state = metadata.get("promotion_state")
    canonical = metadata.get("canonical")
    if state == "CANDIDATE" and canonical is not False:
        errors.append("CANDIDATE state must declare canonical=false")
    elif state == "CANONICAL" and canonical is not True:
        errors.append("CANONICAL state must declare canonical=true")
    elif state not in {"CANDIDATE", "CANONICAL"}:
        errors.append(f"invalid promotion_state: {state!r}")

    registry_rel = metadata.get("component_registry")
    if not isinstance(registry_rel, str) or not registry_rel or Path(registry_rel).is_absolute() or ".." in Path(registry_rel).parts:
        errors.append("VERSION.json component_registry is missing or unsafe")
    else:
        try:
            registry = json.loads((root / registry_rel).read_text(encoding="utf-8"))
            if registry.get("active_release") != native_version:
                errors.append("component registry active_release does not match VERSION")
            if registry.get("canonical_branch") != metadata.get("canonical_branch"):
                errors.append("component registry canonical_branch does not match VERSION.json")
        except Exception as exc:
            errors.append(f"component registry invalid: {exc}")

    if metadata.get("authority_contract") != "VERSION_AUTHORITY.md":
        errors.append("VERSION.json authority_contract does not resolve to VERSION_AUTHORITY.md")

    try:
        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    except Exception as exc:
        errors.append(f"VERSION_REFERENCES.json invalid: {exc}")
        return errors

    if inventory.get("native_version") != native_version:
        errors.append("version-reference inventory native_version does not match VERSION")
    if inventory.get("source_branch") != "main" and state == "CANONICAL":
        errors.append("canonical version-reference inventory source_branch must be main")

    actual = scan(root, native_version, metadata.get("parent_canonical_identity"))
    recorded = inventory.get("entries")
    if actual != recorded:
        errors.append("repository version references differ from VERSION_REFERENCES.json; regenerate inventory")

    future_refs = [e for e in actual if e["classification"] == "FUTURE_VERSION_REFERENCE"]
    if future_refs:
        sample = future_refs[0]
        errors.append(
            "future version reference requires explicit qualification: "
            f"{sample['path']}:{sample['line']} {sample['token']}"
        )

    return errors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=".", help="repository root")
    args = parser.parse_args()
    root = Path(args.root).resolve()
    errors = validate(root)
    if errors:
        print("VERSION IDENTITY VALIDATION: FAIL")
        for error in errors:
            print(f" - {error}")
        return 1

    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    metadata = json.loads((root / "VERSION.json").read_text(encoding="utf-8"))
    print("VERSION IDENTITY VALIDATION: PASS")
    print(f"Version: {version}")
    print(f"Promotion State: {metadata['promotion_state']}")
    print(f"Canonical: {str(metadata['canonical']).upper()}")
    print("Mixed-Version Identity: NONE DETECTED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
