import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
import wave

from player import App, run_session
from playback import PlaybackStop, WindowsAudio, run_music


class StopTests(unittest.TestCase):
    def test_stop_closes_audio_and_removes_file_during_blocked_config(self):
        stop = PlaybackStop()
        waiting, release = threading.Event(), threading.Event()
        engine = Mock()
        engine.playing.return_value = True
        client = Mock()
        call_count = 0
        def config():
            nonlocal call_count
            call_count += 1
            if call_count == 2:
                waiting.set()
                release.wait(5)
            return {"volume": 50, "current_playlist_id": "playlist"}
        client.config.side_effect = config
        client.playlist.return_value = {"playlist": {"id": "playlist"}, "tracks": [{"id": "track", "has_file": True, "stream_url": "/api/audio/track/track"}]}
        paths = []
        def download(track, folder, stop):
            path = Path(folder) / "track.mp3"
            path.write_bytes(b"audio")
            paths.append(path)
            return path
        client.download_track.side_effect = download
        with patch("playback.time.monotonic", side_effect=[0, 31, 32]):
            thread = threading.Thread(target=run_music, args=(client, stop, Mock(), lambda: engine), kwargs={"poll_seconds": 0})
            thread.start()
            try:
                self.assertTrue(waiting.wait(3))
                self.assertTrue(paths[0].exists())
                stop.set()
                engine.close.assert_called()
                self.assertFalse(paths[0].exists())
                self.assertTrue(thread.is_alive(), "Test did not hold the network request")
            finally:
                release.set()
                thread.join(3)
            self.assertFalse(thread.is_alive())
            engine.set_volume.assert_not_called()

    def test_late_download_cannot_restart_stopped_audio(self):
        stop, engine = PlaybackStop(), Mock()
        stop.bind(engine)
        stop.set()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "late.mp3"
            path.write_bytes(b"audio")
            self.assertFalse(stop.start_audio(engine, path, 50))
            self.assertFalse(path.exists())
        engine.start.assert_not_called()

    def test_cancelled_config_does_not_save_old_key_or_send_heartbeat(self):
        stop, client, save = PlaybackStop(), Mock(), Mock()
        def config():
            stop.set()
            return {}
        client.config.side_effect = config
        run_session(client, stop, Mock(), save)
        save.assert_not_called()
        client.heartbeat.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows UI and media required")
class WindowsStopTests(unittest.TestCase):
    def test_audio_created_on_worker_is_closed_from_ui_thread(self):
        stop = PlaybackStop()
        ready, finish = threading.Event(), threading.Event()
        errors, engines = [], []
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.wav"
            with wave.open(str(path), "wb") as file:
                file.setnchannels(1)
                file.setsampwidth(2)
                file.setframerate(8000)
                file.writeframes(b"\x00\x00" * 8000 * 5)
            def worker():
                try:
                    engine = WindowsAudio()
                    engines.append(engine)
                    stop.bind(engine)
                    stop.start_audio(engine, path, 0)
                    ready.set()
                    finish.wait(5)
                except Exception as error:
                    errors.append(str(error))
                    ready.set()
            thread = threading.Thread(target=worker)
            thread.start()
            try:
                self.assertTrue(ready.wait(3))
                self.assertFalse(errors, errors)
                self.assertTrue(engines[0].playing())
                stop.set()
                self.assertFalse(engines[0].playing())
                self.assertFalse(path.exists())
            finally:
                finish.set()
                thread.join(3)

    def test_auto_connect_manual_stop_new_key_and_stale_events(self):
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        gates, started, saved = [], [], []
        def session(client, stop, emit, save):
            gate = threading.Event()
            gates.append(gate)
            started.append((client, stop, emit, save))
            gate.wait(5)  # Simulate an outstanding request, unaffected by stop.
        old = Mock(base="http://localhost:8000/api", key="old-test-key")
        try:
            with patch("player.Settings.load", return_value=old), patch("player.run_session", side_effect=session), patch("player.Settings.save", side_effect=lambda client: saved.append(client.key)):
                app = App(root)
                root.update()  # Existing automatic startup connection remains enabled.
                deadline = time.monotonic() + 2
                while not started and time.monotonic() < deadline:
                    root.update()
                    time.sleep(0.01)
                self.assertEqual(len(started), 1)
                self.assertTrue(all(str(entry.cget("state")) == "disabled" for entry in app.entries))
                old_generation = app.generation
                app.stop_connection()
                self.assertTrue(started[0][1].is_set())
                self.assertTrue(all(str(entry.cget("state")) == "normal" for entry in app.entries))
                app.address.set("http://localhost:8001")
                app.key.set("new-test-key")
                app.connect()
                deadline = time.monotonic() + 2
                while len(started) < 2 and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertEqual(len(started), 2, "Old blocked worker prevented reconnect")
                self.assertEqual(started[1][0].key, "new-test-key")
                self.assertEqual(started[1][0].base, "http://localhost:8001/api")
                started[0][3](started[0][0])  # Late old config cannot overwrite settings.
                self.assertEqual(saved, [])
                started[1][3](started[1][0])
                self.assertEqual(saved, ["new-test-key"])
                app.events.put((old_generation, "stopped", None))
                app.events.put((old_generation, "online", "old-server-time"))
                root.after_cancel(app.poll_id)
                app.poll()
                self.assertFalse(app.stop.is_set())
                self.assertEqual(app.status.get(), "Config doğrulanıyor…")
                app.stop_connection()
        finally:
            for gate in gates:
                gate.set()
            if 'app' in locals():
                for worker in app.workers:
                    worker.join(2)
                app.close()
            else:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
