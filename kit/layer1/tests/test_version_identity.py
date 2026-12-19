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
