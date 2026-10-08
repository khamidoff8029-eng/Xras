"""Interrupted downloads and bounded recovery, using only synthetic local data."""
from email.message import Message
from http.client import IncompleteRead
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock

from player import Client, PlayerError
from playback import PlaybackStop, run_music

TRACK = {"id": "track", "has_file": True, "stream_url": "/api/audio/track/track"}


class InterruptedDownloads(unittest.TestCase):
    def test_real_truncated_length_and_chunked(self):
        class Handler(BaseHTTPRequestHandler):
            mode = "length"
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Connection", "close")
                if self.mode == "length": self.send_header("Content-Length", "100")
                else: self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                self.wfile.write(b"partial" if self.mode == "length" else b"A\r\nshort")
                self.wfile.flush()
                self.close_connection = True
            def log_message(self, *args): pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            client = Client("http://127.0.0.1:%s" % server.server_port, "synthetic-only")
            for mode in ("length", "chunked"):
                with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                    Handler.mode = mode
                    with self.assertRaises(PlayerError): client.download_track(TRACK, directory, threading.Event())
                    self.assertEqual(list(Path(directory).iterdir()), [])
        finally:
            server.shutdown(); server.server_close(); worker.join(2)

    def test_transport_errors_empty_invalid_and_cleanup(self):
        for failure in (IncompleteRead(b"part", 10), ConnectionResetError(), TimeoutError(),
                        ValueError("synthetic unexpected transport"), None, "invalid-length", "invalid-type"):
            with self.subTest(failure=type(failure).__name__), tempfile.TemporaryDirectory() as directory:
                client = Client("http://localhost:8000", "synthetic-only")
                response = Mock()
                headers = Message(); headers["Content-Type"] = "audio/mpeg"
                if failure == "invalid-length": headers["Content-Length"] = "invalid"
                if failure == "invalid-type": headers.replace_header("Content-Type", "text/html")
                response.headers = headers
                response.read.side_effect = [b"partial", failure] if isinstance(failure, Exception) else [b""]
                client.opener = Mock()
                client.opener.open.return_value.__enter__ = Mock(return_value=response)
                client.opener.open.return_value.__exit__ = Mock(return_value=False)
                with self.assertRaises(PlayerError): client.download_track(TRACK, directory, threading.Event())
                self.assertEqual(list(Path(directory).iterdir()), [])

    def test_telemetry_sanitizes_and_keeps_legacy_heartbeat(self):
        client = Client("http://localhost:8000", "synthetic-only")
        client.request = Mock(return_value={"ok": True, "server_time": "synthetic"})
        client.heartbeat()
        self.assertEqual(set(client.request.call_args.args[1]), {"ip", "version"})
        client.report_playback("retrying", "../../private", True, "private/path/secret")
        client.heartbeat()
        payload = client.request.call_args.args[1]
        self.assertEqual(payload["playback_state"], "retrying")
        self.assertIsNone(payload["current_track_id"])
        self.assertIsNone(payload["reported_volume"])
        self.assertIsNone(payload["last_playback_error"])


class RecoveryTests(unittest.TestCase):
    def client(self):
        client = Mock()
        client.config.return_value = {"volume": 40, "current_playlist_id": "p"}
        client.playlist.return_value = {"playlist": {"id": "p"}, "tracks": [TRACK]}
        return client

    def test_retry_then_success(self):
        client, stop, engine, events = self.client(), PlaybackStop(), Mock(), []
        waits = []
        original_wait = stop.wait
        stop.wait = lambda seconds: (waits.append(seconds), original_wait(0))[1]
        def download(track, directory, event):
            if client.download_track.call_count == 1: raise PlayerError("synthetic transient")
            path = Path(directory) / "track.mp3"; path.write_bytes(b"audio"); return path
        client.download_track.side_effect = download
        engine.start.side_effect = lambda *args: stop.set()
        run_music(client, stop, lambda *args: events.append(args), lambda: engine, retry_seconds=30)
        self.assertEqual(client.download_track.call_count, 2)
        self.assertIn(30, waits)
        self.assertEqual(engine.start.call_count, 1)
        self.assertFalse(engine.start.call_args.args[0].exists())

    def check_stop_during_failure(self, unexpected=False, factory_failure=False, application_exit=False):
        client, stop, engine, events = self.client(), PlaybackStop(), Mock(), []
        if application_exit:
            from test_desktop import app_stub
            app = app_stub()
            stop = app.stop
        waiting = threading.Event()
        original_wait = stop.wait
        def wait(seconds):
            self.assertEqual(seconds, 30)
            waiting.set(); return original_wait(seconds)
        stop.wait = wait
        client.download_track.side_effect = ValueError("private/path") if unexpected else PlayerError("synthetic transient")
        factory = Mock(side_effect=RuntimeError("private/path")) if factory_failure else lambda: engine
        worker = threading.Thread(target=run_music, args=(client, stop, lambda *args: events.append(args), factory))
        if application_exit: app.workers = [worker]
        worker.start()
        try:
            self.assertTrue(waiting.wait(3))
            self.assertTrue(worker.is_alive())
            self.assertLessEqual(client.download_track.call_count, 1)
            engine.start.assert_not_called()
            app.close() if application_exit else stop.set()
            worker.join(3)
            self.assertFalse(worker.is_alive())
            self.assertNotIn("private/path", str(events))
            if application_exit:
                app.finish_exit()
                app.root.destroy.assert_called_once()
                app.tray.close.assert_called_once()
        finally:
            stop.set(); worker.join(3)

    def test_manual_stop_during_retry(self): self.check_stop_during_failure()
    def test_application_exit_during_unexpected_failure(self): self.check_stop_during_failure(unexpected=True, application_exit=True)
    def test_engine_initialization_failure_has_backoff(self): self.check_stop_during_failure(factory_failure=True)

    def test_repeated_failures_remain_bounded(self):
        client, stop, engine = self.client(), PlaybackStop(), Mock()
        client.download_track.side_effect = PlayerError("synthetic transient")
        waits = []
        def wait(seconds):
            waits.append(seconds)
            if len(waits) == 3: stop.set()
            return stop.is_set()
        stop.wait = wait
        run_music(client, stop, lambda *args: None, lambda: engine)
        self.assertEqual(waits, [30, 30, 30])
        self.assertEqual(client.download_track.call_count, 3)
        engine.start.assert_not_called()
