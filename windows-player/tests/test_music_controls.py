import unittest
from pathlib import Path
from unittest.mock import Mock
from player import Client, PlayerError
from playback import PlaybackStop, run_music


class MusicControlsTests(unittest.TestCase):
    def setUp(self):
        self.client = Client("http://localhost:8000", "key")
        self.stop = PlaybackStop()
        self.stop.backend_volume = 50
        self.client.playback_stop = self.stop

    def command(self, action, **kwargs):
        self.client.request = Mock(return_value={"command": {"id": "a"*32, "action": action, **kwargs}})
        self.client.poll_music_command()

    def test_pause_is_explicit_and_repeat_does_not_resume(self):
        self.command("pause")
        self.command("pause")
        self.assertTrue(self.stop.paused)
        self.command("play")
        self.assertFalse(self.stop.paused)

    def test_navigation_waits_for_actual_track_before_ack(self):
        self.stop.active_audio = True
        self.command("next")
        self.assertEqual(self.stop.navigation, "next")
        self.assertEqual(self.client.request.call_count, 1)
        self.stop.navigation_waiting = True
        self.stop.set_track({"id": "new", "title": "New"})
        self.client.request = Mock(return_value={"command": None})
        self.client.poll_music_command()
        self.assertEqual(self.client.request.call_args_list[0].args[1], {"status": "applied"})

    def test_lost_ack_retries_without_reapplying_volume(self):
        self.client.request = Mock(side_effect=[{"command": {"id": "b"*32, "action": "volume", "volume": 22}}, PlayerError("offline")])
        with self.assertRaises(PlayerError): self.client.poll_music_command()
        self.assertEqual(self.stop.current_volume(), 22)
        self.client.request = Mock(return_value={"command": None})
        self.client.poll_music_command()
        self.assertIsNone(self.client.music_ack)

    def test_previous_wraps_and_next_preserves_received_order(self):
        for action, expected in (("previous", ["a", "c"]), ("next", ["a", "b"])):
            with self.subTest(action=action):
                stop = PlaybackStop()
                client = Mock()
                client.config.return_value = {"volume": 50, "current_playlist_id": "list"}
                client.playlist.return_value = {"playlist": {"id": "list", "name": "List"}, "tracks": [
                    {"id": tid, "title": tid, "has_file": True, "stream_url": "/audio"} for tid in "abc"]}
                def download(track, directory, event):
                    path = Path(directory) / (track["id"] + ".mp3")
                    path.write_bytes(b"test")
                    return path
                client.download_track.side_effect = download
                engine = Mock()
                played = []
                def start(path, volume):
                    played.append(path.stem)
                    if len(played) == 1: stop.navigation = action
                    else: stop.set()
                engine.start.side_effect = start
                engine.playing.return_value = True
                run_music(client, stop, lambda *args: None, lambda: engine, poll_seconds=0)
                self.assertEqual(played, expected)

    def test_navigation_at_natural_track_end_does_not_skip_an_extra_track(self):
        for action, expected in (("next", ["a", "b"]), ("previous", ["a", "c"])):
            with self.subTest(action=action):
                stop, client, engine = PlaybackStop(), Mock(), Mock()
                client.config.return_value = {"volume": 50, "current_playlist_id": "list"}
                client.playlist.return_value = {"playlist": {"id": "list"}, "tracks": [
                    {"id": tid, "title": tid, "has_file": True, "stream_url": "/audio"} for tid in "abc"]}
                def download(track, directory, event):
                    path = Path(directory) / (track["id"] + ".mp3")
                    path.write_bytes(b"synthetic")
                    return path
                client.download_track.side_effect = download
                played = []
                def start(path, volume):
                    played.append(path.stem)
                    if len(played) > 2: stop.set()
                def playing():
                    if len(played) == 1:
                        # Heartbeat accepts a command just as MCI reports EOF.
                        stop.navigation = action
                        return False
                    if stop.navigation: return True
                    stop.set()
                    return False
                engine.start.side_effect = start
                engine.playing.side_effect = playing
                run_music(client, stop, lambda *args: None, lambda: engine, poll_seconds=0)
                self.assertEqual(played, expected)

    def test_emergency_telemetry_remains_playing_when_music_is_paused(self):
        class Audible:
            def audible(self): return True
        self.stop.paused = True
        self.stop.emergency_engine = Audible()
        snapshot = self.stop.telemetry_snapshot()
        self.assertEqual(snapshot["audio_source"], "emergency")
        self.assertEqual(snapshot["playback_state"], "playing")

    def test_heartbeat_refreshes_edited_names_without_restarting_audio(self):
        self.stop.track_id = "current"
        self.stop.next_track_id = "next"
        engine = Mock()
        self.stop.bind(engine)
        self.client.request = Mock(side_effect=[{"ok": True, "server_time": "now", "track_metadata": [
            {"id": "current", "title": "Edited", "artist": "Artist"}, {"id": "next", "title": "Next edited"}]}, {"command": None}])
        self.client.heartbeat()
        self.assertEqual((self.stop.track_title, self.stop.track_artist, self.stop.next_track_title), ("Edited", "Artist", "Next edited"))
        engine.start.assert_not_called()
        engine.close.assert_not_called()
