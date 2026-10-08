from email.message import Message
from io import BytesIO
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
import wave

from player import Client, PlayerError
from playback import WindowsAudio, run_music


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.client = Client("http://localhost:8000", "test-key")
        self.track = {"id": "track", "stream_url": "/api/audio/track/track", "has_file": True}
        self.response = Mock()
        headers = Message()
        headers["Content-Type"] = "audio/mpeg"
        self.response.headers = headers
        self.response.read.side_effect = [b"audio", b""]
        self.client.opener = Mock()
        self.client.opener.open.return_value.__enter__ = Mock(return_value=self.response)
        self.client.opener.open.return_value.__exit__ = Mock(return_value=False)

    def test_download_device_header_and_same_origin_endpoint(self):
        with tempfile.TemporaryDirectory() as folder:
            path = self.client.download_track(self.track, folder, threading.Event())
            self.assertEqual(path.read_bytes(), b"audio")
            self.assertEqual(path.suffix, ".mp3")
        request = self.client.opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://localhost:8000/api/audio/track/track")
        self.assertEqual(request.get_header("X-device-key"), "test-key")

    def test_metadata_cannot_redirect_device_key(self):
        for url in ("https://attacker.example/audio", "/api/audio/track/other"):
            with self.assertRaises(PlayerError):
                self.client.download_track({**self.track, "stream_url": url}, ".", threading.Event())
        self.client.opener.open.assert_not_called()

    def test_playlist_api_contract(self):
        expected = {"playlist": {"id": "playlist"}, "tracks": [self.track]}
        with patch.object(self.client, "request", return_value=expected) as request:
            self.assertEqual(self.client.playlist(), expected)
            request.assert_called_once_with("/player/playlist")
        with patch.object(self.client, "request", return_value={"tracks": "bad"}):
            with self.assertRaises(PlayerError):
                self.client.playlist()

    def test_partial_download_removed_on_network_failure(self):
        self.response.read.side_effect = [b"partial", OSError("network")]
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(PlayerError):
                self.client.download_track(self.track, folder, threading.Event())
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_auth_status_preserved_and_no_key_in_error(self):
        self.client.opener.open.side_effect = HTTPError("http://localhost", 403, "Denied", {}, BytesIO())
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(PlayerError) as raised:
                self.client.download_track(self.track, folder, threading.Event())
        self.assertEqual(raised.exception.status, 403)
        self.assertNotIn(self.client.key, str(raised.exception))


class MusicTests(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.client = Mock()
        self.client.config.return_value = {"volume": 37, "current_playlist_id": "playlist"}
        self.tracks = [{"id": t, "title": t, "has_file": True, "stream_url": f"/api/audio/track/{t}"} for t in ("a", "b")]
        self.client.playlist.return_value = {"playlist": {"id": "playlist"}, "tracks": [{"id": "no-file"}] + self.tracks}
        self.paths, self.events = [], []

        def download(track, directory, stop):
            path = Path(directory) / (track["id"] + ".mp3")
            path.write_bytes(b"test-audio")
            self.paths.append(path)
            return path
        self.client.download_track.side_effect = download
        self.engine = Mock()
        self.engine.playing.return_value = False

    def emit(self, *event):
        self.events.append(event)

    def test_order_wrap_skip_missing_volume_and_cleanup(self):
        def start(path, volume):
            self.assertTrue(path.exists())
            if self.engine.start.call_count == 3:
                self.stop.set()
        self.engine.start.side_effect = start
        run_music(self.client, self.stop, self.emit, lambda: self.engine, poll_seconds=0)
        self.assertEqual([c.args[0].stem for c in self.engine.start.call_args_list], ["a", "b", "a"])
        self.assertEqual([c.args[1] for c in self.engine.start.call_args_list], [37, 37, 37])
        self.assertTrue(all(not p.exists() for p in self.paths))
        self.engine.close.assert_called()

    def test_bad_first_track_does_not_block_next_track(self):
        download = self.client.download_track.side_effect
        def fail_first(track, directory, stop):
            if track["id"] == "a":
                raise PlayerError("Unavailable", 404)
            return download(track, directory, stop)
        self.client.download_track.side_effect = fail_first
        self.engine.start.side_effect = lambda *args: self.stop.set()
        run_music(self.client, self.stop, self.emit, lambda: self.engine)
        self.assertEqual(self.engine.start.call_args.args[0].stem, "b")

    def test_network_outage_then_retry(self):
        self.client.config.side_effect = [PlayerError("Network"), {"volume": 50}]
        self.engine.start.side_effect = lambda *args: self.stop.set()
        run_music(self.client, self.stop, self.emit, lambda: self.engine, retry_seconds=0)
        self.assertEqual(self.client.config.call_count, 2)
        self.engine.start.assert_called_once()

    def test_empty_or_inactive_playlist_does_not_play(self):
        self.client.playlist.return_value = {"playlist": None, "tracks": self.tracks}
        def emit(*event):
            if event[0] == "music" and "Uygun parça" in event[1]:
                self.stop.set()
        run_music(self.client, self.stop, emit, lambda: self.engine)
        self.engine.start.assert_not_called()
        self.client.download_track.assert_not_called()

    def test_403_stops_music_and_shared_session(self):
        self.client.download_track.side_effect = PlayerError("Inactive", 403)
        run_music(self.client, self.stop, self.emit, lambda: self.engine)
        self.assertTrue(self.stop.is_set())
        self.engine.start.assert_not_called()
        self.assertEqual(self.client.download_track.call_count, 1)

    def test_volume_and_active_scope_rechecked_during_playback(self):
        self.client.config.side_effect = [{"volume": 50, "current_playlist_id": "playlist"}, PlayerError("Inactive", 403)]
        self.engine.playing.return_value = True
        with patch("playback.time.monotonic", side_effect=[0, 31]):
            run_music(self.client, self.stop, self.emit, lambda: self.engine, poll_seconds=0)
        self.assertTrue(self.stop.is_set())
        self.assertEqual(self.client.config.call_count, 2)
        self.engine.close.assert_called()


@unittest.skipUnless(os.name == "nt", "Windows audio required")
class NativeAudioTests(unittest.TestCase):
    def test_real_windows_wav_and_mp3_play_and_stop(self):
        fixture = Path(__file__).resolve().parents[2] / "backend/tests/fixtures/silence.mp3"
        with tempfile.TemporaryDirectory() as folder:
            wav = Path(folder) / "test.wav"
            with wave.open(str(wav), "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(8000)
                file.writeframes(b"\x00\x00" * 8000)
            for path in (wav, fixture):
                with self.subTest(format=path.suffix):
                    engine = WindowsAudio()
                    try:
                        engine.start(path, 0)  # Real media engine, muted test.
                        self.assertTrue(engine.playing())
                        engine.set_volume(25)
                        engine.set_volume(0)
                        deadline = time.monotonic() + 3
                        while engine.playing() and time.monotonic() < deadline:
                            time.sleep(0.02)
                        self.assertFalse(engine.playing(), "Natural track end was not detected")
                    finally:
                        engine.close()
                    self.assertFalse(engine.opened)


if __name__ == "__main__":
    unittest.main()
