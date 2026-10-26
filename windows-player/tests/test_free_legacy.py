"""Experimental free builds must never silently enter approved distribution."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('free_universal_gate', ROOT / 'packaging/universal.py')
universal = importlib.util.module_from_spec(spec)
spec.loader.exec_module(universal)
from distribution import release_entry, source_digest
from build import SOURCES
from release import VERSION


class ExperimentalGateTests(unittest.TestCase):
    def test_current_experimental_build_is_not_an_approved_universal_component(self):
        with tempfile.TemporaryDirectory() as directory:
            metadata = {'version': VERSION, 'profile': 'legacy-experimental',
                        'architecture': 'x64', 'test_build': True,
                        'source_sha256': source_digest(ROOT, SOURCES, True)}
            (Path(directory) / 'build-manifest.json').write_text(json.dumps(metadata), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'matching TEST build'):
                universal.validate_component(directory, 'legacy', 'x64')

    def test_experimental_test_build_cannot_be_published_as_a_release(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'build-manifest.json').write_text(json.dumps({
                'profile': 'legacy-experimental', 'test_build': True, 'signed': False}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'cannot enter a release catalog'):
                release_entry(directory, 'https://example.invalid/test.exe', {})
