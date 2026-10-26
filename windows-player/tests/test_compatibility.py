"""Python 3.8 baseline and TLS safety; no live API or real credentials."""
import ast
import os
from pathlib import Path
import ssl
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import URLError
from urllib.request import HTTPSHandler

from compatibility import secure_tls_context, tls_error_message, validate_runtime
from errors import PlayerError
from player import Client
from check_https import probe


class CompatibilityTests(unittest.TestCase):
    def test_runtime_source_parses_as_python_38(self):
        folder = Path(__file__).resolve().parents[1]
        for source in folder.glob("*.py"):
            with self.subTest(source=source.name):
                ast.parse(source.read_text(encoding="utf-8"), filename=source.name, feature_version=(3, 8))

    def test_runtime_policy_preserves_modern_windows_and_requires_38_on_7(self):
        validate_runtime((3, 8, 10), (6, 1))
        validate_runtime((3, 12, 10), (10, 0))
        for python, windows in (((3, 7, 9), (6, 1)), ((3, 10, 0), (6, 1)), ((3, 8, 10), (6, 0))):
            with self.assertRaises(PlayerError):
                validate_runtime(python, windows)

    def test_windows7_requires_sp1_even_when_python_is_compatible(self):
        with self.assertRaises(PlayerError):
            validate_runtime((3, 8, 10), (6, 1), service_pack_major=0)
        validate_runtime((3, 8, 10), (6, 1), service_pack_major=1)
        validate_runtime((3, 12, 10), (10, 0), service_pack_major=0)

    def test_detected_windows7_service_pack_is_checked(self):
        from types import SimpleNamespace
        version = SimpleNamespace(major=6, minor=1, service_pack_major=0)
        with patch("compatibility.sys.getwindowsversion", return_value=version):
            with self.assertRaises(PlayerError):
                validate_runtime((3, 8, 10))
            version.service_pack_major = 1
            validate_runtime((3, 8, 10))

    def test_tls_requires_12_certificate_and_hostname_verification(self):
        context = secure_tls_context()
        self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertIsNone(context.keylog_filename)

    def test_inherited_sslkeylogfile_cannot_export_session_secrets(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tls-session-keys.txt"
            with patch.dict(os.environ, {"SSLKEYLOGFILE": str(path)}):
                context = secure_tls_context()
            self.assertIsNone(context.keylog_filename)
            self.assertFalse(path.exists())

    def test_https_uses_secure_handler_and_never_follows_redirects(self):
        client = Client("https://example.invalid", "test-only-value")
        handler = next(h for h in client.opener.handlers if isinstance(h, HTTPSHandler))
        self.assertEqual(handler._context.minimum_version, ssl.TLSVersion.TLSv1_2)
        redirect = next(h for h in client.opener.handlers if h.__class__.__name__ == "NoRedirect")
        self.assertIsNone(redirect.redirect_request(None, None, 302, "", {}, "http://other.invalid"))

    def test_tls_errors_are_actionable_without_echoing_exception_contents(self):
        error = ssl.SSLCertVerificationError("sensitive-test-exception-text")
        message = tls_error_message(URLError(error))
        self.assertIn("sertifikası", message)
        self.assertNotIn("sensitive-test", message)
        self.assertIn("TLS", tls_error_message(ssl.SSLError("private-test-content")))
        self.assertIsNone(tls_error_message(URLError("plain network error")))

    def test_config_certificate_failure_cannot_trigger_plain_http_fallback(self):
        client = Client("https://example.invalid", "test-only-value")
        with patch.object(client.opener, "open", side_effect=URLError(ssl.SSLCertVerificationError("test"))) as request:
            with self.assertRaises(PlayerError) as raised:
                client.config()
        self.assertIn("sertifikası", str(raised.exception))
        self.assertEqual(request.call_count, 1)
        self.assertTrue(request.call_args.args[0].full_url.startswith("https://"))

    def test_tls_probe_rejects_credential_urls_without_connecting(self):
        with patch("check_https.socket.create_connection") as connect:
            for address in ("http://example.invalid", "https://user:pass@example.invalid", "https://example.invalid?auth=test"):
                with self.assertRaises(PlayerError):
                    probe(address)
        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
