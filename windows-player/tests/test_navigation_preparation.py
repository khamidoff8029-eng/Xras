import tempfile,threading,time,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from player import Client
from playback import PlaybackStop,WindowsAudio
from preparation import PreparedMusic
from errors import PlayerError


class PreparationTests(unittest.TestCase):
    def test_waiting_navigation_does_not_block_pause_or_new_poll(self):
        client=Client('http://127.0.0.1:1','synthetic');stop=client.playback_stop=PlaybackStop();stop.active_audio=True
        client.request=Mock(side_effect=[{'command':{'id':'a'*32,'action':'next'}},{'command':{'id':'b'*32,'action':'pause'}},{'ok':True},{'command':None}])
        client.poll_music_command();began=time.monotonic();client.poll_music_command();client.poll_music_command()
        self.assertLess(time.monotonic()-began,.2);self.assertTrue(stop.manual_paused)
        self.assertEqual(sum(c.args[0].endswith(('/poll','/music-command')) for c in client.request.call_args_list),3)
        self.assertIsNotNone(client.navigation_ack)

    def test_preparation_is_single_flight_and_metadata_edits_reuse_audio(self):
        with tempfile.TemporaryDirectory() as d:
            stop=PlaybackStop();release=threading.Event();calls=[]
            client=Client('http://127.0.0.1:1','synthetic')
            def download(track,folder,cancel):
                calls.append(track['id']);release.wait(2);p=Path(folder)/(track['id']+'.wav');p.write_bytes(b'owned');return p
            client.download_track=download;p=PreparedMusic(client,d,stop)
            try:
                track={'id':'b','stream_url':'/api/audio/track/b'}
                self.assertIs(p.request(track),p.request({**track,'title':'edited'}))
                release.set();path=p.get(track)
                self.assertEqual(p.get({**track,'artist':'edited'}),path);self.assertEqual(calls,['b'])
                path.write_bytes(b'corrupted')
                self.assertTrue(p.get(track).is_file());self.assertEqual(calls,['b','b'])
            finally:release.set();p.close()

    def test_retry_wait_is_woken_by_navigation(self):
        stop=PlaybackStop();done=threading.Event()
        worker=threading.Thread(target=lambda:(stop.wait_music(30),done.set()));worker.start()
        stop.music_wake.set();self.assertTrue(done.wait(.5));worker.join(1)

    def test_old_backend_never_receives_new_transition_fields(self):
        client=Client('http://127.0.0.1:1','synthetic');client.playback_stop=PlaybackStop()
        client.playback_stop.transition={'phase':'preparing','bytes_received':10}
        self.assertNotIn('transition',client.music_sample())
        client.preparation_protocol=True
        self.assertEqual(client.music_sample()['transition']['phase'],'preparing')

    def test_mci_timeout_terminates_only_owned_process(self):
        audio=WindowsAudio();audio.command_timeout=.05
        process=Mock();process.poll.return_value=None;process.stdout.readline.side_effect=lambda:(time.sleep(.3) or '{}')
        process.wait.return_value=0
        with patch('playback.subprocess.Popen',return_value=process):
            began=time.monotonic()
            with self.assertRaises(PlayerError):audio.command('status synthetic mode')
            self.assertLess(time.monotonic()-began,.5)
            process.terminate.assert_called()
            with self.assertRaises(PlayerError):audio.command('play synthetic')
            audio.close()
