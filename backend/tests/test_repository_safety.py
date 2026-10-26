import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('repository_safety',
    Path(__file__).resolve().parents[1] / 'scripts/check_repository_safety.py')
safety = importlib.util.module_from_spec(spec)
spec.loader.exec_module(safety)


class RepositorySafetyTests(unittest.TestCase):
    def test_private_paths_and_audit_helpers_rejected(self):
        for name in ('backend/.env', 'backend/.env.production', 'backend/customer.env',
                     'backend/customer.env.backup', 'debug.log', '.cache/helper.py',
                     'scratch/local-audit.py', 'publisher.pfx'):
            with self.subTest(path=name):
                self.assertTrue(safety.forbidden_path(name))
        self.assertFalse(safety.forbidden_path('backend/scripts/check_repository_safety.py'))

    def test_known_credential_detection_does_not_return_value(self):
        secret = b'synthetic-regression-credential'
        result = safety.inspect_bytes(b'example ' + secret, [secret])
        self.assertEqual(result, ['known-local-credential'])
        self.assertNotIn(secret.decode(), str(result))

    def test_private_key_and_clean_source(self):
        marker = b'-----BEGIN ' + b'PRIVATE KEY-----\nfixture'
        self.assertEqual(safety.inspect_bytes(marker, []), ['private-key'])
        self.assertEqual(safety.inspect_bytes(b'import os\n', []), [])
