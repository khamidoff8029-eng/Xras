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
from pathlib import Path
import shutil
from time import monotonic as lease_clock

from errors import PlayerError


class PlaybackStop(threading.Event):
    """Stop audio immediately, even while the music worker is waiting on HTTP."""
    def __init__(self):
        super().__init__()
        self.audio_lock = threading.RLock()
        self.engine = None
        self.files = set()
        self.paused = False
        self.backend_volume = None
        self.local_volume = None
        self.active_audio = False
        self.announcement_engine = None
        self.ducking = False
        self.emergency_engine = None
        self.emergency_pending = False
        self.backend_revision = None
        self.track_id = None
        self.track_title = None
        self.track_artist = None
        self.next_track_title = None
        self.next_track_id = None
        self.active_playlist_name = None
        self.navigation = None
        self.navigation_waiting = False
        self.navigation_result = None
        self.last_error = None

    def set_track(self, track):
        with self.audio_lock:
            if self.navigation_waiting:
                self.navigation_result = "applied"
                self.navigation_waiting = False
            self.track_artist = str(track.get("artist") or "")[:120]
            value = track.get("id")
            self.track_id = value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) else None
            self.track_title = str(track.get("title") or "İsimsiz parça")[:120]
            self.last_error = None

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

    def begin_announcement(self, engine, path):
        with self.audio_lock:
            if self.is_set() or self.paused:
                return False
            self.files.add(path)
            self.announcement_engine = engine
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
                self.announcement_engine = None
                self.ducking = self.emergency_engine is not None
                if not self.is_set() and self.engine and self.active_audio:
                    self.engine.set_volume(self.output_volume(self.current_volume()))

    def bind(self, engine):
        with self.audio_lock:
            self.engine = engine

    def start_audio(self, engine, path, volume):
        with self.audio_lock:
            if self.is_set():
                path.unlink(missing_ok=True)
                return False
            self.files.add(path)
            volume = self.sync_volume(volume)
            engine.start(path, self.output_volume(volume))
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
        with self.audio_lock:
            if self.is_set():
                return self.paused
            paused = not self.paused
            if self.engine and self.active_audio:
                self.engine.pause() if paused else self.engine.resume()
            if self.announcement_engine:
                if paused or self.emergency_engine: self.announcement_engine.pause()
                else: self.announcement_engine.resume()
            self.paused = paused
            return paused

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
        self.dll = ctypes.WinDLL("winmm")
        self.dll.mciSendStringW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p]
        self.dll.mciSendStringW.restype = ctypes.c_uint

    def command(self, text):
        with self.lock:
            if self.thread is None:
                self.commands = queue.Queue()
                self.thread = threading.Thread(target=self._audio_commands, daemon=True)
                self.thread.start()
            done, result = threading.Event(), []
            self.commands.put((text, done, result))
            done.wait()
            if isinstance(result[0], Exception):
                raise result[0]
            return result[0]

    def _audio_commands(self):
        # MCI aliases are thread-local: open/play/status/close must share an owner.
        while True:
            item = self.commands.get()
            if item is None:
                return
            text, done, result = item
            try:
                output = ctypes.create_unicode_buffer(128)
                error = self.dll.mciSendStringW(text, output, len(output), None)
                if error:
                    raise PlayerError(f"Windows ses motoru hatası (kod {error}).")
                result.append(output.value)
            except Exception as exc:
                result.append(exc)
            finally:
                done.set()

    def start(self, path, volume):
        with self.lock:
            self.close()
            try:
                self.command(f'open "{path.resolve()}" type mpegvideo alias {self.alias}')
                self.opened = True
                self.command(f"set {self.alias} time format milliseconds")
                self.set_volume(volume)
                self.command(f"play {self.alias} from 0")
            except PlayerError:
                self.close()
                raise

    def set_volume(self, volume):
        with self.lock:
            if self.opened:
                self.command(f"setaudio {self.alias} volume to {max(0, min(100, volume)) * 10}")

    def playing(self):
        with self.lock:
            return self.opened and self.command(f"status {self.alias} mode") in ("playing", "paused")

    def audible(self):
        with self.lock:
            return self.opened and self.command(f"status {self.alias} mode") == "playing"

    def progress(self):
        with self.lock:
            if not self.opened:
                return None
            try:
                duration = int(self.command(f"status {self.alias} length"))
                position = int(self.command(f"status {self.alias} position"))
            except (PlayerError, ValueError):
                return None
            if duration <= 0 or position < 0 or position > duration:
                return None
            return {"position_ms": position, "duration_ms": duration}

    def pause(self):
        with self.lock:
            if self.opened:
                self.command(f"pause {self.alias}")

    def resume(self):
        with self.lock:
            if self.opened:
                self.command(f"resume {self.alias}")

    def close(self):
        with self.lock:
            try:
                if self.opened:
                    try:
                        self.command(f"close {self.alias}")
                    finally:
                        self.opened = False
            finally:
                if self.thread is not None:
                    self.commands.put(None)
                    self.thread.join()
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
        with tempfile.TemporaryDirectory(prefix="xras-audio-") as directory:
            while not stop.is_set():
                played = False
                cycle_failed = False
                try:
                    try:
                        config = client.config()
                        last_config = config
                        lease = config.get("valid_for_seconds", 300)
                        lease = lease if type(lease) is int and 0 < lease <= 300 else 300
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
                        report("idle", volume=volume)
                        try:
                            cache_key = hashlib.sha256(json.dumps(track, sort_keys=True).encode()).hexdigest()
                            cached = audio_cache.get(cache_key)
                            if cached and cached.exists():
                                path = Path(directory) / (str(track["id"]) + cached.suffix)
                                shutil.copyfile(cached, path)
                            else:
                                path = client.download_track(track, directory, stop)
                                if not stop.is_set():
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
                                if not stop.start_audio(engine, path, config["volume"]):
                                    break
                            else:
                                engine.start(path, config["volume"])
                            played = True
                            if isinstance(stop, PlaybackStop): stop.set_track(track)
                            report("playing", track.get("id"), volume)
                            emit("track", {"title": str(track.get("title") or "İsimsiz parça"),
                                           "artist": str(track.get("artist") or "Sanatçı bilgisi yok")})
                            emit("music", "Çalıyor: " + str(track.get("title") or track["id"]))
                            checked = time.monotonic()
                            progress_checked = 0
                            while not stop.is_set() and engine.playing():
                                if lease_clock() - progress_checked >= 1:
                                    if callable(getattr(type(engine), "progress", None)):
                                        emit("progress", engine.progress())
                                    progress_checked = lease_clock()
                                if isinstance(stop, PlaybackStop):
                                    with stop.audio_lock:
                                        navigation = stop.navigation
                                    if navigation:
                                        break
                                if lease_clock() >= verified_until:
                                    raise PlayerError("Yayın yetkisi ağ kesintisinde yenilenemedi; yeniden bağlanma bekleniyor.")
                                if isinstance(stop, PlaybackStop):
                                    report("idle" if stop.paused else "playing", track.get("id"), stop.current_volume())
                                if stop.wait(poll_seconds):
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
                                        lease = fresh.get("valid_for_seconds", 300)
                                        lease = lease if type(lease) is int and 0 < lease <= 300 else 300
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
                                else:
                                    engine.close()
                            except Exception:
                                cycle_failed = True
                                emit("music", "Ses kaynağı temizlenemedi; tekrar denenecek.")
                                report("retrying", error="playback")
                            finally:
                                if path:
                                    path.unlink(missing_ok=True)
                        if refresh_playlist:
                            break
                    if (not played or cycle_failed) and not stop.is_set():
                        if not cycle_failed:
                            report("retrying", error="no_tracks")
                        emit("music", "Uygun parça yok veya erişilemiyor; tekrar denenecek.")
                        stop.wait(retry_seconds)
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
                    stop.wait(retry_seconds)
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
