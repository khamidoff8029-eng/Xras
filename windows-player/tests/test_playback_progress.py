import os
from pathlib import Path
import struct
import tempfile
import time
import unittest
from unittest.mock import Mock
from playback import WindowsAudio, PlaybackStop, run_music
from player import Client, PlayerError
from ui import progress_time


class ProgressContracts(unittest.TestCase):
    def test_new_album_tracks_join_at_boundary_without_restarting_current_song(self):
        client,engine,stop=Mock(),Mock(),PlaybackStop()
        tracks=[{'id':tid,'has_file':True,'stream_url':'/audio','title':tid} for tid in 'abc']
        client.config.side_effect=[{'volume':0,'current_playlist_id':'list'},PlayerError('stop',status=403)]
        client.playlist.side_effect=[{'playlist':{'id':'list','album_ids':['album']},'tracks':tracks[:2]}]+[{'playlist':{'id':'list','album_ids':['album']},'tracks':tracks}]*5
        def download(track,directory,event):
            path=Path(directory)/(track['id']+'.wav');path.write_bytes(b'synthetic');return path
        client.download_track.side_effect=download;played=[]
        def start(path,volume):
            played.append(path.stem)
            if len(played)==3:stop.set()
        engine.start.side_effect=start;engine.playing.return_value=False
        run_music(client,stop,lambda *a:None,lambda:engine,poll_seconds=0)
        self.assertEqual(played,['a','b','c'])

    def test_format_four_hours_and_unknown(self):
        self.assertEqual(progress_time(5075000),"01:24:35")
        self.assertEqual(progress_time(13200000),"03:40:00")
        self.assertEqual(progress_time(None),"—:—:—")

    def test_samples_are_music_scoped_and_serial_even_when_paused(self):
        class Engine:
            def progress(self): return {"position_ms":5075000,"duration_ms":13200000,"state":"paused"}
        stop=PlaybackStop();stop.bind(Engine());stop.active_audio=True;stop.set_track({"id":"music"})
        a,b=stop.progress_snapshot(),stop.progress_snapshot()
        self.assertEqual(a["position_ms"],b["position_ms"])
        self.assertEqual(a["track_id"],"music");self.assertEqual(a["state"],"paused")
        self.assertGreater(b["sequence"],a["sequence"])
        self.assertEqual(a["session_id"],b["session_id"])
        stop.active_audio=False
        self.assertIsNone(stop.progress_snapshot()["position_ms"])

    def test_old_backend_fallback_once_and_ack_has_no_unknown_fields(self):
        client=Client("http://localhost:8000","synthetic");client.playback_stop=PlaybackStop()
        client.request=Mock(side_effect=[PlayerError("not found",status=404),{"command":None},{"command":None}])
        client.poll_music_command();client.poll_music_command()
        self.assertEqual([c.args[0] for c in client.request.call_args_list],["/player/music-command/poll","/player/music-command","/player/music-command"])
        client.request=Mock();client.send_music_ack("cmd","applied")
        self.assertEqual(client.request.call_args.args[1],{"status":"applied"})

    def test_supported_backend_gets_position_in_ack_without_extra_poll(self):
        client=Client("http://localhost:8000","synthetic");client.playback_stop=PlaybackStop()
        client.request=Mock(side_effect=[{"command":{"id":"cmd","action":"pause"},"progress_supported":True},{"ok":True}])
        client.poll_music_command()
        self.assertEqual(client.request.call_count,2)
        payload=client.request.call_args.args[1]
        self.assertEqual(payload["status"],"applied")
        self.assertIn("session_id",payload["progress"])


@unittest.skipUnless(os.name=="nt","Windows MCI required")
class NativeProgressTests(unittest.TestCase):
    def test_actual_three_hour_file_pause_resume_and_position(self):
        with tempfile.TemporaryDirectory(prefix="xras-progress-") as directory:
            path=Path(directory)/"long.wav"
            size=44+8000*2*3*3600
            with path.open('wb') as f:
                f.write(struct.pack('<4sI4s4sIHHIIHH4sI',b'RIFF',size-8,b'WAVE',b'fmt ',16,1,1,8000,16000,2,16,b'data',size-44));f.truncate(size)
            engine=WindowsAudio()
            try:
                engine.start(path,0);time.sleep(.15)
                a=engine.progress();self.assertGreater(a["position_ms"],0);self.assertEqual(a["duration_ms"],10800000)
                engine.pause();a=engine.progress();time.sleep(.15);b=engine.progress()
                self.assertEqual(a["position_ms"],b["position_ms"]);self.assertEqual(b["state"],"paused")
                engine.resume();time.sleep(.15);self.assertGreater(engine.progress()["position_ms"],b["position_ms"])
            finally:engine.close()
