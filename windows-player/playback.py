"""Windows MCI playback, isolated from the Stage 1 heartbeat thread."""
import ctypes
import os
import queue
import tempfile
import threading
import time
import uuid
import hashlib
import json
import re
import math
from pathlib import Path
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from collections import deque
from contextlib import ExitStack
from time import monotonic as lease_clock
from time import perf_counter as measurement_clock

from errors import PlayerError


def track_duration_label(track):
    """Catalog duration only; never invent an elapsed position."""
    seconds = track.get("duration_seconds")
    if type(seconds) in (int, float) and 0 < seconds <= 31 * 86400 and math.isfinite(seconds):
        seconds = int(seconds)
        return ("%d:%02d:%02d" % (seconds // 3600, seconds // 60 % 60, seconds % 60)
                if seconds >= 3600 else "%d:%02d" % (seconds // 60, seconds % 60))
    label = track.get("duration")
    if isinstance(label, str) and re.fullmatch(r"(?:[0-9]{1,3}:)?[0-9]{1,2}:[0-5][0-9]", label) and any(c in "123456789" for c in label):
        return label
    return "—"


def scope_lease(config,stop):
    value=config.get('valid_for_seconds',300)
    if isinstance(stop,PlaybackStop) and stop.program_controller:
        if type(value)!=int or not 0<value<=30*86400:raise PlayerError('Önbellek yayın yetkisi süresi doldu',403)
        return value
    return value if type(value)==int and 0<value<=300 else 300


class PlaybackStop(threading.Event):
    """Stop audio immediately, even while the music worker is waiting on HTTP."""
    def __init__(self):
        super().__init__()
        self.audio_lock = threading.RLock()
        self.engine = None
        self.files = set()
        self.manual_paused = False
        self.policy_paused = False
        self.program_controller = None
        self.backend_volume = None
        self.local_volume = None
        self.active_audio = False
        self.announcement_engine = None
        self.announcement_kind = None
        self.ducking = False
        self.emergency_engine = None
        self.emergency_pending = False
        self.backend_revision = None
        self.track_id = None
        self.track_title = None
        self.track_artist = None
        self.track_duration = "—"
        self.next_track_title = None
        self.next_track_id = None
        self.active_playlist_name = None
        self.navigation = None
        self.navigation_waiting = False
        self.navigation_result = None
        self.last_error = None
        self.progress_session = uuid.uuid4().hex
        self.progress_sequence = 0
        self.music_wake = threading.Event()
        self.navigation_available = False
        self.navigation_id = None
        self.transition = None
        self.timing_events = deque(maxlen=128)
        self.trace_hook = None

    def trace(self, event, **fields):
        record = {'event': event, 'at_monotonic': measurement_clock(), 'at_utc': datetime.now(timezone.utc).isoformat(), **fields}
        self.timing_events.append(record)
        if self.trace_hook:
            try: self.trace_hook(record)
            except (OSError, PlayerError): pass

    def transition_phase(self, phase, track=None, **fields):
        with self.audio_lock:
            previous = self.transition or {}
            if track is not None and previous.get('track_id')!=track.get('id'):
                previous={**previous,'bytes_received':0,'bytes_total':None}
            self.transition = {**previous, 'phase': phase, **fields}
            if track is not None: self.transition['track_id'] = track.get('id')

    def preparation_progress(self, track_id, size, total):
        with self.audio_lock:
            if self.transition and self.transition.get('track_id') == track_id and self.transition.get('phase') == 'preparing':
                self.transition.update(bytes_received=size, bytes_total=total)

    def wait_music(self, seconds):
        self.music_wake.wait(seconds); self.music_wake.clear()
        return self.is_set()

    def set_track(self, track):
        with self.audio_lock:
            if self.navigation_waiting:
                self.navigation_result = "applied"
                self.navigation_waiting = False
            self.track_duration = track_duration_label(track)
            self.track_artist = str(track.get("artist") or "")[:120]
            value = track.get("id")
            self.track_id = value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) else None
            self.track_title = str(track.get("title") or "İsimsiz parça")[:120]
            self.last_error = None

    def progress_snapshot(self):
        """Read the music engine, not announcement time or a wall-clock guess."""
        with self.audio_lock:
            self.progress_sequence += 1
            sample = {"session_id": self.progress_session, "sequence": self.progress_sequence,
                      "track_id": self.track_id if self.active_audio else None,
                      "position_ms": None, "duration_ms": None, "state": "stopped" if self.is_set() else "unknown"}
            if self.active_audio and self.track_id and self.engine and callable(getattr(type(self.engine), "progress", None)):
                try:
                    measured = self.engine.progress()
                    if measured is not None: sample.update(measured)
                except (PlayerError, ValueError, OSError):
                    pass  # Unknown is safer than a fabricated timer.
            if self.program_controller:
                sample['program_phase']=self.program_controller.state.get('phase','closed')
                sample['program_status']=self.program_controller.state.get('message','Program bekleniyor')[:240]
            return sample

    @property
    def paused(self):return self.manual_paused or self.policy_paused

    @paused.setter
    def paused(self,value):self.manual_paused=bool(value)

    def set_policy_pause(self,value):
        with self.audio_lock:
            before=self.paused;old_policy=self.policy_paused;self.policy_paused=bool(value)
            if before!=self.paused:
                try:
                    if self.engine and self.active_audio:self.engine.pause() if self.paused else self.engine.resume()
                except Exception:self.policy_paused=old_policy;raise
                if self.program_controller:self.program_controller.checkpoint(True)

    def _apply_pause(self):
        if self.engine and self.active_audio:
            self.engine.pause() if self.paused else self.engine.resume()
        if self.announcement_engine:
            if self.manual_paused or self.emergency_engine:self.announcement_engine.pause()
            else:self.announcement_engine.resume()

    def set_manual_pause(self,value):
        with self.audio_lock:
            if self.is_set():return self.paused
            before=self.paused
            if before!=bool(value) or self.manual_paused!=bool(value):
                # Apply before committing the intent: failed native Pause stays failed.
                previous=self.manual_paused;self.manual_paused=bool(value)
                try:
                    if before!=self.paused or previous!=self.manual_paused:self._apply_pause()
                except Exception:self.manual_paused=previous;raise
            if self.program_controller:self.program_controller.checkpoint(True)
            return self.paused

    def telemetry_snapshot(self):
        with self.audio_lock:
            def audible(engine):
                return engine.audible() if callable(getattr(type(engine), "audible", None)) else engine.playing()
            source = None
            if self.emergency_engine and audible(self.emergency_engine): source = "emergency"
            elif self.announcement_engine and not self.emergency_engine and audible(self.announcement_engine): source = "announcement"
            elif self.engine and self.active_audio and audible(self.engine): source = "music"
            volume = self.current_volume()
            return {"playback_state": "playing" if source and (not self.paused or source == "emergency") else ("stopped" if self.is_set() else "paused" if self.paused else "idle"),
                "music_control_version": 1,
                "current_track_artist": self.track_artist, "next_track_title": self.next_track_title,
                "next_track_id": self.next_track_id,
                "active_playlist_name": self.active_playlist_name,
                "audio_source": source, "current_track_id": self.track_id if self.active_audio else None,
                "current_track_title": self.track_title if self.active_audio else None,
                "reported_volume": volume, "music_volume": self.output_volume(volume) if volume is not None else None,
                "applied_volume_revision": self.backend_revision, "last_playback_error": self.last_error}

    def begin_emergency(self, engine, path):
        with self.audio_lock:
            if self.is_set(): return False
            self.files.add(path)
            if self.announcement_engine: self.announcement_engine.pause()
            self.emergency_engine, self.ducking = engine, True
            volume = self.current_volume()
            volume = 50 if volume is None else volume
            if self.engine and self.active_audio: self.engine.set_volume(self.output_volume(volume))
            engine.start(path, volume)
            return True

    def end_emergency(self, engine):
        with self.audio_lock:
            try: engine.close()
            finally:
                self.emergency_engine = None
                self.ducking = self.announcement_engine is not None
                if not self.is_set():
                    if self.announcement_engine and not self.paused:
                        self.announcement_engine.set_volume(self.current_volume())
                        self.announcement_engine.resume()
                    if self.engine and self.active_audio: self.engine.set_volume(self.output_volume(self.current_volume()))

    def output_volume(self, volume):
        return max(0, volume // 5) if self.ducking else volume

    def begin_announcement(self, engine, path, program_warning=False):
        with self.audio_lock:
            if self.is_set() or self.manual_paused:
                return False
            if self.announcement_engine:
                if self.announcement_kind=='program' and not program_warning:
                    self.announcement_engine.close()
                else:return False
            self.files.add(path)
            self.announcement_engine = engine
            self.announcement_kind='program' if program_warning else 'normal'
            self.ducking = True
            volume = self.current_volume()
            volume = 50 if volume is None else volume
            if self.engine and self.active_audio:
                self.engine.set_volume(self.output_volume(volume))
            engine.start(path, 0 if self.emergency_engine else volume)
            if self.emergency_engine: engine.pause()
            return True

    def end_announcement(self, engine):
        with self.audio_lock:
            try:
                engine.close()
            finally:
                if self.announcement_engine is not engine:return
                self.announcement_engine = None
                self.announcement_kind=None
                self.ducking = self.emergency_engine is not None
                if not self.is_set() and self.engine and self.active_audio:
                    self.engine.set_volume(self.output_volume(self.current_volume()))

    def bind(self, engine):
        with self.audio_lock:
            self.engine = engine

    def start_audio(self, engine, path, volume, track=None):
        with self.audio_lock:
            if self.is_set():
                path.unlink(missing_ok=True)
                return False
            self.files.add(path)
            volume = self.sync_volume(volume)
            controller=self.program_controller
            if controller:
                self.track_program_scope=controller.automation.get('scope')
                self.track_playlist_id=controller.automation.get('playlist_id')
            position=controller.restore(track or {}) if controller else 0
            if self.navigation:
                self.navigation, self.navigation_waiting = None, True
            if callable(getattr(type(engine),'start_at',None)):
                engine.start_at(path,self.output_volume(volume),position,self.paused)
            else:engine.start(path, self.output_volume(volume))
            if controller:controller.resume_pending=False
            self.track_id = None  # Do not attribute a new engine position to the previous track.
            self.active_audio = True
            if self.paused:
                engine.pause()
            return True

    def sync_volume(self, volume, revision=None):
        """A changed backend value takes precedence over the local slider."""
        with self.audio_lock:
            if volume != self.backend_volume or (revision is not None and revision != self.backend_revision):
                self.backend_volume = volume
                self.local_volume = None
            if revision is not None: self.backend_revision = revision
            effective = volume if self.local_volume is None else self.local_volume
            if self.active_audio and self.engine:
                self.engine.set_volume(self.output_volume(effective))
            if self.announcement_engine:
                self.announcement_engine.set_volume(effective)
            if self.emergency_engine: self.emergency_engine.set_volume(effective)
            return effective

    def current_volume(self):
        with self.audio_lock:
            return self.backend_volume if self.local_volume is None else self.local_volume

    def set_local_volume(self, volume):
        with self.audio_lock:
            if self.is_set():
                return
            value = max(0, min(100, int(volume)))
            if self.engine and self.active_audio:
                self.engine.set_volume(self.output_volume(value))
            if self.announcement_engine:
                self.announcement_engine.set_volume(value)
            if self.emergency_engine: self.emergency_engine.set_volume(value)
            self.local_volume = value

    def toggle_pause(self):
        return self.set_manual_pause(not self.manual_paused)

    def end_audio(self, engine):
        with self.audio_lock:
            self.active_audio = False
            engine.close()
            # Consume under the same lock that closes this track. A command
            # accepted at EOF must never leak into the following track.
            navigation, self.navigation = self.navigation, None
            if navigation: self.navigation_waiting = True
            return navigation

    def set(self):
        self.music_wake.set()
        if self.program_controller:
            try:self.program_controller.checkpoint(True)
            except Exception:pass
        super().set()
        with self.audio_lock:
            self.active_audio = False
            try:
                try:
                    if self.engine:
                        self.engine.close()
                finally:
                    if self.announcement_engine:
                        self.announcement_engine.close()
            finally:
                try:
                    if self.emergency_engine: self.emergency_engine.close()
                finally:
                    for path in list(self.files):
                        path.unlink(missing_ok=True)
                    self.files.clear()


class WindowsAudio:
    def __init__(self):
        if os.name != "nt":
            raise PlayerError("Müzik oynatma Windows gerektirir.")
        self.alias = "xras" + uuid.uuid4().hex
        self.opened = False
        self.lock = threading.RLock()
        self.commands = None
        self.thread = None
        self.process = None
        self.broken = False
        self.command_timeout = 5
        self.start_timings = {}

    def command(self, text):
        with self.lock:
            if self.broken: raise PlayerError('MCI işçisi zaman aşımından sonra kapatıldı')
            if self.thread is None:
                self.commands = queue.Queue()
                self.thread = threading.Thread(target=self._audio_commands, daemon=True)
                self.thread.start()
            done, result = threading.Event(), []
            self.commands.put((text, done, result))
            if not done.wait(self.command_timeout):
                self.broken = True
                self._terminate_process()
                raise PlayerError('MCI komutu zaman aşımına uğradı; ses işçisi kapatıldı')
            if isinstance(result[0], Exception):
                raise result[0]
            return result[0]

    def _audio_commands(self):
        try:
            command = [sys.executable,'--mci-worker'] if getattr(sys,'frozen',False) else [sys.executable,'-I','-u',str(Path(__file__).with_name('mci_worker.py'))]
            self.process = subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                text=True,encoding='utf-8',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            if self.broken: return
            while True:
                item = self.commands.get()
                if item is None: return
                text, done, result = item
                try:
                    if self.broken: raise PlayerError('MCI işçisi kapalı')
                    self.process.stdin.write(json.dumps({'command':text})+'\n');self.process.stdin.flush()
                    response=json.loads(self.process.stdout.readline())
                    if not response.get('ok'):raise PlayerError('Windows ses motoru hatası (kod %s).'%response.get('error'))
                    result.append(response['value'])
                except Exception:
                    result.append(PlayerError('MCI ses işlemi tamamlanamadı'))
                finally:done.set()
        finally:
            self._terminate_process()

    def _terminate_process(self):
        process=getattr(self,'process',None)
        if process is not None:
            try:
                if process.poll() is None: process.terminate()
                process.wait(timeout=2)
            except (OSError,subprocess.TimeoutExpired):
                process.kill();process.wait(timeout=2)
            finally:
                for stream in (process.stdin,process.stdout):
                    if stream:
                        try:stream.close()
                        except OSError:pass

    def start(self, path, volume):
        return self.start_at(path,volume,0,False)

    def start_at(self,path,volume,position,paused=False):
        with self.lock:
            began=time.monotonic()
            self.close()
            try:
                opened=time.monotonic()
                self.command(f'open "{path.resolve()}" type mpegvideo alias {self.alias}')
                open_ms=(time.monotonic()-opened)*1000
                self.opened = True
                self.command(f"set {self.alias} time format milliseconds")
                self.set_volume(volume)
                length=int(self.command(f"status {self.alias} length"))
                position=max(0,min(int(position),max(0,length-1)))
                self.suspended_start=bool(paused)
                play_at=time.monotonic()
                if paused:self.command(f"seek {self.alias} to {position}")
                else:self.command(f"play {self.alias} from {position}")
                self.start_timings={'open_ms':round(open_ms,2),'play_ms':round((time.monotonic()-play_at)*1000,2),'mci_total_ms':round((time.monotonic()-began)*1000,2)}
            except (PlayerError,ValueError,TypeError):
                self.close()
                raise

    def set_volume(self, volume):
        with self.lock:
            if self.opened:
                self.command(f"setaudio {self.alias} volume to {max(0, min(100, volume)) * 10}")

    def playing(self):
        with self.lock:
            return self.opened and (getattr(self,'suspended_start',False) or self.command(f"status {self.alias} mode") in ("playing", "paused"))

    def audible(self):
        with self.lock:
            return self.opened and self.command(f"status {self.alias} mode") == "playing"

    def progress(self):
        with self.lock:
            if not self.opened: return None
            mode = self.command(f"status {self.alias} mode")
            duration = int(self.command(f"status {self.alias} length"))
            position = int(self.command(f"status {self.alias} position"))
            if not 0 < duration <= 31 * 86400000 or not 0 <= position <= duration: return None
            return {"position_ms": position, "duration_ms": duration,
                    "state": 'paused' if getattr(self,'suspended_start',False) else mode if mode in ("playing", "paused", "stopped") else "unknown"}

    def pause(self):
        with self.lock:
            if self.opened and not getattr(self,'suspended_start',False):
                self.command(f"pause {self.alias}")

    def resume(self):
        with self.lock:
            if self.opened:
                if getattr(self,'suspended_start',False):
                    self.command(f"play {self.alias}");self.suspended_start=False
                else:self.command(f"resume {self.alias}")

    def close(self):
        with self.lock:
            try:
                if self.opened:
                    try:
                        if not getattr(self,'broken',False):self.command(f"close {self.alias}")
                    finally:
                        self.opened = False
            finally:
                if self.thread is not None:
                    self.commands.put(None)
                    self.thread.join(timeout=2)
                    self.thread = None


def run_music(client, stop, emit, engine_factory=WindowsAudio, retry_seconds=30, poll_seconds=0.2):
    engine = None
    announcement_thread = None
    last_config, last_playlist = None, None
    verified_until = 0
    audio_cache = {}
    final_status = "Müzik durduruldu."
    def report(state, track=None, volume=None, error=None):
        update = getattr(client, "report_playback", None)
        if callable(update):
            update(state, track, volume, error)
    report("idle")
    try:
        while not stop.is_set():
            try:
                engine = engine_factory()
                break
            except Exception:
                emit("music", "Ses motoru başlatılamadı; tekrar denenecek.")
                report("retrying", error="playback")
                stop.wait(retry_seconds)
        if engine is None:
            return
        if isinstance(stop, PlaybackStop):
            stop.bind(engine)
            if callable(getattr(type(client), "announcements", None)):
                from announcements import run_announcements
                announcement_thread = threading.Thread(target=run_announcements,
                    args=(client, stop, emit, engine_factory), daemon=True)
                announcement_thread.start()
        with tempfile.TemporaryDirectory(prefix="xras-audio-") as directory, ExitStack() as resources:
            preparer = client.prepare_tracks(directory, stop) if callable(getattr(type(client),'prepare_tracks',None)) else None
            if preparer: resources.callback(preparer.close)
            while not stop.is_set():
                played = False
                cycle_failed = False
                try:
                    try:
                        config = client.config()
                        last_config = config
                        lease = scope_lease(config,stop)
                        verified_until = lease_clock() + lease
                    except PlayerError as exc:
                        if exc.status in (401, 403) or last_config is None or lease_clock() >= verified_until:
                            raise
                        config = last_config
                        emit("music", "Ağ kesildi; doğrulanmış önbellek kullanılıyor.")
                    if stop.is_set():
                        break
                    volume = stop.sync_volume(config["volume"]) if isinstance(stop, PlaybackStop) else config["volume"]
                    emit("volume", volume)
                    try:
                        playlist = client.playlist()
                        last_playlist = playlist
                    except PlayerError as exc:
                        if (exc.status in (401, 403) or last_playlist is None or lease_clock() >= verified_until
                                or (last_playlist.get("playlist") or {}).get("id") != config.get("current_playlist_id")):
                            raise
                        playlist = last_playlist
                    tracks = [t for t in playlist["tracks"] if isinstance(t, dict) and t.get("has_file") and t.get("stream_url")] if playlist.get("playlist") else []
                    if isinstance(stop, PlaybackStop):
                        stop.active_playlist_name = str((playlist.get("playlist") or {}).get("name") or "")[:120]
                        if not tracks:
                            stop.next_track_title = None
                            stop.next_track_id = None
                    index = 0
                    if isinstance(stop, PlaybackStop):
                        stop.navigation_available = bool(tracks)
                        if stop.navigation and tracks:
                            anchor = next((i for i,t in enumerate(tracks) if t['id']==stop.track_id),0)
                            index = (anchor + (-1 if stop.navigation=='previous' else 1)) % len(tracks)
                            stop.navigation, stop.navigation_waiting = None, True
                    if isinstance(stop,PlaybackStop) and stop.program_controller and stop.program_controller.resume_pending:
                        resume_id=stop.program_controller.store.get('intent',{}).get('track_id')
                        index=next((i for i,t in enumerate(tracks) if t.get('id')==resume_id),0)
                    while index < len(tracks):
                        track = tracks[index]
                        index += 1
                        if isinstance(stop, PlaybackStop):
                            stop.next_track_title = str(tracks[index % len(tracks)].get("title") or "")[:120]
                            stop.next_track_id = tracks[index % len(tracks)].get("id")
                        if stop.is_set():
                            break
                        if not isinstance(track, dict) or not track.get("has_file") or not track.get("stream_url"):
                            continue
                        path = None
                        refresh_playlist = False
                        navigation = None
                        report("idle", volume=volume)
                        try:
                            if preparer:
                                stop.transition_phase('preparing', track)
                                path = preparer.get(track)
                                if lease_clock() >= verified_until: raise PlayerError('Yayın yetkisi süresi doldu',403)
                                if stop.navigation and not stop.navigation_waiting:
                                    index = (index-2 if stop.navigation=='previous' else index) % len(tracks)
                                    stop.navigation, stop.navigation_waiting = None, True
                                    continue
                            cache_key = hashlib.sha256(json.dumps(track, sort_keys=True).encode()).hexdigest()
                            cached = audio_cache.get(cache_key)
                            if preparer:
                                pass
                            elif cached and cached.exists():
                                path = Path(directory) / (str(track["id"]) + cached.suffix)
                                shutil.copyfile(cached, path)
                            else:
                                path = client.download_track(track, directory, stop)
                                if not stop.is_set() and path.stat().st_size <= 100 * 1024 * 1024:
                                    cache_folder = Path(directory) / "cache"
                                    cache_folder.mkdir(exist_ok=True)
                                    cached = cache_folder / (cache_key + path.suffix)
                                    # Bound the per-session cache to 100 MiB.
                                    if sum(p.stat().st_size for p in audio_cache.values() if p.exists()) + path.stat().st_size > 100 * 1024 * 1024:
                                        for old in audio_cache.values():
                                            old.unlink(missing_ok=True)
                                        audio_cache.clear()
                                    shutil.copyfile(path, cached)
                                    audio_cache[cache_key] = cached
                            if stop.is_set():
                                break
                            if isinstance(stop, PlaybackStop):
                                stop.transition_phase('opening', track)
                                stop.trace('mci_start', track_id=track['id'], command_id=stop.navigation_id)
                                if not stop.start_audio(engine, path, config["volume"],track):
                                    break
                            else:
                                engine.start(path, config["volume"])
                            played = True
                            if preparer and not stop.paused and not engine.audible(): raise PlayerError('MCI oynatma başlangıcını doğrulamadı')
                            if isinstance(stop, PlaybackStop): stop.set_track(track)
                            if preparer:
                                if not stop.paused and not engine.audible(): raise PlayerError('MCI oynatma başlangıcını doğrulamadı')
                                stop.transition_phase('paused' if stop.paused else 'playing', track)
                                stop.trace('music_started', track_id=track['id'], command_id=stop.navigation_id, **getattr(engine,'start_timings',{}))
                                preparer.window(track,tracks[index % len(tracks)],tracks[(index-2) % len(tracks)])
                            report("playing", track.get("id"), volume)
                            emit("track", {"title": str(track.get("title") or "İsimsiz parça"),
                                           "artist": str(track.get("artist") or "Sanatçı bilgisi yok"), "duration": track_duration_label(track)})
                            emit("music", "Çalıyor: " + str(track.get("title") or track["id"]))
                            checked = time.monotonic()
                            while not stop.is_set() and engine.playing():
                                if isinstance(stop, PlaybackStop):
                                    with stop.audio_lock:
                                        navigation = stop.navigation
                                    if navigation:
                                        if not preparer: break
                                        target = tracks[(index-2) % len(tracks)] if navigation=='previous' else tracks[index % len(tracks)]
                                        try:
                                            if preparer.ready(target): break
                                            stop.transition_phase('preparing', target)
                                        except PlayerError as exc:
                                            if exc.status in (401,403): raise
                                            stop.navigation,stop.navigation_result = None,'failed'
                                            stop.transition_phase('failed',target)
                                        navigation = None
                                if preparer and preparer.fatal: raise preparer.fatal
                                if lease_clock() >= verified_until:
                                    raise PlayerError("Yayın yetkisi ağ kesintisinde yenilenemedi; yeniden bağlanma bekleniyor.")
                                if isinstance(stop, PlaybackStop):
                                    report("idle" if stop.paused else "playing", track.get("id"), stop.current_volume())
                                if (stop.wait_music(poll_seconds) if preparer else stop.wait(poll_seconds)):
                                    break
                                if time.monotonic() - checked >= 30:
                                    # Recheck authorization/active playlist without blocking heartbeat.
                                    try:
                                        fresh = client.config()
                                        if fresh.get("current_playlist_id") != config.get("current_playlist_id"):
                                            refresh_playlist = True
                                            break
                                        config = fresh
                                        last_config = fresh
                                        lease = scope_lease(fresh,stop)
                                        verified_until = lease_clock() + lease
                                        if stop.is_set():
                                            break
                                        volume = stop.sync_volume(config["volume"]) if isinstance(stop, PlaybackStop) else config["volume"]
                                        if not isinstance(stop, PlaybackStop):
                                            engine.set_volume(volume)
                                        emit("volume", volume)
                                        report("idle" if isinstance(stop, PlaybackStop) and stop.paused else "playing", track.get("id"), volume)
                                    except PlayerError as exc:
                                        if exc.status in (401, 403):
                                            raise
                                        emit("music", "Ağ geçici olarak kesildi; indirilen parça çalıyor.")
                                    checked = time.monotonic()
                        except PlayerError as exc:
                            if exc.status in (401, 403):
                                raise
                            emit("music", str(exc))
                            cycle_failed = True
                            report("retrying", error="download")
                        except Exception:
                            cycle_failed = True
                            emit("music", "Müzik işlemi başarısız; kontrollü olarak tekrar denenecek.")
                            report("retrying", error="unexpected")
                        finally:
                            try:
                                if isinstance(stop, PlaybackStop):
                                    navigation = stop.end_audio(engine)
                                    if navigation == "previous": index = (index - 2) % len(tracks)
                                    if preparer and navigation=='next' and index==len(tracks): index=0
                                else:
                                    engine.close()
                            except Exception:
                                cycle_failed = True
                                emit("music", "Ses kaynağı temizlenemedi; tekrar denenecek.")
                                report("retrying", error="playback")
                            finally:
                                if path and not preparer:
                                    path.unlink(missing_ok=True)
                        if refresh_playlist:
                            break
                        if (isinstance(stop, PlaybackStop) and not stop.is_set() and not cycle_failed
                                and (playlist.get("playlist") or {}).get("album_ids") and not (preparer and navigation)):
                            # Album membership can change while a long file plays.
                            # Refresh only at a track boundary, without restarting it.
                            try:
                                fresh_playlist = client.playlist()
                                if (fresh_playlist.get("playlist") or {}).get("id") == (playlist.get("playlist") or {}).get("id"):
                                    fresh_tracks = [t for t in fresh_playlist["tracks"] if isinstance(t, dict) and t.get("has_file") and t.get("stream_url")]
                                    anchor = next((i for i, t in enumerate(fresh_tracks) if t["id"] == track["id"]), None)
                                    index = anchor + 1 if anchor is not None else min(index, len(fresh_tracks))
                                    if navigation == "previous" and fresh_tracks:
                                        index = ((anchor or 0) - 1) % len(fresh_tracks)
                                    tracks, playlist, last_playlist = fresh_tracks, fresh_playlist, fresh_playlist
                            except PlayerError as exc:
                                if exc.status in (401, 403): raise
                                # Keep the already-authorized list until its lease expires.
                    if (not played or cycle_failed) and not stop.is_set():
                        if not cycle_failed:
                            report("retrying", error="no_tracks")
                        emit("music", "Uygun parça yok veya erişilemiyor; tekrar denenecek.")
                        stop.wait_music(retry_seconds) if preparer else stop.wait(retry_seconds)
                    elif not stop.is_set():
                        stop.wait(poll_seconds)
                except Exception as exc:
                    emit("music", str(exc) if isinstance(exc, PlayerError) else "Müzik bağlantısı başarısız; tekrar denenecek.")
                    report("retrying", error="unexpected")
                    if isinstance(exc, PlayerError) and exc.status in (401, 403):
                        final_status = str(exc)
                        report("error", error="authorization")
                        stop.set()
                        break
                    stop.wait_music(retry_seconds) if preparer else stop.wait(retry_seconds)
    except Exception:
        final_status = "Müzik servisi durdu; bağlantıyı yeniden başlatın."
        report("error", error="unexpected")
        stop.set()
        emit("music", final_status)
    finally:
        if announcement_thread:
            stop.set()
            announcement_thread.join()
        if engine:
            try:
                engine.close()
            except Exception:
                emit("music", "Ses motoru kapatılamadı.")
        if final_status == "Müzik durduruldu.":
            report("stopped")
        emit("music", final_status)
