"""Prepared downloads count as failures; denied prepares never play audio."""
import unittest
from unittest.mock import Mock

from announcements import run_announcements
from errors import PlayerError
from player import Client
import test_package6_announcements as fixtures


class DeliveryTests(unittest.TestCase):
    def fixture(self):
        source, stop, music, voice = fixtures.AnnouncementPlaybackTests().fixture()
        client = Client("http://localhost:8000", "synthetic-key")
        client.journal = Mock()
        client.announcements = source.announcements
        client.download_announcement = source.download_announcement
        client.prepare_delivery = Mock(return_value={"prepared": True})
        client.delivery_state = Mock(return_value={"can_start": True, "status": "started"})
        return client, stop, music, voice

    def test_download_failure_is_acknowledged_before_any_start_and_can_retry(self):
        client, stop, music, voice = self.fixture()
        download = client.download_announcement.side_effect
        calls = []
        def get(event, directory, session):
            self.assertEqual(client.prepare_delivery.call_count, client.download_announcement.call_count)
            calls.append("download")
            if len(calls) == 1:
                raise PlayerError("synthetic download failure")
            return download(event, directory, session)
        client.download_announcement.side_effect = get
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual([c.args[2] for c in client.delivery_state.call_args_list], ["failed", "start", "completed"])
        voice.start.assert_called_once()
        self.assertEqual(client.prepare_delivery.call_count, 2)
        self.assertEqual(len({c.args[1] for c in client.prepare_delivery.call_args_list}), 2)
        self.assertFalse(client.live_deliveries)

    def test_denied_prepare_does_not_download_start_or_duck_and_can_poll_again(self):
        client, stop, music, voice = self.fixture()
        client.prepare_delivery.return_value = {"prepared": False}
        run_announcements(client, stop, Mock(), lambda: voice)
        self.assertEqual(client.prepare_delivery.call_count, 2)
        client.download_announcement.assert_not_called()
        client.delivery_state.assert_not_called()
        voice.start.assert_not_called()
        self.assertFalse(stop.ducking)
        self.assertFalse(client.live_deliveries)
