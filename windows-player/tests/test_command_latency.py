"""Remote commands must not queue behind slow heartbeat or delivery recovery."""
import queue
import threading
import time
import unittest
from unittest.mock import Mock

from player import Client, PlayerError, run_session, run_music_commands
from playback import PlaybackStop


class CommandLatencyTests(unittest.TestCase):
    def test_pause_and_play_arrive_while_heartbeat_is_blocked(self):
        client = Client("http://localhost:8000", "synthetic")
        stop = client.playback_stop = PlaybackStop()
        engine = Mock()
        stop.bind(engine)
        stop.active_audio = True
        blocked, release = threading.Event(), threading.Event()
        commands, acknowledgements = queue.Queue(), queue.Queue()
        client.initialize_journal = Mock()
        client.recover_deliveries = Mock()

        def request(path, body=None):
            if path == "/player/config":
                return {"device_id": "test", "name": "Synthetic", "volume": 50}
            if path in ("/player/music-command", "/player/music-command/poll"):
                try: command = commands.get_nowait()
                except queue.Empty: command = None
                return {"command": command}
            if path.endswith("/ack"):
                acknowledgements.put((path, body, time.monotonic()))
                return {"ok": True}
            raise AssertionError(path)

        def heartbeat():
            blocked.set()
            if not release.wait(10): raise AssertionError("test heartbeat was not released")
            return {"ok": True, "server_time": "synthetic"}

        client.request = Mock(side_effect=request)
        client.heartbeat = heartbeat
        parent = threading.Thread(target=run_session, args=(client, stop, lambda *args: None))
        parent.start()
        try:
            self.assertTrue(blocked.wait(2))
            for index, action in enumerate(("pause", "pause", "play")):
                started = time.monotonic()
                commands.put({"id": str(index) * 32, "action": action})
                _, body, applied_at = acknowledgements.get(timeout=2)
                self.assertEqual(body, {"status": "applied"})
                self.assertLess(applied_at - started, 2)
                self.assertEqual(stop.paused, action == "pause")
                self.assertFalse(release.is_set(), "heartbeat is still blocked")
            engine.pause.assert_called_once()
            engine.resume.assert_called_once()
        finally:
            stop.set()
            release.set()
            parent.join(3)
        self.assertFalse(parent.is_alive(), "Exit must join the command consumer")

    def test_heartbeat_does_not_consume_commands_or_retry_ack(self):
        client = Client("http://localhost:8000", "synthetic")
        client.playback_stop = PlaybackStop()
        client.request = Mock(return_value={"ok": True, "server_time": "synthetic"})
        client.poll_music_command = Mock()
        client.heartbeat()
        client.poll_music_command.assert_not_called()

    def test_authorization_failure_stops_audio_and_does_not_retry(self):
        client, shutdown, stop = Mock(), threading.Event(), PlaybackStop()
        client.poll_music_command.side_effect = PlayerError("denied", 403)
        run_music_commands(client, stop, shutdown, Mock())
        self.assertTrue(stop.is_set())
        client.poll_music_command.assert_called_once()

    def test_network_failure_uses_backoff_and_shutdown_wakes_wait(self):
        client, shutdown, stop = Mock(), Mock(), PlaybackStop()
        client.poll_music_command.side_effect = PlayerError("offline")
        shutdown.is_set.return_value = False
        shutdown.wait.return_value = True
        run_music_commands(client, stop, shutdown, Mock())
        shutdown.wait.assert_called_once_with(5)
        self.assertFalse(stop.is_set())

    def test_no_commands_after_session_stop(self):
        client, stop = Mock(), PlaybackStop()
        stop.set()
        run_music_commands(client, stop, threading.Event(), Mock())
        client.poll_music_command.assert_not_called()
