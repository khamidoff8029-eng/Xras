"""Announcement isolation, ducking, replay prevention, outages and secure audio."""
from email.message import Message
from pathlib import Path
import tempfile
import threading
import unittest
import os
import wave
from unittest.mock import Mock, patch

from announcements import run_announcements
from player import Client
from playback import PlaybackStop, WindowsAudio, run_music
from errors import PlayerError

EVENT = {"id": "announcement", "event_id": "a" * 64, "name": "Test",
         "stream_url": "/api/audio/announcement/announcement", "has_file": True}


class AnnouncementPlaybackTests(unittest.TestCase):
    def fixture(self, cycles=2):
        stop, music, voice, client = PlaybackStop(), Mock(), Mock(), Mock()
        stop.bind(music)
        stop.backend_volume = 60
        stop.active_audio = True
        voice.playing.return_value = False
        client.announcements.return_value = {"events": [EVENT]}
        client.claim_announcement.return_value = True
        def download(event, directory, session):
            path = Path(directory) / "announcement.wav"
            path.write_bytes(b"synthetic-audio")
            return path
        client.download_announcement.side_effect = download
        waits = []
        def wait(seconds):
            if seconds == 5:
                waits.append(seconds)
                if len(waits) >= cycles:
                    stop.set()
            return stop.is_set()
        stop.wait = wait
        return client, stop, music, voice

    def test_music_ducks_to_twenty_percent_then_restores_and_duplicate_is_skipped(self):
        client, stop, music, voice = self.fixture()
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual([c.args[0] for c in music.set_volume.call_args_list], [12, 60])
        voice.start.assert_called_once()
        self.assertEqual(voice.start.call_args.args[1], 60)
        client.claim_announcement.assert_called_once_with(EVENT)
        self.assertFalse(stop.ducking)
        self.assertFalse(voice.start.call_args.args[0].exists())

    def test_slider_change_while_ducked_restores_latest_intent(self):
        client, stop, music, voice = self.fixture()
        voice.start.side_effect = lambda *args: stop.set_local_volume(75)
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual([c.args[0] for c in music.set_volume.call_args_list], [12, 15, 75])
        self.assertEqual(stop.current_volume(), 75)
        voice.set_volume.assert_called_with(75)

    def test_backend_volume_change_and_new_music_track_remain_ducked(self):
        stop, music, voice = PlaybackStop(), Mock(), Mock()
        stop.bind(music)
        stop.backend_volume, stop.active_audio = 60, True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "audio.wav"; path.write_bytes(b"audio")
            self.assertTrue(stop.begin_announcement(voice, path))
            stop.sync_volume(80)
            voice.set_volume.assert_called_with(80)
            stop.start_audio(music, path, 80)
            self.assertEqual(music.start.call_args.args[1], 16)
            stop.end_announcement(voice)
            music.set_volume.assert_called_with(80)

    def test_engine_failure_restores_music_and_does_not_replay_consumed_event(self):
        client, stop, music, voice = self.fixture()
        voice.start.side_effect = PlayerError("synthetic playback failure")
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual([c.args[0] for c in music.set_volume.call_args_list], [12, 60])
        self.assertEqual(client.claim_announcement.call_count, 1)
        self.assertFalse(stop.ducking)

    def test_download_failure_retries_before_claim_without_ducking_music(self):
        client, stop, music, voice = self.fixture(cycles=3)
        original = client.download_announcement.side_effect
        def download(*args):
            if client.download_announcement.call_count == 1:
                raise PlayerError("network")
            return original(*args)
        client.download_announcement.side_effect = download
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual(client.download_announcement.call_count, 2)
        self.assertEqual(client.claim_announcement.call_count, 1)
        self.assertEqual(voice.start.call_count, 1)

    def test_uncertain_claim_retry_uses_backend_false_and_never_plays_again(self):
        client, stop, music, voice = self.fixture(cycles=3)
        client.claim_announcement.side_effect = [PlayerError("response lost"), False]
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual(client.claim_announcement.call_count, 2)
        voice.start.assert_not_called()
        music.set_volume.assert_not_called()

    def test_authorization_revocation_stops_shared_session(self):
        client, stop, music, voice = self.fixture()
        client.announcements.side_effect = PlayerError("inactive", 403)
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertTrue(stop.is_set())
        music.close.assert_called()
        voice.start.assert_not_called()

    def test_stop_during_announcement_closes_both_and_cleans_audio(self):
        client, stop, music, voice = self.fixture()
        voice.start.side_effect = lambda *args: stop.set()
        run_announcements(client, stop, Mock(), lambda: voice)
        music.close.assert_called()
        voice.close.assert_called()
        self.assertFalse(voice.start.call_args.args[0].exists())
        self.assertFalse(stop.ducking)

    def test_paused_session_does_not_claim_or_play(self):
        client, stop, music, voice = self.fixture()
        stop.paused = True
        run_announcements(client, stop, Mock(), lambda: voice)
        client.claim_announcement.assert_not_called()
        voice.start.assert_not_called()

    def test_audio_outage_while_playing_does_not_end_announcement_early(self):
        client, stop, music, voice = self.fixture()
        voice.playing.side_effect = [True, True, False]
        client.config.side_effect = PlayerError("network")
        with patch("announcements.time.monotonic", side_effect=[0, 1, 6, 6, 7, 12, 12]):
            run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual(client.config.call_count, 2)
        self.assertEqual([c.args[0] for c in music.set_volume.call_args_list], [12, 60])

    def test_offline_announcement_scope_lease_is_bounded(self):
        client, stop, music, voice = self.fixture()
        voice.playing.return_value = True
        with patch("announcements.scope_clock", side_effect=[0, 301]):
            run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual(voice.start.call_count, 1)
        self.assertEqual([c.args[0] for c in music.set_volume.call_args_list], [12, 60])
        self.assertFalse(stop.ducking)

    def test_authorization_revocation_during_voice_restores_then_stops(self):
        client, stop, music, voice = self.fixture()
        voice.playing.return_value = True
        client.config.side_effect = PlayerError("inactive", 403)
        with patch("announcements.time.monotonic", side_effect=[0, 1, 6]):
            run_announcements(client, stop, Mock(), lambda: voice)
        self.assertTrue(stop.is_set())
        self.assertFalse(stop.ducking)
        voice.close.assert_called()
        self.assertFalse(voice.start.call_args.args[0].exists())


class AnnouncementTransportTests(unittest.TestCase):
    def test_announcement_download_is_same_origin_device_key_and_strict_mime(self):
        client = Client("http://localhost:8000", "synthetic-key")
        response, headers = Mock(), Message()
        headers["Content-Type"] = "audio/wav"; headers["Content-Length"] = "5"
        response.headers, response.read.side_effect = headers, [b"audio", b""]
        client.opener = Mock()
        client.opener.open.return_value.__enter__ = Mock(return_value=response)
        client.opener.open.return_value.__exit__ = Mock(return_value=False)
        with tempfile.TemporaryDirectory() as directory:
            path = client.download_announcement(EVENT, directory, threading.Event())
            self.assertEqual(path.read_bytes(), b"audio")
        request = client.opener.open.call_args.args[0]
        self.assertEqual(request.full_url, "http://localhost:8000/api/audio/announcement/announcement")
        self.assertEqual(request.get_header("X-device-key"), "synthetic-key")
        for url in ("https://foreign.invalid/audio", "/api/audio/track/announcement", "/api/audio/announcement/other"):
            with self.assertRaises(PlayerError):
                client.download_announcement({**EVENT, "stream_url": url}, ".", threading.Event())
        self.assertEqual(client.opener.open.call_count, 1)

    def test_event_and_claim_contract_validation(self):
        client = Client("http://localhost", "synthetic-key")
        with patch.object(client, "request", return_value={"events": [EVENT]}):
            self.assertEqual(client.announcements()["events"], [EVENT])
        for result in ({"events": "bad"}, {"events": [{"event_id": "bad"}]}):
            with patch.object(client, "request", return_value=result), self.assertRaises(PlayerError):
                client.announcements()
        with patch.object(client, "request", return_value={"claimed": False}) as request:
            self.assertFalse(client.claim_announcement(EVENT))
            request.assert_called_once_with("/player/announcements/announcement/claim", {"event_id": "a" * 64})
        with patch.object(client, "request", return_value={"claimed": "true"}), self.assertRaises(PlayerError):
            client.claim_announcement(EVENT)


class OfflineMusicTests(unittest.TestCase):
    def test_cached_music_continues_through_outage_and_reconnect(self):
        client, stop, engine = Mock(), PlaybackStop(), Mock()
        config = {"volume": 60, "current_playlist_id": "playlist", "valid_for_seconds": 300}
        client.config.side_effect = [config, PlayerError("network"), config]
        track = {"id": "track", "has_file": True, "stream_url": "/api/audio/track/track"}
        playlist = {"playlist": {"id": "playlist"}, "tracks": [track]}
        client.playlist.side_effect = [playlist, PlayerError("network"), playlist]
        def download(track, directory, session):
            path = Path(directory) / "track.mp3"; path.write_bytes(b"audio"); return path
        client.download_track.side_effect = download
        engine.playing.return_value = False
        engine.start.side_effect = lambda *args: stop.set() if engine.start.call_count == 3 else None
        run_music(client, stop, Mock(), lambda: engine, poll_seconds=0)
        self.assertEqual(engine.start.call_count, 3)
        client.download_track.assert_called_once()
        self.assertFalse(engine.start.call_args.args[0].exists())

    def test_cache_cannot_override_expired_scope_lease(self):
        client, stop, engine = Mock(), PlaybackStop(), Mock()
        client.config.return_value = {"volume": 60, "valid_for_seconds": 1}
        client.playlist.return_value = {"playlist": {"id": "p"}, "tracks": [{"id": "t", "has_file": True, "stream_url": "/api/audio/track/t"}]}
        def download(track, directory, session):
            path = Path(directory) / "t.mp3"; path.write_bytes(b"audio"); return path
        client.download_track.side_effect = download
        engine.playing.return_value = True
        stop.wait = lambda seconds: stop.set() or True
        with patch("playback.lease_clock", side_effect=[0, 2]):
            run_music(client, stop, Mock(), lambda: engine, retry_seconds=0)
        engine.close.assert_called()
        self.assertEqual(engine.start.call_count, 1)

    def test_music_worker_starts_and_drains_announcement_worker_without_playlist(self):
        stop, music, voice = PlaybackStop(), Mock(), Mock()
        class ConnectedClient:
            def config(self): return {"volume": 60, "current_playlist_id": None}
            def playlist(self): return {"playlist": None, "tracks": []}
            def announcements(self): return {"events": [EVENT]}
            def claim_announcement(self, event): return True
            def download_announcement(self, event, directory, session):
                path = Path(directory) / "voice.wav"; path.write_bytes(b"audio"); return path
        voice.start.side_effect = lambda *args: stop.set()
        voice.playing.return_value = False
        factory = Mock(side_effect=[music, voice])
        run_music(ConnectedClient(), stop, Mock(), factory, retry_seconds=0.001)
        voice.start.assert_called_once()
        self.assertTrue(stop.is_set())
        self.assertFalse(voice.start.call_args.args[0].exists())
        music.close.assert_called()


@unittest.skipUnless(os.name == "nt", "Native dual MCI test requires Windows")
class NativeDualAudioTests(unittest.TestCase):
    def test_two_native_muted_engines_and_music_survives_announcement_close(self):
        """Host MCI contract, not physical speakers or Win7/10 certification."""
        stop, music, voice = PlaybackStop(), WindowsAudio(), WindowsAudio()
        stop.bind(music)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "muted.wav"
            with wave.open(str(path), "wb") as output:
                output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000)
                output.writeframes(b"\0\0" * 80000)
            try:
                self.assertTrue(stop.start_audio(music, path, 0))
                self.assertTrue(stop.begin_announcement(voice, path))
                self.assertTrue(music.playing())
                self.assertTrue(voice.playing())
                stop.end_announcement(voice)
                self.assertTrue(music.playing())
                self.assertFalse(voice.playing())
            finally:
                stop.set()
                voice.close()
