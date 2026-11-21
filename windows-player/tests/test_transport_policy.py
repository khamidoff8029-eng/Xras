"""Transport policy before any request; synthetic keys only."""
import unittest
from unittest.mock import patch

from player import Client, NoRedirect
from errors import PlayerError


class TransportPolicyTests(unittest.TestCase):
    def test_first_pairing_has_no_hosted_provider_default(self):
        from player import DEFAULT_SERVER_ADDRESS
        self.assertEqual(DEFAULT_SERVER_ADDRESS, "")
        self.assertEqual(Client("https://player.example.invalid", "synthetic-test-key").base,
                         "https://player.example.invalid/api")

    def test_loopback_http_allowed(self):
        for address in ("http://localhost:8000", "http://LOCALHOST/api",
                        "http://127.0.0.1:8000", "http://127.12.0.1", "http://[::1]:8000/api"):
            with self.subTest(address=address):
                self.assertTrue(Client(address, "synthetic-test-key").base.endswith("/api"))

    def test_remote_http_rejected_before_opener_creation(self):
        for address in ("http://192.168.1.10", "http://10.0.0.1", "http://example.invalid",
                        "http://localhost.example.invalid", "http://127.0.0.1.example.invalid",
                        "http://[::]", "http://[2001:db8::1]", "http://2130706433",
                        "http://127.1", "http://0x7f000001", "http://localhost."):
            with self.subTest(address=address), patch("player.build_opener") as opener:
                with self.assertRaises(PlayerError) as caught:
                    Client(address, "synthetic-test-key")
                opener.assert_not_called()
                self.assertNotIn("synthetic-test-key", str(caught.exception))

    def test_remote_https_and_redirect_policy_preserved(self):
        client = Client("https://example.invalid/api", "synthetic-test-key")
        self.assertTrue(any(isinstance(handler, NoRedirect) for handler in client.opener.handlers))
