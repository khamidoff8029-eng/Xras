import tempfile,unittest,threading,time,struct
from pathlib import Path
from datetime import datetime,timedelta
from unittest.mock import Mock,patch
from program import evaluate,at,TR,DEFAULT,ProgramStore,Controller
from playback import PlaybackStop,WindowsAudio,scope_lease
from player import Client,PlayerError

DAY='2026-10-26'
def policy(**kwargs):
    return {'scope':'customer:branch','playlist_id':'list','program':{**DEFAULT,'prayer_enabled':True,**kwargs},'calendar':{'days':{DAY:{'fajr':'05:55','dhuhr':'13:00','asr':'16:00','maghrib':'18:16','isha':'20:00'}}}}

class ProgramTests(unittest.TestCase):
    def test_cached_playlist_cannot_cross_a_new_playlist_assignment(self):
        from datetime import timezone
        with tempfile.TemporaryDirectory() as d:
            client=Client('http://127.0.0.1:1','synthetic-program');client.program_root=Path(d)
            config={'device_id':'device','name':'device','volume':0,'current_playlist_id':'new-list','automation':{**policy(),'offline_valid_until':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()}}
            client.setup_program(config)
            client.program_store.put('playlist',{'playlist':{'id':'old-list'},'tracks':[]})
            client.request=Mock(side_effect=PlayerError('offline'))
            with self.assertRaises(PlayerError):client.playlist()
            client.program_store.put('playlist',{'playlist':{'id':'new-list'},'tracks':[]})
            self.assertEqual(client.playlist()['playlist']['id'],'new-list')

    def test_offline_revocation_is_durable_and_fails_closed(self):
        from datetime import timezone
        with tempfile.TemporaryDirectory() as d:
            client=Client('http://127.0.0.1:1','synthetic-program');client.program_root=Path(d)
            config={'device_id':'device','name':'device','volume':0,'current_playlist_id':'list','automation':{**policy(),'offline_valid_until':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()}}
            client.setup_program(config);client.revoke_offline()
            second=Client(client.base,client.key);second.program_root=Path(d)
            second.request=Mock(side_effect=PlayerError('offline'))
            with self.assertRaises(PlayerError):second.config()

    def test_warning_ducks_restores_and_is_never_repeated_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'program.bin';store=ProgramStore(path,lambda data,decrypt=False:data)
            audio=Path(d)/'warning.wav';audio.write_bytes(b'synthetic');store.keep('announcement','warn',audio)
            data=policy();data['warning_audio']={'id':'warn'}
            stop=PlaybackStop();music=Mock();stop.bind(music);stop.active_audio=True;stop.backend_volume=50
            with patch('program.datetime') as clock:
                clock.strptime=datetime.strptime;clock.now.return_value=at(DAY,'12:00');c=Controller(stop,store,data)
            voice=Mock();voice.playing.side_effect=[True,False,False]
            with patch('playback.WindowsAudio',return_value=voice):
                c.tick(at(DAY,'12:57'));c.warning_thread.join(3)
                self.assertFalse(c.warning_thread.is_alive())
                c.tick(at(DAY,'12:57'))
                with patch('program.datetime') as clock:
                    clock.strptime=datetime.strptime;clock.now.return_value=at(DAY,'12:57')
                    second=Controller(PlaybackStop(),ProgramStore(path,lambda data,decrypt=False:data),data)
            voice.start.assert_called_once();music.set_volume.assert_any_call(10)
            self.assertEqual(music.set_volume.call_args.args[0],50)
            self.assertIsNone(second.warning_thread)
    def test_normal_announcement_keeps_priority_and_music_schedule_does_not_mute_it(self):
        stop=PlaybackStop();stop.backend_volume=50;music=Mock();stop.bind(music);stop.active_audio=True
        warning,normal=Mock(),Mock()
        stop.begin_announcement(warning,'warning',program_warning=True)
        self.assertTrue(stop.begin_announcement(normal,'normal'))
        warning.close.assert_called_once();stop.end_announcement(warning)
        self.assertIs(stop.announcement_engine,normal)
        stop.set_policy_pause(True);normal.pause.assert_not_called()
        stop.set_manual_pause(True);normal.pause.assert_called_once()
    def test_verified_media_can_be_loaded_without_network(self):
        with tempfile.TemporaryDirectory() as d:
            client=Client('http://127.0.0.1:1','synthetic-cache');client.program_store=ProgramStore(Path(d)/'cache.bin',lambda data,decrypt=False:data)
            source=Path(d)/'source.wav';source.write_bytes(b'owned bytes');client.program_store.keep('track','song',source)
            folder=Path(d)/'play';folder.mkdir();client.download_audio=Mock(side_effect=AssertionError('network not permitted'))
            cached=client.download_track({'id':'song','stream_url':'/api/audio/track/song'},folder,PlaybackStop())
            self.assertEqual(cached.read_bytes(),b'owned bytes');client.download_audio.assert_not_called()
    def test_new_offline_authority_is_bounded_and_does_not_change_legacy_lease(self):
        stop=PlaybackStop();self.assertEqual(scope_lease({'valid_for_seconds':604800},stop),300)
        stop.program_controller=object();self.assertEqual(scope_lease({'valid_for_seconds':604800},stop),604800)
        with self.assertRaises(PlayerError):scope_lease({'valid_for_seconds':0},stop)
    def test_default_hours_and_exact_seven_minute_pause(self):
        p=policy()
        for clock,phase in [('08:59','closed'),('09:00','open'),('12:57','open'),('12:59','prayer_pause'),('13:05','prayer_pause'),('13:06','open'),('21:35','closed')]:
            self.assertEqual(evaluate(p,at(DAY,clock))['phase'],phase,clock)
        self.assertEqual(evaluate(p,at(DAY,'12:57'))['warning'][1],'dhuhr')
        self.assertIsNone(evaluate(p,at(DAY,'05:52'))['warning'])
    def test_closing_wins_and_per_day_duration_and_missing_day(self):
        p=policy();p['calendar']['days'][DAY]['isha']='21:34'
        self.assertEqual(evaluate(p,at(DAY,'21:33'))['phase'],'prayer_pause')
        self.assertEqual(evaluate(p,at(DAY,'21:35'))['phase'],'closed')
        p=policy(day_durations={DAY:{'dhuhr':8}})
        self.assertEqual(evaluate(p,at(DAY,'13:08'))['phase'],'prayer_pause')
        self.assertEqual(evaluate(p,at(DAY,'13:09'))['phase'],'open')
        self.assertEqual(evaluate(p,at('2026-10-27','10:00'))['phase'],'times_missing')
    def test_opening_during_existing_prayer_waits_without_notice(self):
        p=policy();p['calendar']['days'][DAY]['fajr']='08:58'
        self.assertEqual(evaluate(p,at(DAY,'09:00'))['phase'],'prayer_pause')
        self.assertIsNone(evaluate(p,at(DAY,'08:55'))['warning'])
        self.assertEqual(evaluate(p,at(DAY,'09:04'))['phase'],'open')
    def test_manual_pause_survives_prayer_end_and_restart(self):
        with tempfile.TemporaryDirectory() as d:
            store=ProgramStore(Path(d)/'program.bin',lambda data,decrypt=False:data)
            stop=PlaybackStop();engine=Mock();stop.bind(engine);stop.active_audio=True
            with patch('program.datetime') as clock:
                clock.strptime=datetime.strptime;clock.now.return_value=at(DAY,'12:00')
                c=Controller(stop,store,policy())
            stop.set_manual_pause(True);c.tick(at(DAY,'12:59'));c.tick(at(DAY,'13:06'))
            self.assertTrue(stop.paused);engine.resume.assert_not_called()
            stop2=PlaybackStop()
            with patch('program.datetime') as clock:
                clock.strptime=datetime.strptime;clock.now.return_value=at(DAY,'13:06')
                Controller(stop2,ProgramStore(Path(d)/'program.bin',lambda data,decrypt=False:data),policy())
            self.assertTrue(stop2.paused)
    def test_durable_warning_claim_cannot_replay_after_restart(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'program.bin';store=ProgramStore(path,lambda data,decrypt=False:data)
            self.assertTrue(store.claim('branch:'+DAY+':dhuhr'))
            self.assertFalse(ProgramStore(path,lambda data,decrypt=False:data).claim('branch:'+DAY+':dhuhr'))
    def test_pause_position_is_saved_exactly_and_restored_only_same_scope(self):
        class Engine:
            def progress(self):return {'position_ms':65432,'duration_ms':13200000,'state':'paused'}
            def pause(self):pass
            def resume(self):pass
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'program.bin';store=ProgramStore(path,lambda data,decrypt=False:data)
            stop=PlaybackStop()
            with patch('program.datetime') as clock:
                clock.strptime=datetime.strptime;clock.now.return_value=at(DAY,'12:00')
                controller=Controller(stop,store,policy())
            stop.bind(Engine());stop.active_audio=True;stop.set_track({'id':'track'})
            controller.tick(at(DAY,'12:59'))
            self.assertEqual(store.get('intent')['position_ms'],65432)
            stop2=PlaybackStop()
            with patch('program.datetime') as clock:
                clock.strptime=datetime.strptime;clock.now.return_value=at(DAY,'13:02')
                controller2=Controller(stop2,ProgramStore(path,lambda data,decrypt=False:data),policy())
            self.assertTrue(stop2.paused)
            self.assertEqual(controller2.restore({'id':'track'}),65432)
            controller2.automation['scope']='other';self.assertEqual(controller2.restore({'id':'track'}),0)
    def test_media_cache_integrity_and_no_external_paths(self):
        with tempfile.TemporaryDirectory() as d:
            store=ProgramStore(Path(d)/'cache.bin',lambda data,decrypt=False:data);source=Path(d)/'sound.wav';source.write_bytes(b'owned')
            store.keep('track','song',source);path=store.cached('track','song');self.assertEqual(path.read_bytes(),b'owned')
            path.write_bytes(b'wrong');self.assertIsNone(store.cached('track','song'))
    def test_cached_cold_start_and_expiry_never_calls_live_api(self):
        from datetime import timezone
        with tempfile.TemporaryDirectory() as d:
            client=Client('http://127.0.0.1:1','synthetic-program');client.program_root=Path(d)
            client.program_store=ProgramStore(client.program_path())
            config={'device_id':'device','name':'device','volume':0,'current_playlist_id':'list','automation':{**policy(),'offline_valid_until':(datetime.now(timezone.utc)+timedelta(days=1)).isoformat()}}
            client.setup_program(config);client.program_store.put('playlist',{'playlist':{'id':'list'},'tracks':[]})
            second=Client('http://127.0.0.1:1','synthetic-program');second.program_root=Path(d);second.request=Mock(side_effect=PlayerError('offline'))
            self.assertEqual(second.config()['device_id'],'device');self.assertEqual(second.playlist()['tracks'],[])
            cached=second.program_store.get('config');cached['automation']['offline_valid_until']='2000-01-01T00:00:00+00:00';second.program_store.put('config',cached)
            with self.assertRaises(PlayerError):second.config()
            third=Client('http://127.0.0.1:1','different-key');third.program_root=Path(d);third.request=Mock(side_effect=PlayerError('offline'))
            with self.assertRaises(PlayerError):third.config()

class NativeProgramTests(unittest.TestCase):
    def test_restart_seek_is_silent_during_break_then_resumes_same_second(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'resume.wav';size=44+16000*180
            with path.open('wb') as f:
                f.write(struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',size-8,b'WAVE',b'fmt ',16,1,1,8000,16000,2,16,b'data',size-44));f.truncate(size)
            engine=WindowsAudio()
            try:
                engine.start_at(path,0,65432,True)
                self.assertFalse(engine.audible());self.assertTrue(engine.playing());self.assertEqual(engine.progress()['position_ms'],65432)
                time.sleep(.1);self.assertEqual(engine.progress()['position_ms'],65432)
                engine.resume();time.sleep(.15);self.assertGreaterEqual(engine.progress()['position_ms'],65432)
                self.assertLess(engine.progress()['position_ms'],67000)
            finally:engine.close()
