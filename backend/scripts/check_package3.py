"""Run isolated regressions without dotenv, inherited secrets, or production URLs."""
import argparse
import logging
import os
from pathlib import Path
import sys
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-mongo", default="", help="Unauthenticated loopback replica-set URI only")
    parser.add_argument("--frontend-build", default="", help="Explicit clean frontend artifact for Package 9 loopback acceptance")
    parser.add_argument("--pytest", action="store_true", help="Include the isolated HTTP contracts with configured pytest workers")
    parser.add_argument("--standalone-mongo", default="", help="Owned unauthenticated loopback standalone URI only")
    parser.add_argument("--test-path", action="append", default=[], help="Optional backend/tests file for a focused pytest rerun")
    args = parser.parse_args()
    for value in (args.local_mongo, args.standalone_mongo):
        if not value:
            continue
        uri = urlsplit(value)
        if (uri.scheme != "mongodb" or uri.hostname not in ("127.0.0.1", "localhost", "::1")
                or uri.username or uri.password or "," in uri.netloc):
            parser.error("Only an unauthenticated loopback replica set is permitted")
    backend = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(backend))
    environment = {
        "XRAS_ENV": "test", "MONGO_URL": "mongodb://127.0.0.1:27017", "DB_NAME": "audit_mock",
        "JWT_SECRET": "synthetic-test-secret-with-at-least-32-bytes",
        "CORS_ORIGINS": "http://localhost:3000", "EMERGENT_LLM_KEY": "synthetic-storage-init-only",
        "XRAS_TEST_MONGO_URL": args.local_mongo, "XRAS_TEST_STANDALONE_MONGO_URL": args.standalone_mongo,
        "XRAS_PACKAGE9_FRONTEND_BUILD": args.frontend_build,
        "PYTHON_DOTENV_DISABLED": "1",
        "ADMIN_EMAIL": "synthetic-admin@example.invalid", "ADMIN_PASSWORD": "synthetic-initial-only",
    }
    # OS paths only: Playwright/Edge requires these, never copy application secrets.
    for name in ("SystemRoot", "SYSTEMROOT", "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOMEDRIVE", "HOMEPATH", "PYTHONIOENCODING", "TEMP", "TMP"):
        if name in os.environ:
            environment[name] = os.environ[name]
    with patch("dotenv.load_dotenv", return_value=False), patch.dict(os.environ, environment, clear=True):
        if args.pytest:
            import pytest
            os.chdir(backend)
            targets = args.test_path or ['tests']
            for target in targets:
                resolved = (backend / target).resolve()
                if not resolved.is_relative_to(backend / 'tests'):
                    parser.error('Test targets must remain inside backend/tests')
            return pytest.main([*targets, '-q', '--tb=short', '-ra'])
        suite = unittest.defaultTestLoader.discover(str(backend / "tests"), pattern="test_*.py", top_level_dir=str(backend))
        # Suppress routine noise without disabling assertLogs regression checks.
        logging.getLogger().setLevel(logging.CRITICAL)
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    passed = result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped)
    print(f"PASS={passed} FAIL={len(result.failures) + len(result.errors)} SKIP={len(result.skipped)} TOTAL={result.testsRun}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
