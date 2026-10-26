"""Frozen registration, first pairing, update trust and profile safety contracts."""
import hashlib
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from desktop import startup_command
from errors import PlayerError
from player import App
from release import VERSION
from updates import select_release, verify_installer, read_signature


class UpdateTests(unittest.TestCase):
    def setUp(self):
        from release import runtime_channel, runtime_architecture
        major, minor, _ = (int(part) for part in VERSION.split("."))
        self.next_version = "%d.%d.0" % (major, minor + 1)
        self.latest_version = "%d.%d.0" % (major, minor + 2)
        self.release = {"version": self.next_version, "channel": runtime_channel(), "architecture": runtime_architecture(),
            "url": "https://updates.example.invalid/player.exe", "sha256": "a" * 64, "signer_thumbprint": "b" * 40}
    def catalog(self, *releases): return {"protocol": 1, "releases": list(releases)}

    def test_version_order_channel_architecture_and_no_downgrade(self):
        latest = {**self.release, "version": self.latest_version}
        self.assertEqual(select_release(self.catalog(self.release, latest))["version"], self.latest_version)
        self.assertIsNone(select_release(self.catalog({**self.release, "version": VERSION})))
        self.assertIsNone(select_release(self.catalog({**self.release, "architecture": "arm64"})))
        self.assertIsNone(select_release(self.catalog()))

    def test_bad_protocol_url_missing_trust_metadata_rejected(self):
        for field, value in (("url", "http://updates.example.invalid/a.exe"), ("url", "https://user:pass@host/a.exe"),
            ("sha256", ""), ("signer_thumbprint", ""), ("version", "bad")):
            with self.subTest(field=field, value=value), self.assertRaises(PlayerError):
                select_release(self.catalog({**self.release, field: value}))
        with self.assertRaises(PlayerError): select_release({"protocol": 2, "releases": []})

    def test_hash_signature_and_publisher_required_without_execution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.exe"
            path.write_bytes(b"synthetic-not-executable")
            release = {**self.release, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            signature = Mock(return_value={"status": "Valid", "thumbprint": "b" * 40})
            self.assertTrue(verify_installer(path, release, signature))
            for result in ({"status": "NotSigned", "thumbprint": ""}, {"status": "Valid", "thumbprint": "c" * 40},
                {"status": "HashMismatch", "thumbprint": "b" * 40}):
                with self.assertRaises(PlayerError): verify_installer(path, release, lambda p: result)
            path.write_bytes(b"tampered")
            signature.reset_mock()
            with self.assertRaises(PlayerError): verify_installer(path, release, signature)
            signature.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Native Windows signature required")
    def test_real_unsigned_file_is_not_trusted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "unsigned.exe"
            path.write_bytes(b"MZsynthetic-invalid-PE")
            self.assertNotEqual(read_signature(path).get("status"), "Valid")


class PackagingTests(unittest.TestCase):
    def test_frozen_startup_uses_installed_exe_with_background_flag(self):
        with tempfile.TemporaryDirectory(prefix="XRAS Player ") as directory:
            exe = Path(directory) / "XRASPlayer.exe"; exe.write_bytes(b"synthetic")
            with patch.object(sys, "frozen", True, create=True):
                command = startup_command(executable=exe)
                self.assertIn('"' + str(exe.resolve()) + '"', command)
                self.assertTrue(command.endswith(" --background"))
                self.assertNotIn("pythonw", command)

    def test_profile_refuses_mislabeled_modern_and_legacy_builds(self):
        spec = importlib.util.spec_from_file_location("package8_build", Path(__file__).resolve().parents[1] / "packaging" / "build.py")
        module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
        module.validate_profile("modern", (3, 12, 10), (10, 0), "6.22.3")
        with self.assertRaises(RuntimeError):
            module.validate_profile("legacy", (3, 8, 10), (6, 1), "5.13.2")
        for profile, python, windows, packager in (("modern", (3, 12, 10), (6, 1), "6.22.3"),
            ("legacy", (3, 12, 10), (6, 1), "5.13.2"), ("legacy", (3, 8, 10), (10, 0), "5.13.2")):
            with self.assertRaises(RuntimeError): module.validate_profile(profile, python, windows, packager)

    @unittest.skipUnless(os.name == "nt", "Native Tk pairing UI")
    def test_first_launch_pairing_visible_masked_and_not_connected(self):
        import tkinter as tk
        root = tk.Tk(); root.withdraw()
        try:
            with patch("player.Settings.load", return_value=None):
                app = App(root, autostart=Mock(enabled=Mock(return_value=False)))
            root.update()
            self.assertEqual(app.view.settings_window.state(), "normal")
            self.assertEqual(app.view.settings_heading.cget("text"), "Cihaz Eşleştirme")
            self.assertEqual(app.view.entries[1].cget("show"), "*")
            self.assertIsNone(app.worker)
            self.assertFalse(app.view.connected)
            app.close()
        finally:
            try: root.destroy()
            except tk.TclError: pass
