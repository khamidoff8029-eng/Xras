"""Storefront controls, backend volume priority and real Tk layout regressions."""
import os
from pathlib import Path
import tempfile
import threading
import wave
import unittest
from unittest.mock import Mock, patch

from errors import PlayerError
from playback import PlaybackStop, WindowsAudio
from player import App, run_session
from ui import PlayerView, connection_display


class ControlTests(unittest.TestCase):
    def test_pause_keeps_audio_file_and_heartbeat_session_alive(self):
        stop, engine = PlaybackStop(), Mock()
        stop.bind(engine)
        client = Mock()
        client.config.return_value = {}
        client.heartbeat.return_value = {"server_time": "test"}
        online = threading.Event()
        worker = threading.Thread(target=run_session, args=(client, stop, lambda kind, value: online.set() if kind == "online" else None))
        worker.start()
        try:
            self.assertTrue(online.wait(2))
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "track.mp3"
                path.write_bytes(b"test")
                self.assertTrue(stop.start_audio(engine, path, 50))
                self.assertTrue(stop.toggle_pause())
                engine.pause.assert_called_once()
                self.assertFalse(stop.is_set())
                self.assertTrue(worker.is_alive())
                self.assertTrue(path.exists())
                self.assertFalse(stop.toggle_pause())
                engine.resume.assert_called_once()
                engine.close.assert_not_called()
        finally:
            stop.set()
            worker.join(2)
        self.assertFalse(worker.is_alive())

    def test_pause_requested_during_download_applies_to_new_audio(self):
        stop, engine = PlaybackStop(), Mock()
        self.assertTrue(stop.toggle_pause())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "track.mp3"
            path.write_bytes(b"test")
            stop.start_audio(engine, path, 50)
            engine.pause.assert_called_once()
            stop.set()
            self.assertFalse(path.exists())

    def test_changed_backend_volume_wins_and_unchanged_config_preserves_local(self):
        stop, engine = PlaybackStop(), Mock()
        stop.bind(engine)
        self.assertEqual(stop.sync_volume(50), 50)
        stop.active_audio = True
        stop.set_local_volume(27)
        self.assertEqual(stop.sync_volume(50), 27)
        engine.set_volume.assert_called_with(27)
        self.assertEqual(stop.sync_volume(80), 80)
        engine.set_volume.assert_called_with(80)
        self.assertIsNone(stop.local_volume)
        stop.set()
        engine.reset_mock()
        stop.set_local_volume(100)
        stop.toggle_pause()
        engine.set_volume.assert_not_called()
        engine.resume.assert_not_called()

    def test_pause_failure_does_not_change_button_state(self):
        stop, engine = PlaybackStop(), Mock()
        stop.bind(engine)
        stop.active_audio = True
        engine.pause.side_effect = PlayerError("Test pause error")
        with self.assertRaises(PlayerError):
            stop.toggle_pause()
        self.assertFalse(stop.paused)

    def test_paused_native_audio_remains_current_track(self):
        audio = WindowsAudio.__new__(WindowsAudio)
        audio.lock = threading.RLock()
        audio.opened = True
        audio.alias = "test"
        audio.command = Mock(return_value="paused")
        self.assertTrue(audio.playing())
        audio.pause()
        audio.command.assert_called_with("pause test")
        audio.resume()
        audio.command.assert_called_with("resume test")

    def test_staff_ui_has_no_playback_control_and_volume_keeps_connection(self):
        app = App.__new__(App)
        app.exiting = False
        app.stop = PlaybackStop()
        app.view, app.music_status = Mock(), Mock()
        app.set_volume(34)
        self.assertFalse(hasattr(App, "toggle_playback"))
        self.assertFalse(hasattr(PlayerView, "toggle_play"))
        self.assertFalse(app.stop.paused)
        self.assertFalse(app.stop.is_set())
        self.assertEqual(app.stop.local_volume, 34)

    def test_status_has_compact_connected_indicator_and_clear_401(self):
        self.assertEqual(connection_display("Bağlı — Son heartbeat (UTC): test"), ("Bağlı", "#15803D", ""))
        message = "Cihaz anahtarı geçersiz veya yetkisiz."
        self.assertEqual(connection_display(message)[2], message)
        self.assertEqual(connection_display("Bağlantı durduruldu.")[0], "Bağlı değil")

    def test_stale_volume_event_does_not_overwrite_local_adjustment(self):
        app = Mock()
        app.stop = PlaybackStop()
        app.stop.sync_volume(50)
        app.stop.set_local_volume(72)
        view = PlayerView.__new__(PlayerView)
        view.app = app
        view.sync_volume = Mock()
        view.music_event("volume", 50)
        view.sync_volume.assert_called_once_with(72)

    def test_programmatic_slider_change_does_not_create_local_override(self):
        view = PlayerView.__new__(PlayerView)
        view.app = Mock()
        view.app.stop = PlaybackStop()
        view.volume_text = Mock()
        view.programmatic_volume = 80
        view.syncing_volume = False
        view.connected = True
        view.volume_changed("80")
        view.app.set_volume.assert_not_called()
        view.volume_changed("35")
        view.app.set_volume.assert_called_once_with(35)


@unittest.skipUnless(os.name == "nt", "Windows Tk UI required")
class NativeLayoutTests(unittest.TestCase):
    def test_duration_progress_and_flow_do_not_overlap(self):
        from tkinter import ttk
        view = self.app.view
        view.music_event('progress', {'position_ms': 5075000, 'duration_ms': 13200000})
        self.root.deiconify()
        for width in (640, 700, 760):
            self.root.geometry("%dx530" % width)
            self.root.update()
            widgets = (view.duration_label, view.progress, view.flow_label, view.slider.master)
            for upper, lower in zip(widgets, widgets[1:]):
                self.assertLessEqual(upper.winfo_rooty() + upper.winfo_height(), lower.winfo_rooty())
            self.assertGreaterEqual(view.duration_label.winfo_width(), view.duration_label.winfo_reqwidth())
        style = ttk.Style(self.root)
        self.assertEqual(style.lookup(view.progress.cget('style'), 'troughcolor'), '#35425A')
        self.assertEqual(style.lookup(view.progress.cget('style'), 'background'), '#C5A059')
        self.assertFalse(hasattr(view, 'next_button'))
        self.assertFalse(hasattr(view, 'previous_button'))

    def test_real_position_label_and_progress_are_read_only(self):
        view=self.app.view
        view.music_event('progress',{'position_ms':5075000,'duration_ms':13200000})
        self.assertEqual(view.duration.get(),'01:24:35 / 03:40:00  ·  Kalan 02:15:25')
        self.assertEqual(float(view.progress.cget('value')),5075000)
        self.assertEqual(float(view.progress.cget('maximum')),13200000)
        view.music_event('track', {'title': 'Next', 'artist': 'Artist'})
        self.assertEqual(float(view.progress.cget('value')), 0)
        self.assertEqual(float(view.progress.cget('maximum')), 1)
        view.music_event('progress', {'position_ms': None, 'duration_ms': None})
        self.assertIn('Kalan —:—:—', view.duration.get())
        view.music_event('progress', {'position_ms': 5075000, 'duration_ms': 13200000})
        self.assertFalse(view.progress.bind('<Button-1>'))
        self.assertFalse(view.progress.bind('<KeyPress-Right>'))
        view.progress.event_generate('<Button-1>');self.root.update()
        self.assertEqual(float(view.progress.cget('value')),5075000)

    def setUp(self):
        import tkinter as tk
        self.root = tk.Tk()
        self.root.withdraw()
        with patch("player.Settings.load", return_value=None):
            self.app = App(self.root, autostart=Mock(enabled=Mock(return_value=False)))
        self.root.update_idletasks()

    def tearDown(self):
        self.app.close()

    def test_settings_hidden_key_masked_and_not_on_main_screen(self):
        view = self.app.view
        self.assertEqual(view.settings_window.state(), "withdrawn")
        self.assertEqual(view.entries[1].cget("show"), "*")
        self.assertIsNot(view.entries[1].winfo_toplevel(), self.root)
        self.assertEqual(self.root.title(), "XRAS - PLAYER")
        view.open_settings()
        self.root.update_idletasks()
        self.assertEqual(view.settings_window.state(), "normal")
        view.hide_settings()
        self.assertEqual(view.settings_window.state(), "withdrawn")

    def test_track_details_volume_and_missing_branch_are_honest(self):
        view = self.app.view
        view.config_received({"name": "Test Store", "volume": 63})
        view.music_event("track", {"title": "A long test title " * 5, "artist": "Test Artist"})
        self.assertEqual(view.artist.get(), "Test Artist")
        self.assertEqual(view.branch.get(), "Şube bilgisi paylaşılmadı")
        self.assertEqual(view.volume_text.get(), "%63")
        self.root.deiconify()
        for width, height in ((640, 510), (700, 510), (760, 550)):
            view.resize(Mock(widget=self.root, width=width))
            self.root.geometry(f"{width}x{height}")
            self.root.update()
            self.assertEqual(int(view.title_label.cget("wraplength")), width - 282)
            self.assertEqual(view.slider.master.grid_info()["column"], 1)
            self.assertGreaterEqual(view.cover.winfo_height(), view.cover.winfo_reqheight())
            self.assertGreaterEqual(self.root.winfo_height(), self.root.winfo_reqheight())
            self.assertFalse(hasattr(view, "play"))
        view.config_received({"name": "Test Store", "volume": 63, "branch_name": "Test Branch"})
        self.assertEqual(view.branch.get(), "Test Branch")

    def test_poll_metadata_and_stop_reset_controls_preserving_401(self):
        view = self.app.view
        self.app.events.put((self.app.generation, "track", {"title": "Test Title", "artist": "Test Artist"}))
        self.root.after_cancel(self.app.poll_id)
        self.app.poll()
        self.assertEqual(view.title.get(), "Test Title")
        error = "Cihaz anahtarı geçersiz veya yetkisiz."
        self.app.events.put((self.app.generation, "error", error))
        self.app.events.put((self.app.generation, "stopped", None))
        self.root.after_cancel(self.app.poll_id)
        self.app.poll()
        self.assertEqual(view.notice.get(), error)
        self.assertFalse(view.connected)
        self.assertEqual(str(view.slider.cget("state")), "disabled")
        self.assertTrue(all(str(entry.cget("state")) == "normal" for entry in self.app.entries))

    def test_announcement_window_limits_text_and_requires_real_quota(self):
        view = self.app.view
        self.assertEqual(view.allowance.get(), "Hakkınız: -- / --")
        self.assertFalse(hasattr(view, "play"))
        self.assertFalse(view.cover.bind("<Button-1>"))
        self.assertFalse(view.cover.bind("<space>"))
        view.open_announcement()
        self.root.update()
        self.assertEqual(view.announcement_count.get(), "0 / 100")
        self.assertGreaterEqual(view.announcement_window.winfo_height(), view.announcement_window.winfo_reqheight())
        self.assertEqual(str(view.publish_button.cget("state")), "disabled")
        self.assertTrue(view.publish_button.cget("command"))
        view.announcement_text.insert("1.0", "Türkçe anons " * 15)
        self.root.update()
        self.assertEqual(view.announcement_count.get(), "100 / 100")
        self.assertEqual(len(view.announcement_text.get("1.0", "end-1c")), 100)
        view.announcement_text.delete("1.0", "end")
        self.root.update()
        self.assertEqual(view.announcement_count.get(), "0 / 100")
        window = view.announcement_window
        view.open_announcement()
        self.assertIs(view.announcement_window, window)
        view.hide_auxiliary()
        self.assertEqual(window.state(), "withdrawn")
        self.assertFalse(self.app.stop.is_set())


@unittest.skipUnless(os.name == "nt", "Windows MCI required")
class NativeControlTests(unittest.TestCase):
    def test_real_muted_wav_pause_volume_continue_and_cleanup(self):
        stop = PlaybackStop()
        engine = WindowsAudio()
        stop.bind(engine)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pause-test.wav"
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(8000)
                output.writeframes(b"\x00\x00" * 8000 * 4)
            try:
                stop.start_audio(engine, path, 0)
                self.assertTrue(stop.toggle_pause())
                self.assertTrue(engine.playing())
                self.assertEqual(engine.command(f"status {engine.alias} mode"), "paused")
                stop.set_local_volume(0)
                self.assertFalse(stop.toggle_pause())
                self.assertEqual(engine.command(f"status {engine.alias} mode"), "playing")
            finally:
                stop.set()
            self.assertIsNone(engine.thread)
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
