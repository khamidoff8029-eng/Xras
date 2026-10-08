"""Emergency, real speech availability, durable ACK and actual audio telemetry."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from delivery_journal import DeliveryJournal
from emergency import run_emergency
from errors import PlayerError
from playback import PlaybackStop
from player import Client
from speech import synthesize, PROGRAM


class EmergencyTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.client = Mock()
        self.client.live_deliveries = set()
        self.client.journal = DeliveryJournal(Path(self.directory.name) / "state.bin", lambda data, **kw: data)
        self.client.emergency_status.return_value = {"enabled": True, "remaining": 50, "locale": "tr-TR"}
        self.client.login_staff.return_value = "synthetic-token"
        self.client.reserve_emergency.return_value = {"status": "reserved"}
        self.client.emergency_state.side_effect = lambda rid, phase: {"status": "completed" if phase == "completed" else phase, "can_start": phase == "start"}
        self.stop, self.music, self.voice = PlaybackStop(), Mock(), Mock()
        self.stop.bind(self.music)
        self.stop.active_audio = True
        self.stop.sync_volume(60, 1)
        self.music.reset_mock()
        self.voice.playing.return_value = False

    def synth(self, text, path, locale, stop):
        path.write_bytes(b"synthetic-wave")
        return path

    def run_voice(self, synth=None):
        return run_emergency(self.client, self.stop, "Test", "test@example.invalid", "synthetic-password",
                             lambda: self.voice, synth or self.synth)

    def test_success_ducks_restores_ack_and_no_persisted_credentials(self):
        self.assertTrue(self.run_voice()["ok"])
        self.assertEqual([c.args[0] for c in self.music.set_volume.call_args_list], [12, 60])
        self.voice.start.assert_called_once()
        self.assertEqual(self.client.emergency_state.call_args.args[1], "completed")
        self.assertEqual(self.client.journal.snapshot(), {})
        self.assertNotIn(b"password", self.client.journal.path.read_bytes())

    def test_tts_failure_never_reserves_or_plays(self):
        def fail(*args): raise PlayerError("Installed voice missing")
        self.assertFalse(self.run_voice(fail)["ok"])
        self.client.reserve_emergency.assert_not_called()
        self.voice.start.assert_not_called()
        self.assertFalse(self.stop.is_set())

    def test_playback_failure_closes_engine_before_removing_wave(self):
        paths = []
        def start(path, volume):
            paths.append(path)
            raise PlayerError("synthetic engine failure")
        self.voice.start.side_effect = start
        self.voice.close.side_effect = lambda: self.assertTrue(paths[0].exists())
        self.assertFalse(self.run_voice()["ok"])
        self.voice.close.assert_called_once()
        self.assertFalse(paths[0].exists())
        self.assertFalse(self.stop.files)
        self.assertFalse(self.stop.ducking)
        self.assertEqual(self.client.emergency_state.call_args.args[1], "uncertain")

    def test_completed_emergency_releases_file_tracking(self):
        self.assertTrue(self.run_voice()["ok"])
        self.assertFalse(self.stop.files)
        self.assertFalse(self.voice.start.call_args.args[0].exists())

    def test_invalid_staff_does_not_interrupt_music(self):
        self.client.login_staff.side_effect = PlayerError("staff denied", 401)
        self.assertFalse(self.run_voice()["ok"])
        self.assertFalse(self.stop.is_set())
        self.client.reserve_emergency.assert_not_called()

    def test_exhausted_quota_blocks_speech_and_reservation(self):
        self.client.emergency_status.return_value["remaining"] = 0
        self.assertFalse(self.run_voice()["ok"])
        self.client.login_staff.assert_not_called()
        self.client.reserve_emergency.assert_not_called()

    def test_device_revocation_stops_session_without_success(self):
        self.client.reserve_emergency.side_effect = PlayerError("device denied", 403)
        self.assertFalse(self.run_voice()["ok"])
        self.assertTrue(self.stop.is_set())
        self.voice.start.assert_not_called()

    def test_ack_loss_keeps_completed_journal_and_never_replays(self):
        def state(rid, phase):
            if phase == "completed": raise PlayerError("offline")
            return {"can_start": True}
        self.client.emergency_state.side_effect = state
        self.assertFalse(self.run_voice()["ok"])
        records = self.client.journal.snapshot()
        self.assertEqual(next(iter(records.values()))["phase"], "completed")
        recovered = Client("http://localhost:8000", "synthetic-key")
        recovered.journal = self.client.journal
        recovered.emergency_state = Mock(return_value={"status": "completed"})
        recovered.recover_deliveries()
        self.assertEqual(recovered.emergency_state.call_args.args[1], "completed")
        self.assertEqual(recovered.journal.snapshot(), {})
        self.voice.start.assert_called_once()

    def test_crash_started_marks_uncertain_prepared_fails_without_audio(self):
        recovered = Client("http://localhost:8000", "synthetic-key")
        recovered.journal = self.client.journal
        recovered.emergency_state = Mock(return_value={})
        for rid, phase in (("a" * 32, "started"), ("b" * 32, "prepared")):
            recovered.journal.write(rid, {"kind": "emergency", "request_id": rid, "phase": phase})
        recovered.recover_deliveries()
        self.assertEqual([c.args[1] for c in recovered.emergency_state.call_args_list], ["uncertain", "failed"])
        self.voice.start.assert_not_called()

    def test_live_delivery_not_recovered_during_playback(self):
        client = Client("http://localhost:8000", "synthetic-key")
        client.journal = self.client.journal
        client.journal.write("live", {"kind": "emergency", "request_id": "a" * 32, "phase": "started"})
        client.live_deliveries.add("live")
        client.emergency_state = Mock()
        client.recover_deliveries()
        client.emergency_state.assert_not_called()

    def test_normal_completion_ack_loss_recovers_without_replaying(self):
        from announcements import run_announcements
        from test_package6_announcements import AnnouncementPlaybackTests
        fixture, stop, music, voice = AnnouncementPlaybackTests().fixture()
        client = Client("http://localhost:8000", "synthetic-key")
        client.journal = self.client.journal
        client.announcements = fixture.announcements
        client.download_announcement = fixture.download_announcement
        client.prepare_delivery = Mock(return_value={"prepared": True})
        def state(event, attempt, phase):
            if phase == "completed": raise PlayerError("ACK response lost")
            return {"can_start": True, "status": "started"}
        client.delivery_state = Mock(side_effect=state)
        run_announcements(client, stop, Mock(), lambda: voice)
        voice.start.assert_called_once()
        self.assertEqual(next(iter(client.journal.snapshot().values()))["phase"], "completed")
        client.delivery_state = Mock(return_value={"status": "completed"})
        client.recover_deliveries()
        self.assertEqual(client.delivery_state.call_args.args[2], "completed")
        self.assertEqual(client.journal.snapshot(), {})
        self.assertFalse(client.live_deliveries)

    def test_normal_crash_recovery_never_replays_started_audio(self):
        client = Client("http://localhost:8000", "synthetic-key")
        client.journal = self.client.journal
        client.journal.write("normal:test", {"kind": "normal", "id": "announcement",
            "event_id": "a" * 64, "attempt_id": "b" * 32, "phase": "started"})
        client.delivery_state = Mock(return_value={"status": "uncertain"})
        client.recover_deliveries()
        self.assertEqual(client.delivery_state.call_args.args[2], "uncertain")
        self.assertEqual(client.journal.snapshot(), {})

    def test_disk_failure_blocks_reservation_and_sound(self):
        self.client.journal.write = Mock(side_effect=OSError("disk unavailable"))
        with self.assertRaises(OSError): self.run_voice()
        self.client.reserve_emergency.assert_not_called()
        self.voice.start.assert_not_called()

    def test_priority_pauses_normal_then_resumes_still_ducked(self):
        normal = Mock()
        path = Path(self.directory.name) / "sound.wav"
        self.stop.begin_announcement(normal, path)
        self.stop.begin_emergency(self.voice, path)
        normal.pause.assert_called_once()
        self.stop.end_emergency(self.voice)
        normal.resume.assert_called_once()
        self.music.set_volume.assert_called_with(12)
        self.stop.end_announcement(normal)
        self.music.set_volume.assert_called_with(60)

    def test_normal_start_during_emergency_is_muted_until_resume(self):
        normal = Mock(); path = Path(self.directory.name) / "sound.wav"
        self.stop.begin_emergency(self.voice, path)
        self.stop.begin_announcement(normal, path)
        self.assertEqual(normal.start.call_args.args[1], 0)
        normal.pause.assert_called_once()
        self.stop.end_emergency(self.voice)
        normal.set_volume.assert_called_with(60)

    def test_same_remote_volume_new_revision_replaces_local_override(self):
        self.stop.set_local_volume(90)
        self.stop.sync_volume(60, 1)
        self.assertEqual(self.stop.current_volume(), 90)
        self.stop.sync_volume(60, 2)
        self.assertEqual(self.stop.current_volume(), 60)
        self.assertEqual(self.stop.telemetry_snapshot()["applied_volume_revision"], 2)

    def test_telemetry_uses_real_engine_state_not_heartbeat(self):
        self.music.playing.return_value = False
        self.assertEqual(self.stop.telemetry_snapshot()["playback_state"], "idle")
        self.music.playing.return_value = True
        self.stop.set_track({"id": "track", "title": "Actual track"})
        self.assertEqual(self.stop.telemetry_snapshot()["audio_source"], "music")
        self.stop.begin_emergency(self.voice, Path(self.directory.name) / "test.wav")
        self.voice.playing.return_value = True
        state = self.stop.telemetry_snapshot()
        self.assertEqual((state["audio_source"], state["music_volume"]), ("emergency", 12))

    def test_corrupt_journal_fails_closed(self):
        self.client.journal.path.write_bytes(b"broken")
        with self.assertRaises(PlayerError): DeliveryJournal(self.client.journal.path, lambda data, **kw: data)

    def test_speech_command_is_fixed_and_not_interpolated(self):
        self.assertIn("ReadToEnd", PROGRAM)
        self.assertIn("FromBase64String", PROGRAM)
        self.assertNotIn("Invoke-Expression", PROGRAM)

    @unittest.skipUnless(os.name == "nt", "Windows speech subprocess contract")
    def test_speech_environment_keeps_uppercase_systemroot_excludes_secrets(self):
        process = Mock()
        process.poll.return_value = 3
        process.returncode = 3
        with patch.dict(os.environ, {"SYSTEMROOT": "C:/Windows", "XRAS_TEST_SECRET": "synthetic"}, clear=True), patch("speech.subprocess.Popen", return_value=process) as spawn:
            with self.assertRaisesRegex(PlayerError, "Windows sesi yüklü değil"):
                synthesize("Test", Path(self.directory.name) / "voice.wav", "en-US", self.stop)
        environment = spawn.call_args.kwargs["env"]
        self.assertEqual(environment["SYSTEMROOT"], "C:/Windows")
        self.assertNotIn("XRAS_TEST_SECRET", environment)

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI requires native Windows")
    def test_native_dpapi_journal_roundtrip(self):
        path = Path(self.directory.name) / "encrypted.bin"
        journal = DeliveryJournal(path)
        journal.write("test", {"kind": "emergency", "request_id": "a" * 32, "phase": "completed"})
        self.assertNotIn(b"completed", path.read_bytes())
        self.assertEqual(DeliveryJournal(path).snapshot(), journal.snapshot())

    @unittest.skipUnless(os.name == "nt", "Native installed Windows speech voice required")
    def test_native_english_speech_wav(self):
        try: result = synthesize("This is a synthetic acceptance test.", Path(self.directory.name) / "native.wav", "en-US", self.stop)
        except PlayerError as exc:
            if "Windows sesi yüklü değil" in str(exc): self.skipTest(str(exc))
            raise
        self.assertTrue(result.is_file())


if __name__ == "__main__": unittest.main()
