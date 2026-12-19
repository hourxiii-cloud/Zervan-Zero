#!/usr/bin/env python3

from pathlib import Path
import json
import subprocess

ROOT = Path(__file__).resolve().parents[1]
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
METADATA = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))

# Reuse the validator's single classification/scanning implementation so the
# generated inventory and the validator cannot silently drift apart.
import importlib.util

VALIDATOR = ROOT / "tools" / "validate_version_identity.py"
spec = importlib.util.spec_from_file_location("validate_version_identity", VALIDATOR)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def main(check=False):
    entries = module.scan(ROOT, VERSION, METADATA.get("parent_canonical_identity"))
    branch = subprocess.check_output(
        ["git", "-C", str(ROOT), "branch", "--show-current"],
        text=True,
    ).strip()
    if METADATA.get("promotion_state") == "CANONICAL":
        branch = "main"

    inventory = {
        "schema_version": "2.0",
        "native_version": VERSION,
        "source_branch": branch,
        "scope": "repository-wide textual Zervan version references; active identity remains selected exclusively by VERSION.json",
        "authority_selector": "VERSION.json",
        "parent_canonical_identity": METADATA.get("parent_canonical_identity"),
        "excluded_control_files": sorted(module.SCAN_EXCLUDE),
        "entries": entries,
    }
    rendered = json.dumps(inventory, indent=2) + "\n"
    target = ROOT / "VERSION_REFERENCES.json"
    if check:
        # Read-only mode (used by validators such as Ring 5): report drift, never write.
        current = target.read_text(encoding="utf-8") if target.is_file() else ""
        if current == rendered:
            print(f"VERSION REFERENCES CURRENT: {len(entries)} entries")
            return 0
        print(
            "VERSION REFERENCES STALE: regenerate with "
            "tools/regenerate_version_references.py and commit the result"
        )
        return 1
    target.write_text(rendered, encoding="utf-8")
    print(f"VERSION REFERENCES REGENERATED: {len(entries)} entries")
    print(f"Native version: {VERSION}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(check="--check" in sys.argv[1:]))
