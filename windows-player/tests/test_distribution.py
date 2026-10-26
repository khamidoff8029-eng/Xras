"""Distribution gates use synthetic files; these are not device acceptance."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packaging"))
from distribution import digest, legacy_evidence, payload_files, release_entry
from bootstrap import initialize_compiled_runtime
from updates import select_release


def pe(path, machine=0x8664, minimum=(6, 1)):
    content = bytearray(160)
    content[:2] = b"MZ"
    struct.pack_into("<I", content, 60, 64)
    content[64:68] = b"PE\0\0"
    struct.pack_into("<H", content, 68, machine)
    struct.pack_into("<HH", content, 64 + 24 + 48, *minimum)
    path.write_bytes(content)


class DistributionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app = self.root / "XRASPlayer"
        self.app.mkdir()
        pe(self.app / "XRASPlayer.exe")
        self.installer = self.root / "Setup.exe"
        self.installer.write_bytes(b"synthetic installer, not executable")
        self.meta = {"version": "0.13.0", "profile": "legacy", "architecture": "x64",
            "source_sha256": "a" * 64, "installer": "Setup.exe",
            "installer_sha256": digest(self.installer), "test_build": False,
            "signed": True, "signer_thumbprint": "b" * 40,
            "files": {"XRASPlayer/" + k: v for k, v in payload_files(self.app).items()}}
        self.report = {k: self.meta[k] for k in ("version", "source_sha256", "architecture", "installer_sha256")}
        self.report.update(tested_systems={"windows7_sp1": True}, runtime_security_approved=True)

    def export(self, reader=None, url="https://updates.example.invalid/Setup.exe"):
        (self.root / "build-manifest.json").write_text(json.dumps(self.meta), encoding="utf-8")
        return release_entry(self.root, url, self.report,
            reader or (lambda p: {"status": "Valid", "thumbprint": "b" * 40}))

    def test_signed_accepted_catalog_preserves_backend_contract(self):
        entry = self.export()
        self.assertEqual(set(entry), {"version", "channel", "architecture", "url", "sha256", "signer_thumbprint"})
        self.assertEqual(select_release({"protocol": 1, "releases": [entry]}, current="0.0.0",
            channel="legacy", architecture="x64"), entry)

    def test_catalog_cli_rejects_unsigned_without_writing_candidate(self):
        import catalog
        self.meta["signed"] = False
        (self.root / "build-manifest.json").write_text(json.dumps(self.meta), encoding="utf-8")
        report = self.root / "acceptance.json"
        report.write_text(json.dumps(self.report), encoding="utf-8")
        with patch.object(sys, "argv", ["catalog.py", "--build", str(self.root), "--acceptance", str(report),
                "--url", "https://updates.example.invalid/Setup.exe"]):
            with self.assertRaises(ValueError): catalog.main()
        self.assertFalse((self.root / "release-candidate.json").exists())

    def test_production_build_requires_certificate_before_creating_output(self):
        import build
        import contextlib
        import io
        with patch.object(build, "validate_profile"), patch.object(sys, "argv",
                ["build.py", "--profile", "modern", "--production"]), contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result: build.main()
        self.assertEqual(result.exception.code, 2)

    def test_unsigned_and_test_artifacts_rejected(self):
        for field, value in (("signed", False), ("test_build", True)):
            with self.subTest(field=field):
                original = self.meta[field]
                self.meta[field] = value
                with self.assertRaises(ValueError): self.export()
                self.meta[field] = original

    def test_real_device_and_runtime_acceptance_required(self):
        for field, value in (("tested_systems", {}), ("runtime_security_approved", False),
                             ("source_sha256", "c" * 64), ("installer_sha256", "d" * 64)):
            original = self.report[field]
            self.report[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError): self.export()
            self.report[field] = original

    def test_modern_requires_both_windows10_and11(self):
        self.meta["profile"] = "modern"
        self.report["tested_systems"] = {"windows11": True}
        with self.assertRaises(ValueError): self.export()
        self.report["tested_systems"]["windows10"] = True
        self.assertEqual(self.export()["channel"], "modern")

    def test_wrong_publisher_and_signature_rejected(self):
        for signature in ({"status": "NotSigned"}, {"status": "Valid", "thumbprint": "c" * 40}):
            with self.assertRaises(ValueError): self.export(lambda p: signature)

    def test_installer_and_payload_tampering_rejected(self):
        self.installer.write_bytes(b"changed")
        with self.assertRaises(ValueError): self.export()
        self.meta["installer_sha256"] = self.report["installer_sha256"] = digest(self.installer)
        (self.app / "extra.dll").write_bytes(b"changed")
        with self.assertRaises(ValueError): self.export()

    def test_sources_private_data_and_unsafe_urls_rejected(self):
        for name in ("player.py", ".env", "settings.json", "state.bin", "certificate.pfx", "atlas-backup.yaml",
                     "customer.env", "customer.env.backup", "debug.log", "credentials.json", "deliveries-local.bin"):
            path = self.app / name
            path.write_bytes(b"synthetic")
            with self.subTest(name=name), self.assertRaises(ValueError): payload_files(self.app)
            path.unlink()
        for url in ("http://example.invalid/a.exe", "https://user:password@example.invalid/a.exe", "https://example.invalid/a.exe#x"):
            with self.assertRaises(ValueError): self.export(url=url)

    def test_legacy_evidence_rejects_wrong_source_and_newer_target(self):
        evidence = {"schema": 1, "builder": "nuitka-commercial-legacy", "target_windows": "7sp1",
            "version": "0.13.0", "architecture": "x64", "test_build": True, "python": "3.8.10",
            "source_sha256": "a" * 64, "container_digest": "sha256:" + "c" * 64,
            "files": payload_files(self.app)}
        def write(): (self.root / "legacy-build.json").write_text(json.dumps(evidence), encoding="utf-8")
        write()
        legacy_evidence(self.root, "0.13.0", "a" * 64, True)
        with self.assertRaises(ValueError): legacy_evidence(self.root, "0.13.0", "b" * 64, True)
        pe(self.app / "XRASPlayer.exe", minimum=(10, 0))
        evidence["files"] = payload_files(self.app)
        write()
        with self.assertRaises(ValueError): legacy_evidence(self.root, "0.13.0", "a" * 64, True)

    def test_legacy_native_dependencies_require_matching_architecture_and_win7_target(self):
        evidence = {"schema": 1, "builder": "nuitka-commercial-legacy", "target_windows": "7sp1",
            "version": "0.13.0", "architecture": "x64", "test_build": True, "python": "3.8.10",
            "source_sha256": "a" * 64, "container_digest": "sha256:" + "c" * 64}
        for filename, machine, minimum in (("ssl.dll", 0x8664, (10, 0)),
                                            ("tk.pyd", 0x14c, (6, 1)),
                                            ("helper.exe", 0x8664, (6, 2))):
            with self.subTest(filename=filename):
                native = self.app / filename
                pe(native, machine=machine, minimum=minimum)
                evidence["files"] = payload_files(self.app)
                (self.root / "legacy-build.json").write_text(json.dumps(evidence), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "native dependency"):
                    legacy_evidence(self.root, "0.13.0", "a" * 64, True)
                native.unlink()

    def test_nuitka_startup_is_frozen_only_for_named_standalone(self):
        with patch.object(sys, "executable", "C:/app/XRASPlayer.exe"), patch.object(sys, "frozen", False, create=True):
            initialize_compiled_runtime(object())
            self.assertTrue(sys.frozen)
        with patch.object(sys, "executable", "C:/python/python.exe"):
            with self.assertRaises(RuntimeError): initialize_compiled_runtime(object())


if __name__ == "__main__": unittest.main()
