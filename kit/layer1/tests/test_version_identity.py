import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
VALIDATOR = ROOT / "tools" / "validate_version_identity.py"

spec = importlib.util.spec_from_file_location("validate_version_identity", VALIDATOR)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class VersionIdentityTests(unittest.TestCase):
    def test_repository_version_identity(self):
        self.assertEqual(module.validate(ROOT), [])

    def test_current_release_is_selected_by_version_json(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        metadata = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["version"], version)
        self.assertEqual(metadata["authority_contract"], "VERSION_AUTHORITY.md")
        self.assertFalse(metadata["inferred_versioning_allowed"])
        self.assertFalse(metadata["mixed_version_identity_allowed"])

    def test_dynamic_classifier_tracks_current_parent_and_history(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        metadata = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
        parent = metadata.get("parent_canonical_identity")
        self.assertEqual(module.classify(version, version, parent), "CURRENT_NATIVE_VERSION")
        self.assertEqual(module.classify("v48.1.3", version, parent), "CURRENT_NATIVE_VERSION")
        self.assertEqual(module.classify(parent, version, parent), "PARENT_RELEASE_FAMILY")
        self.assertTrue(module.classify("vTemporal.42.5.4", version, parent).startswith("HISTORICAL_"))

    def test_inventory_is_bound_to_current_release(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        inventory = json.loads((ROOT / "VERSION_REFERENCES.json").read_text(encoding="utf-8"))
        self.assertEqual(inventory["native_version"], version)
        self.assertEqual(inventory["authority_selector"], "VERSION.json")

    def test_candidate_is_not_canonical(self):
        metadata = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
        if metadata["promotion_state"] == "CANDIDATE":
            self.assertFalse(metadata["canonical"])


class SlimZeroCorrectionTests(unittest.TestCase):
    """Seat C additions on slim Zero (not part of the original correction package)."""

    def test_compact_spelling_of_active_release_is_current(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        metadata = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
        parent = metadata.get("parent_canonical_identity")
        compact = "v" + "".join(version.removeprefix("vTemporal.").split("."))
        self.assertEqual(module.classify(compact, version, parent), "CURRENT_NATIVE_VERSION")
        if parent:
            parent_compact = "v" + "".join(parent.removeprefix("vTemporal.").split("."))
            self.assertEqual(module.classify(parent_compact, version, parent), "PARENT_RELEASE_FAMILY")

    def test_other_separator_free_tokens_are_not_promoted(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(module.classify("v9999", version, None), "FUTURE_VERSION_REFERENCE")
        self.assertTrue(module.classify("v1", version, None).startswith("HISTORICAL_"))

    def _scan_copy(self, change=None, extra=None):
        """Classifications found in a small repository holding only the ruled file."""
        import subprocess
        import tempfile
        (rel, token), = module.NOT_A_VERSION
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name, data in {rel: (ROOT / rel).read_bytes() + (change or b""), **(extra or {})}.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(data)
            for args in (["init", "-q"], ["add", "-A", "-f"]):
                subprocess.run(["git", "-C", folder, *args], check=True, capture_output=True)
            version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
            return [(e["path"] == rel, e["token"], e["classification"]) for e in module.scan(root, version)
                    if e["token"] in (token, "v99")]

    def test_ruled_token_is_exempt_in_its_file(self):
        self.assertEqual(self._scan_copy(), [(True, "v461", "RULED_NOT_A_VERSION")] * 3)

    def test_ruled_token_is_not_exempt_when_the_file_changes(self):
        self.assertEqual(self._scan_copy(change=b"#"), [(True, "v461", "FUTURE_VERSION_REFERENCE")] * 3)

    def test_ruled_token_is_not_exempt_in_another_file(self):
        found = self._scan_copy(extra={"other.md": b"v461 v99"})
        self.assertEqual([x for x in found if not x[0]],
                         [(False, "v461", "FUTURE_VERSION_REFERENCE"), (False, "v99", "FUTURE_VERSION_REFERENCE")])

    def test_version_disagreement_is_reported_by_the_validator(self):
        """Central's test of this name only compares two strings and never asks the validator."""
        import shutil
        import subprocess
        import tempfile
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        metadata = json.loads((ROOT / "VERSION.json").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("VERSION", "VERSION_AUTHORITY.md", "VERSION_REFERENCES.json"):
                shutil.copyfile(ROOT / name, root / name)
            subprocess.run(["git", "init", "-q", folder], check=True, capture_output=True)
            for stated, reported in ((version, False), ("vTemporal.40.0.0", True)):
                (root / "VERSION.json").write_text(json.dumps(dict(metadata, version=stated)), encoding="utf-8")
                found = any(e.startswith("VERSION and VERSION.json disagree") for e in module.validate(root))
                self.assertEqual(found, reported, stated)

    def test_check_mode_is_read_only(self):
        import subprocess
        import sys
        target = ROOT / "VERSION_REFERENCES.json"
        before = target.read_bytes()
        result = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "regenerate_version_references.py"), "--check"],
            cwd=ROOT, capture_output=True, text=True,
        )
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("VERSION REFERENCES CURRENT", result.stdout)


if __name__ == "__main__":
    unittest.main()
