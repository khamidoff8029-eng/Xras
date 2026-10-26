"""Universal routing boundaries and fail-closed component import."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

from compatibility import validate_runtime
from errors import PlayerError

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("universal", ROOT / "packaging" / "universal.py")
universal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(universal)


class UniversalTests(unittest.TestCase):
    def test_windows8_and_81_use_legacy_runtime(self):
        for version in ((6, 2), (6, 3)):
            validate_runtime((3, 8, 10), version)
            with self.assertRaises(PlayerError):
                validate_runtime((3, 12, 10), version)

    def test_all_four_components_are_mandatory(self):
        self.assertEqual(set(universal.COMPONENTS.values()), {
            ("legacy", "x86"), ("legacy", "x64"), ("modern", "x86"), ("modern", "x64")})

    def test_missing_or_stale_component_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(FileNotFoundError):
                universal.validate_component(directory, "legacy", "x86")
            (Path(directory) / "build-manifest.json").write_text(json.dumps({
                "version": "0.12.0", "test_build": True}), encoding="utf-8")
            with self.assertRaises(ValueError):
                universal.validate_component(directory, "legacy", "x86")

    def test_installer_routing_contract(self):
        text = (ROOT / "packaging" / "XRASPlayer.iss").read_text(encoding="utf-8")
        self.assertIn("GetWindowsVersionEx(Version)", text)
        self.assertIn("Version.Major >= 10", text)
        self.assertIn("X64 = IsWin64", text)
        for modern in ("False", "True"):
            for x64 in ("False", "True"):
                self.assertIn("Check: SelectPayload(%s, %s)" % (modern, x64), text)
