import queue
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
from unittest.mock import patch
import sys
from playback import PlaybackStop, track_duration_label
from player import Client, App


class PilotProtocolTests(unittest.TestCase):
    def test_duration_uses_real_catalog_value(self):
        self.assertEqual(track_duration_label({'duration_seconds': 10801.5}), '3:00:01')
        self.assertEqual(track_duration_label({'duration': '4:12'}), '4:12')
        self.assertEqual(track_duration_label({'duration_seconds': 61}), '1:01')

    def test_invalid_duration_is_not_faked(self):
        for value in (None, True, -1, 0, float('nan'), float('inf'), '120'):
            self.assertEqual(track_duration_label({'duration_seconds': value}), '—')
        for value in ('0:00', '1:99', '<script>', None):
            self.assertEqual(track_duration_label({'duration': value}), '—')

    def test_heartbeat_advertises_handler_and_strict_existing_schema(self):
        client = Client('http://127.0.0.1:1', 'synthetic-only')
        stop = client.playback_stop = PlaybackStop()
        stop.active_audio = True
        stop.set_track({'id':'track', 'title':'Song', 'artist':'Artist', 'duration_seconds':200})
        client.request = Mock(side_effect=[{'ok':True,'server_time':'now'},{'command':None}])
        client.heartbeat()
        body = client.request.call_args_list[0].args[1]
        self.assertEqual(body['music_control_version'], 1)
        self.assertEqual((body['current_track_title'],body['current_track_artist']),('Song','Artist'))
        self.assertNotIn('duration',body)
        self.assertNotIn('duration_seconds',body)
        self.assertNotIn('position_ms',body)  # Keep the old heartbeat contract intact.
        self.assertEqual(client.request.call_count, 1)  # Commands have their own consumer.
        client.poll_music_command()
        poll = client.request.call_args_list[1]
        self.assertEqual(poll.args[0],'/player/music-command/poll')
        self.assertEqual(poll.args[1]['track_id'],'track')
        self.assertIn('position_ms',poll.args[1])
        self.assertEqual(client.request.call_count,2)  # Position shares the command request.

    def test_no_handler_does_not_claim_capability(self):
        client = Client('http://127.0.0.1:1','synthetic-only')
        client.request = Mock(return_value={'ok':True,'server_time':'now'})
        client.heartbeat()
        self.assertNotIn('music_control_version',client.request.call_args.args[1])

    def test_ui_poll_tracks_remote_volume_and_metadata_without_restart(self):
        stop=PlaybackStop();stop.backend_volume=50;stop.active_audio=True
        engine=Mock();stop.bind(engine)
        stop.set_track({'id':'a','title':'Song','artist':'Artist','duration':'3:24'})
        view=Mock();app=SimpleNamespace(stop=stop,view=view,root=Mock(),events=queue.Queue(),poll=Mock())
        with patch('player.monotonic',return_value=10): App.poll(app)
        view.sync_volume.assert_called_with(50)
        tracks=[c.args[1] for c in view.music_event.call_args_list if c.args[0]=='track']
        self.assertEqual(len(tracks),1)
        self.assertEqual(tracks[0]['duration'],'3:24')
        self.assertEqual([c.args[0] for c in view.music_event.call_args_list],['track','progress'])
        view.music_event.reset_mock()
        stop.set_local_volume(27);stop.track_title='Edited'
        with patch('player.monotonic',return_value=10.5): App.poll(app)
        view.sync_volume.assert_called_with(27)
        self.assertEqual(view.music_event.call_args.args[1]['title'],'Edited')
        view.music_event.reset_mock()
        with patch('player.monotonic',return_value=10.75): App.poll(app)
        view.music_event.assert_not_called()
        with patch('player.monotonic',return_value=11): App.poll(app)
        self.assertEqual(view.music_event.call_count,1)
        self.assertEqual(view.music_event.call_args.args[0],'progress')
        engine.start.assert_not_called()

    def test_stopped_session_does_not_repaint_old_metadata(self):
        stop=PlaybackStop();stop.set();view=Mock()
        App.poll(SimpleNamespace(stop=stop,view=view,root=Mock(),events=queue.Queue(),poll=Mock()))
        view.music_event.assert_not_called();view.sync_volume.assert_not_called()

    def test_ducking_uses_updated_remote_volume_and_restores_it(self):
        stop=PlaybackStop();music=Mock();voice=Mock()
        stop.bind(music);stop.active_audio=True;stop.backend_volume=60
        self.assertTrue(stop.begin_announcement(voice, 'synthetic.wav'))
        music.set_volume.assert_called_with(12)
        stop.set_local_volume(40);music.set_volume.assert_called_with(8)
        stop.end_announcement(voice);music.set_volume.assert_called_with(40)

    def test_gui_self_test_missing_output_keeps_argparse_exit_code(self):
        import bootstrap
        with patch.object(sys,'stderr',None), patch.object(sys,'stdout',None), patch('tkinter.messagebox.showinfo') as dialog:
            with self.assertRaises(SystemExit) as raised:bootstrap.main(['--self-test'])
            self.assertEqual(raised.exception.code,2)
            dialog.assert_called_once()

    def test_unavailable_gui_does_not_mask_usage_error(self):
        import bootstrap
        with patch.object(sys,'stderr',None), patch.object(sys,'stdout',None), patch('tkinter.messagebox.showinfo',side_effect=RuntimeError):
            with self.assertRaises(SystemExit) as raised:bootstrap.main(['--self-test'])
            self.assertEqual(raised.exception.code,2)
