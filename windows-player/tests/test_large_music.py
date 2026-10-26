import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from playback import PlaybackStop, run_music
from player import Client, PlayerError


class LargeMusicTests(unittest.TestCase):
    def test_music_header_allows_500_mib_and_announcements_stay_25_mib(self):
        for kind, size in (("track", 500 * 1024 * 1024 + 1), ("announcement", 25 * 1024 * 1024 + 1)):
            client = Client('http://127.0.0.1:1', 'synthetic')
            response = Mock()
            response.headers.get.return_value = str(size)
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            client.opener.open = Mock(return_value=response)
            with tempfile.TemporaryDirectory() as directory, self.assertRaises(PlayerError):
                client.download_audio({'id': 'test', 'stream_url': '/api/audio/' + kind + '/test'}, directory, PlaybackStop(), kind)
            response.read.assert_not_called()

    def test_large_track_is_not_duplicated_into_the_100_mib_cache(self):
        client, stop, engine = Mock(), PlaybackStop(), Mock()
        client.config.return_value = {'volume': 50, 'current_playlist_id': 'p'}
        client.playlist.return_value = {'playlist': {'id': 'p'}, 'tracks': [
            {'id': 'large', 'has_file': True, 'stream_url': '/api/audio/track/large'}]}
        def download(track, directory, event):
            path = Path(directory) / 'large.wav'
            with path.open('wb') as audio: audio.truncate(101 * 1024 * 1024)
            return path
        client.download_track.side_effect = download
        engine.start.side_effect = lambda *args: stop.set()
        with patch('playback.shutil.copyfile') as copy:
            run_music(client, stop, lambda *args: None, lambda: engine, poll_seconds=0)
        copy.assert_not_called()
        engine.start.assert_called_once()
