import threading
import unittest
import os
import tempfile
import time
import wave
from pathlib import Path
from unittest.mock import Mock

from playback import WindowsAudio
from ui import PlayerView, progress_time


class MusicProgressTests(unittest.TestCase):
    def test_mci_reads_position_and_length_including_paused_position(self):
        engine = WindowsAudio.__new__(WindowsAudio)
        engine.lock = threading.RLock()
        engine.opened = True
        engine.alias = "test"
        engine.command = Mock(side_effect=["120000", "45000", "120000", "45000", "120000", "46000"])
        expected = {"position_ms": 45000, "duration_ms": 120000}
        self.assertEqual(engine.progress(), expected)
        self.assertEqual(engine.progress(), expected)
        self.assertEqual(engine.progress()["position_ms"], 46000)

    def test_invalid_mci_values_are_not_displayed(self):
        engine = WindowsAudio.__new__(WindowsAudio)
        engine.lock, engine.opened, engine.alias = threading.RLock(), True, "test"
        engine.command = Mock(side_effect=["100", "101"])
        self.assertIsNone(engine.progress())

    def test_track_resets_progress_and_remaining_uses_actual_position(self):
        view = PlayerView.__new__(PlayerView)
        view.duration, view.progress, view.title, view.artist = Mock(), Mock(), Mock(), Mock()
        view.music_event("track", {"title": "First", "artist": "Artist"})
        view.music_event("progress", {"position_ms": 45000, "duration_ms": 120000})
        view.duration.set.assert_called_with("0:45 / 2:00  ·  Kalan 1:15")
        view.music_event("track", {"title": "Second", "artist": "Artist"})
        view.progress.configure.assert_called_with(maximum=1, value=0)
        self.assertEqual(progress_time(None), "--:--")

    @unittest.skipUnless(os.name == "nt", "Windows MCI required")
    def test_native_position_pauses_and_resumes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "progress.wav"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(8000)
                audio.writeframes(b"\0\0" * 8000 * 5)
            engine = WindowsAudio()
            try:
                engine.start(path, 0)
                time.sleep(0.3)
                first = engine.progress()
                self.assertIsNotNone(first)
                self.assertGreater(first["position_ms"], 0)
                self.assertGreaterEqual(first["duration_ms"], 4900)
                engine.pause()
                paused = engine.progress()
                time.sleep(0.3)
                self.assertEqual(engine.progress()["position_ms"], paused["position_ms"])
                engine.resume()
                time.sleep(0.3)
                self.assertGreater(engine.progress()["position_ms"], paused["position_ms"])
            finally:
                engine.close()


if __name__ == "__main__":
    unittest.main()
