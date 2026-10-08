import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock

from player import App, Client, PlayerError, Settings, run_session
from release import VERSION


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.requests = []
        self.status = 200
        self.config = {"device_id": "device-1", "name": "Test Player", "volume": 50,
                       "current_playlist_id": None, "playlist": None}
        case = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                case.requests.append((self.path, self.headers.get("X-Device-Key"), None))
                self.respond(case.config)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                case.requests.append((self.path, self.headers.get("X-Device-Key"), body))
                self.respond({"ok": True, "server_time": "2026-10-06T12:00:00+00:00"})

            def respond(self, data):
                self.send_response(case.status)
                if case.status == 302:
                    self.send_header("Location", "/redirected")
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        self.client = Client(self.address, "xpk_test-only")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def test_config_and_heartbeat_http_contract(self):
        self.assertEqual(self.client.config(), self.config)
        self.assertTrue(self.client.heartbeat()["ok"])
        self.assertEqual([r[0] for r in self.requests], ["/api/player/config", "/api/player/heartbeat"])
        self.assertTrue(all(r[1] == "xpk_test-only" for r in self.requests))
        self.assertEqual(self.requests[1][2]["version"], VERSION)
        self.assertIn("ip", self.requests[1][2])

    def test_api_suffix_not_duplicated(self):
        Client(self.address + "/api/", "key").config()
        self.assertEqual(self.requests[0][0], "/api/player/config")

    def test_401_and_403(self):
        for status in (401, 403):
            self.status = status
            with self.assertRaises(PlayerError) as raised:
                self.client.config()
            self.assertEqual(raised.exception.status, status)
            self.assertNotIn(self.client.key, str(raised.exception))
            if status == 401:
                self.assertEqual(str(raised.exception), "Cihaz anahtarı geçersiz veya yetkisiz.")

    def test_redirect_does_not_forward_key(self):
        self.status = 302
        with self.assertRaises(PlayerError):
            self.client.config()
        self.assertEqual(len(self.requests), 1)

    def test_invalid_config(self):
        self.config["volume"] = "50"
        with self.assertRaises(PlayerError):
            self.client.config()

    def test_invalid_setup(self):
        for address, key in [("ftp://host", "key"), (self.address + "/other", "key"),
                             ("http://user:password@host", "key"), (self.address, ""),
                             (self.address, "bad\nkey")]:
            with self.assertRaises(PlayerError):
                Client(address, key)


class SessionTests(unittest.TestCase):
    def test_validate_save_immediate_and_periodic_heartbeat(self):
        client, stop, save = Mock(), Mock(), Mock()
        client.config.return_value = {"device_id": "test"}
        client.heartbeat.return_value = {"server_time": "now"}
        stop.is_set.return_value = False
        stop.wait.side_effect = [False, True]
        events = []
        run_session(client, stop, lambda *event: events.append(event), save)
        client.config.assert_called_once()
        save.assert_called_once_with(client)
        self.assertEqual(client.heartbeat.call_count, 2)
        self.assertEqual([call.args for call in stop.wait.call_args_list], [(30,), (30,)])
        self.assertEqual([event[0] for event in events], ["config", "online", "online", "stopped"])

    def test_invalid_key_never_saved_or_heartbeated(self):
        client, stop, save = Mock(), Mock(), Mock()
        stop.is_set.return_value = False
        client.config.side_effect = PlayerError("Denied", 401)
        run_session(client, stop, Mock(), save)
        save.assert_not_called()
        client.heartbeat.assert_not_called()
        stop.wait.assert_not_called()

    def test_401_error_survives_ui_stop_event_and_unlocks_form(self):
        import queue
        from playback import PlaybackStop
        app = App.__new__(App)
        app.root = Mock()
        app.events = queue.Queue()
        app.generation = 1
        app.stop = PlaybackStop()
        app.status = Mock()
        app.button = Mock()
        app.entries = [Mock(), Mock()]
        message = "Cihaz anahtarı geçersiz veya yetkisiz."
        app.events.put((1, "error", message))
        app.events.put((1, "stopped", None))
        app.poll()
        app.status.set.assert_called_once_with(message)
        app.button.configure.assert_called_once_with(state="normal")
        for entry in app.entries:
            entry.configure.assert_called_once_with(state="normal")

    def test_network_failure_retries(self):
        client, stop = Mock(), Mock()
        stop.is_set.return_value = False
        stop.wait.side_effect = [False, True]
        client.config.side_effect = [PlayerError("Network error"), {}]
        client.heartbeat.return_value = {"server_time": "now"}
        run_session(client, stop, Mock())
        self.assertEqual(client.config.call_count, 2)
        client.heartbeat.assert_called_once()

    def test_passive_after_connection_stops(self):
        client, stop = Mock(), Mock()
        stop.is_set.return_value = False
        client.heartbeat.side_effect = PlayerError("Inactive", 403)
        run_session(client, stop, Mock())
        stop.wait.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows DPAPI required")
class WindowsTests(unittest.TestCase):
    def test_dpapi_save_load_no_plaintext_key(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / "settings.json")
            client = Client("http://localhost:8000", "xpk_secret-test-only")
            settings.save(client)
            self.assertNotIn(client.key, settings.path.read_text())
            restored = settings.load()
            self.assertEqual(restored.key, client.key)
            self.assertEqual(restored.base, client.base)
            self.assertFalse(settings.path.with_suffix(".tmp").exists())

    def test_corrupt_settings_are_reported(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings(Path(directory) / "settings.json")
            self.assertIsNone(settings.load())
            settings.path.write_text("invalid json")
            with self.assertRaises(PlayerError):
                settings.load()

    def test_window_starts_and_closes_without_network(self):
        import tkinter as tk
        from unittest.mock import patch
        root = tk.Tk()
        root.withdraw()
        try:
            with patch.object(Settings, "load", return_value=None):
                app = App(root)
                root.update()
                self.assertEqual(app.status.get(), "Bağlantı bekleniyor")
        finally:
            if "app" in locals():
                app.close()
            else:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
