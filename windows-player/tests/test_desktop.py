"""Stage 3 lifecycle tests; no actual startup registration or device credentials."""
import os
from pathlib import Path
import queue
import tempfile
import subprocess
import sys
import threading
import unittest
from unittest.mock import Mock, patch
import uuid

from desktop import AutoStart, SingleInstance, WindowsTray, startup_command
from errors import PlayerError
from player import App, main, run_session
from playback import PlaybackStop, WindowsAudio, run_music


def app_stub():
    app = App.__new__(App)
    app.root = Mock()
    app.root.after.return_value = "after-id"
    app.exiting = False
    app.tray = Mock()
    app.tray.ensure_visible.return_value = True
    app.instance = Mock()
    app.instance.open_requested.return_value = False
    app.stop = PlaybackStop()
    app.sessions = [app.stop]
    app.workers = []
    app.session_lock = threading.Lock()
    app.generation = 3
    app.status, app.music_status = Mock(), Mock()
    app.button, app.entries = Mock(), [Mock(), Mock()]
    app.poll_id = "poll"
    app.events, app.desktop_events = queue.Queue(), queue.Queue()
    return app


class LifecycleTests(unittest.TestCase):
    def test_second_launch_exits_without_creating_ui_or_workers(self):
        instance = Mock(primary=False)
        with patch("desktop.SingleInstance", return_value=instance), patch("player.tk.Tk") as root:
            main()
        root.assert_not_called()
        instance.close.assert_called_once()

    def test_app_wires_x_to_tray_and_preserves_saved_auto_connect(self):
        class Variable:
            def __init__(self, value=None):
                self.value = value
            def get(self):
                return self.value
            def set(self, value):
                self.value = value
        root = Mock()
        autostart = Mock()
        autostart.enabled.return_value = True
        saved = Mock(base="http://localhost:8000/api", key="saved-test-value")
        tray_factory = Mock()
        with patch("player.tk.StringVar", Variable), patch("player.tk.BooleanVar", Variable), patch("player.PlayerView"), patch("player.Settings.load", return_value=saved):
            app = App(root, instance=Mock(), tray_factory=tray_factory, autostart=autostart)
        root.protocol.assert_called_once_with("WM_DELETE_WINDOW", app.hide_to_tray)
        root.after.assert_any_call(0, app.connect)
        self.assertTrue(app.address.get() == saved.base and app.key.get() == saved.key)
        self.assertTrue(app.start_at_login.get())
        self.assertEqual(app.tray, tray_factory.return_value)
        autostart.set_enabled.assert_not_called()

    def test_window_x_hides_without_stopping_playback_or_heartbeat(self):
        app = app_stub()
        engine = Mock()
        app.stop.bind(engine)
        app.hide_to_tray()
        app.root.withdraw.assert_called_once()
        self.assertFalse(app.stop.is_set())
        engine.close.assert_not_called()
        app.root.destroy.assert_not_called()

    def test_failed_tray_does_not_hide_and_strand_player(self):
        app = app_stub()
        app.tray.ensure_visible.return_value = False
        app.hide_to_tray()
        app.root.withdraw.assert_not_called()
        self.assertFalse(app.stop.is_set())

    def test_tray_open_and_duplicate_launch_restore_window(self):
        for duplicate in (False, True):
            app = app_stub()
            app.instance.open_requested.return_value = duplicate
            if not duplicate:
                app.desktop_events.put("open")
            app.poll()
            app.root.deiconify.assert_called_once()
            app.root.lift.assert_called_once()
            self.assertFalse(app.stop.is_set())

    def test_exit_stops_audio_files_and_all_sessions_before_destroy(self):
        app = app_stub()
        worker = Mock()
        worker.is_alive.return_value = True
        app.workers = [worker]
        previous = PlaybackStop()
        app.sessions.append(previous)
        engine = Mock()
        app.stop.bind(engine)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audio.mp3"
            path.write_bytes(b"test")
            app.stop.files.add(path)
            app.desktop_events.put("exit")
            app.poll()
            self.assertTrue(app.stop.is_set())
            self.assertTrue(previous.is_set())
            self.assertFalse(path.exists())
            engine.close.assert_called()
            app.tray.close.assert_called_once()
            app.root.destroy.assert_not_called()
            app.instance.close.assert_not_called()
            worker.is_alive.return_value = False
            app.finish_exit()
            worker.join.assert_called_once()
            app.root.destroy.assert_called_once()
            self.assertIsNone(app.instance)
            app.close()  # Real Exit is idempotent.
            app.root.destroy.assert_called_once()

    def test_real_exit_wakes_heartbeat_wait_and_joins_worker(self):
        app = app_stub()
        client = Mock()
        client.config.return_value = {}
        client.heartbeat.return_value = {"server_time": "test"}
        online = threading.Event()
        worker = threading.Thread(target=run_session, args=(client, app.stop, lambda kind, value: online.set() if kind == "online" else None))
        app.workers = [worker]
        worker.start()
        self.assertTrue(online.wait(2))
        app.close()
        worker.join(2)
        self.assertFalse(worker.is_alive())
        app.finish_exit()
        client.heartbeat.assert_called_once()

    def test_real_exit_drains_music_worker_and_removes_temporary_directory(self):
        app = app_stub()
        client, engine = Mock(), Mock()
        client.config.return_value = {"volume": 50, "current_playlist_id": "playlist"}
        client.playlist.return_value = {"playlist": {"id": "playlist"}, "tracks": [{"id": "track", "has_file": True, "stream_url": "/api/audio/track/track"}]}
        paths = []
        def download(track, directory, stop):
            path = Path(directory) / "track.mp3"
            path.write_bytes(b"test")
            paths.append(path)
            return path
        client.download_track.side_effect = download
        playing = threading.Event()
        engine.start.side_effect = lambda *args: playing.set()
        engine.playing.return_value = True
        worker = threading.Thread(target=run_music, args=(client, app.stop, Mock(), lambda: engine))
        app.workers = [worker]
        worker.start()
        try:
            self.assertTrue(playing.wait(2))
            app.close()
            worker.join(2)
            self.assertFalse(worker.is_alive())
            self.assertFalse(paths[0].exists())
            self.assertFalse(paths[0].parent.exists())
            engine.close.assert_called()
        finally:
            app.stop.set()
            worker.join(2)

    def test_cancel_during_config_cannot_issue_playlist_request(self):
        stop = PlaybackStop()
        client = Mock()
        def config():
            stop.set()
            return {"volume": 50}
        client.config.side_effect = config
        engine = Mock()
        run_music(client, stop, Mock(), lambda: engine)
        client.playlist.assert_not_called()
        engine.close.assert_called()

    def test_exit_during_config_event_cannot_start_heartbeat(self):
        stop = PlaybackStop()
        client = Mock()
        client.config.return_value = {}
        def emit(kind, value):
            if kind == "config":
                stop.set()
        run_session(client, stop, emit)
        client.heartbeat.assert_not_called()

    def test_native_audio_thread_drained_even_when_close_command_fails(self):
        audio = WindowsAudio.__new__(WindowsAudio)
        audio.lock = threading.RLock()
        audio.opened = True
        audio.alias = "test"
        audio.commands = Mock()
        thread = audio.thread = Mock()
        audio.command = Mock(side_effect=PlayerError("Test close failure"))
        with self.assertRaises(PlayerError):
            audio.close()
        audio.commands.put.assert_called_once_with(None)
        thread.join.assert_called_once()
        self.assertIsNone(audio.thread)


class RegistrationTests(unittest.TestCase):
    def test_normal_launcher_uses_hidden_window_and_debug_remains_available(self):
        folder = Path(__file__).resolve().parents[1]
        launcher = (folder / "launch.vbs").read_text(encoding="utf-8")
        debug = (folder / "start.cmd").read_text(encoding="utf-8")
        self.assertIn('selector = "-3"', launcher)
        self.assertIn('If osVersion = "6.1" Then selector = "-3.8"', launcher)
        self.assertIn('command = "pyw " & selector', launcher)
        self.assertIn("shell.Run(command, 0, False)", launcher)
        self.assertIn("py %XRAS_PY_SELECTOR% player.py --debug", debug)
        self.assertIn('set "XRAS_PY_SELECTOR=-3.8"', debug)

    def setUp(self):
        self.registry = Mock()
        self.key = Mock()
        self.registry.CreateKey.return_value.__enter__ = Mock(return_value=self.key)
        self.registry.CreateKey.return_value.__exit__ = Mock(return_value=False)
        self.registry.OpenKey.return_value.__enter__ = Mock(return_value=self.key)
        self.registry.OpenKey.return_value.__exit__ = Mock(return_value=False)
        self.registration = AutoStart(self.registry)

    def test_command_quotes_paths_and_uses_windowless_python(self):
        with patch.object(Path, "is_file", return_value=True):
            command = startup_command(r"C:\Program Files\Python\python.exe", r"C:\XRAS Player\player.py")
        self.assertIn('"C:\\Program Files\\Python\\pythonw.exe"', command)
        self.assertIn('"C:\\XRAS Player\\player.py"', command)
        self.assertNotIn("--debug", command)

    def test_enable_disable_and_exact_registration_detection(self):
        with patch("desktop.startup_command", return_value='"pythonw.exe" "player.py"'):
            self.registration.set_enabled(True)
            self.registry.SetValueEx.assert_called_once_with(self.key, AutoStart.NAME, 0, self.registry.REG_SZ, '"pythonw.exe" "player.py"')
            self.registry.QueryValueEx.return_value = ('"pythonw.exe" "player.py"', self.registry.REG_SZ)
            self.assertTrue(self.registration.enabled())
            self.registry.QueryValueEx.return_value = ('"old-location"', self.registry.REG_SZ)
            self.assertFalse(self.registration.enabled())
            self.registration.set_enabled(False)
            self.registry.DeleteValue.assert_called_once_with(self.key, AutoStart.NAME)
            self.registry.DeleteValue.side_effect = FileNotFoundError
            self.registration.set_enabled(False)

    def test_registry_errors_restore_checkbox(self):
        app = app_stub()
        app.autostart = Mock()
        app.autostart.set_enabled.side_effect = PermissionError
        app.start_at_login = Mock()
        app.start_at_login.get.return_value = True
        with patch("player.messagebox.showerror") as error:
            app.toggle_autostart()
        app.start_at_login.set.assert_called_once_with(False)
        error.assert_called_once()

    def test_missing_pythonw_cannot_register_broken_command(self):
        with patch.object(Path, "is_file", return_value=False):
            with self.assertRaises(PlayerError):
                startup_command()


class TrayCallbackTests(unittest.TestCase):
    def tray(self):
        tray = WindowsTray.__new__(WindowsTray)
        tray.emit = Mock()
        tray.user = Mock()
        tray.original = 12
        tray.hwnd = 1
        tray.restart_message = 99
        return tray

    def test_double_click_queues_open(self):
        tray = self.tray()
        self.assertEqual(tray._window_proc(1, tray.MESSAGE, 1, 0x203), 0)
        tray.emit.assert_called_once_with("open")

    def test_context_menu_open_and_exit_destroy_native_menu(self):
        for selection, action in ((1, "open"), (2, "exit"), (3, "announcement")):
            tray = self.tray()
            tray.user.TrackPopupMenu.return_value = selection
            tray._window_proc(1, tray.MESSAGE, 1, 0x205)
            tray.emit.assert_called_once_with(action)
            tray.user.DestroyMenu.assert_called_once()

    def test_tray_announcement_action_opens_placeholder_without_stopping_session(self):
        app = app_stub()
        app.view = Mock()
        app.desktop_events.put("announcement")
        app.poll()
        app.view.open_announcement.assert_called_once()
        self.assertFalse(app.stop.is_set())

    def test_explorer_restart_requests_icon_repair(self):
        tray = self.tray()
        tray._window_proc(1, 99, 0, 0)
        tray.emit.assert_called_once_with("repair_tray")


@unittest.skipUnless(os.name == "nt", "Windows kernel required")
class NativeInstanceTests(unittest.TestCase):
    def test_second_process_notifies_first_without_owning_instance(self):
        name = "Local\\XRAS-process-test-" + uuid.uuid4().hex
        first = SingleInstance(name=name)
        try:
            source = "from desktop import SingleInstance; import sys; i=SingleInstance(name=sys.argv[1]); print(i.primary); i.close()"
            result = subprocess.run([sys.executable, "-c", source, name], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=10, check=True)
            self.assertEqual(result.stdout.strip(), "False")
            self.assertTrue(first.open_requested())
        finally:
            first.close()

    def test_duplicate_is_rejected_and_owner_can_reacquire_after_exit(self):
        name = "Local\\XRAS-test-" + uuid.uuid4().hex
        first = SingleInstance(name=name)
        second = None
        try:
            self.assertTrue(first.primary)
            second = SingleInstance(name=name)
            self.assertFalse(second.primary)
            self.assertTrue(first.open_requested())
            self.assertFalse(first.open_requested())
        finally:
            if second:
                second.close()
            first.close()
        replacement = SingleInstance(name=name)
        try:
            self.assertTrue(replacement.primary)
        finally:
            replacement.close()


if __name__ == "__main__":
    unittest.main()
