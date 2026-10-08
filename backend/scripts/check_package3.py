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
    args = parser.parse_args()
    if args.local_mongo:
        uri = urlsplit(args.local_mongo)
        if (uri.scheme != "mongodb" or uri.hostname not in ("127.0.0.1", "localhost", "::1")
                or uri.username or uri.password or "," in uri.netloc):
            parser.error("Only an unauthenticated loopback replica set is permitted")
    backend = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(backend))
    environment = {
        "XRAS_ENV": "test", "MONGO_URL": "mongodb://127.0.0.1:27017", "DB_NAME": "audit_mock",
        "JWT_SECRET": "synthetic-test-secret-with-at-least-32-bytes",
        "CORS_ORIGINS": "http://localhost:3000", "EMERGENT_LLM_KEY": "synthetic-storage-init-only",
        "XRAS_TEST_MONGO_URL": args.local_mongo, "XRAS_TEST_STANDALONE_MONGO_URL": "",
        "XRAS_PACKAGE9_FRONTEND_BUILD": args.frontend_build,
    }
    # OS paths only: Playwright/Edge requires these, never copy application secrets.
    for name in ("SystemRoot", "SYSTEMROOT", "WINDIR", "PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA", "TEMP", "TMP"):
        if name in os.environ:
            environment[name] = os.environ[name]
    with patch("dotenv.load_dotenv", return_value=False), patch.dict(os.environ, environment, clear=True):
        suite = unittest.defaultTestLoader.discover(str(backend / "tests"), pattern="test_*.py", top_level_dir=str(backend))
        logging.disable(logging.CRITICAL)
        result = unittest.TextTestRunner(verbosity=1).run(suite)
    passed = result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped)
    print(f"PASS={passed} FAIL={len(result.failures) + len(result.errors)} SKIP={len(result.skipped)} TOTAL={result.testsRun}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main())
