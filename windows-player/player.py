"""XRAS Windows Player connection, heartbeat and sequential music playback."""
import base64
import ctypes
from ctypes import wintypes
import json
import ipaddress
from http.client import HTTPException as HTTPTransportError
import os
from pathlib import Path
import queue
import re
import socket
import hashlib
import uuid
import threading
from time import monotonic
import sys
import tkinter as tk
from tkinter import messagebox
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler, HTTPSHandler
from errors import PlayerError
from playback import PlaybackStop
from ui import PlayerView
from compatibility import secure_tls_context, tls_error_message, validate_runtime
from release import VERSION, TEST_BUILD, PILOT_BUILD

HEARTBEAT_SECONDS = 5
MUSIC_COMMAND_SECONDS = 1
DEFAULT_SERVER_ADDRESS = ""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # Never forward a device key to a redirected host.


class Client:
    def __init__(self, address, key):
        parts = urlsplit(address.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.path.rstrip("/") not in ("", "/api"):
            raise PlayerError("Backend adresi http(s)://sunucu[:port] veya /api ile bitmeli.")
        if parts.scheme == "http":
            loopback = parts.hostname.lower() == "localhost"
            try:
                loopback = loopback or ipaddress.ip_address(parts.hostname).is_loopback
            except ValueError:
                pass
            if not loopback:
                raise PlayerError("Uzak backend bağlantısı HTTPS gerektirir. HTTP yalnız loopback geliştirme adreslerinde kullanılabilir.")
        self.base = address.strip().rstrip("/")
        if not self.base.endswith("/api"):
            self.base += "/api"
        self.key = key.strip()
        if not self.key or any(ord(c) < 33 or ord(c) > 126 for c in self.key):
            raise PlayerError("Geçerli bir cihaz anahtarı girin.")
        handlers = [NoRedirect()]
        if parts.scheme == "https":
            handlers.append(HTTPSHandler(context=secure_tls_context()))
        self.opener = build_opener(*handlers)
        self._telemetry_lock = threading.Lock()
        self._telemetry = {}
        self.playback_stop = None
        self.journal = None
        self.live_deliveries = set()
        self.music_ack = None
        self.music_deadline = 0
        self.navigation_ack = None
        self.preparation_protocol = False
        self._download_context = threading.local()
        self.progress_protocol = None
        self.program_store = None
        self.program_controller = None
        self.program_root = None
        self._program_lock = threading.RLock()
        self._warning_attempt = 0
        self.offline_revoked = False
        self.program_wire_supported = False

    def report_playback(self, state, track_id=None, volume=None, error=None):
        # Only enums/IDs/numbers leave the process; never exception text or paths.
        allowed_states = {"idle", "playing", "retrying", "stopped", "error"}
        allowed_errors = {"download", "playback", "authorization", "unexpected", "no_tracks", "tts", "quota", "ack"}
        if self.playback_stop and error in allowed_errors: self.playback_stop.last_error = error
        with self._telemetry_lock:
            self._telemetry = {"playback_state": state if state in allowed_states else "error",
                "current_track_id": track_id if isinstance(track_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", track_id) else None,
                "reported_volume": volume if type(volume) is int and 0 <= volume <= 100 else None,
                "last_playback_error": error if error in allowed_errors else None}

    def request(self, path, body=None, bearer=None):
        headers = {"X-Device-Key": self.key, "Accept": "application/json"}
        if bearer: headers["Authorization"] = "Bearer " + bearer
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        try:
            with self.opener.open(Request(self.base + path, data=data, headers=headers), timeout=10) as response:
                result = json.loads(response.read())
        except HTTPError as exc:
            exc.close()
            if exc.code in (401,403) and (path in ('/player/config','/player/playlist','/player/heartbeat','/player/music-command','/player/music-command/poll') or (path.startswith('/player/music-command/') and path.endswith('/ack'))):self.revoke_offline()
            messages = {401: "Cihaz anahtarı geçersiz veya yetkisiz.",
                        403: "Cihaz, müşteri veya şube pasif. Panelden kontrol edin."}
            raise PlayerError(messages.get(exc.code, f"Backend HTTP {exc.code} hatası."), exc.code) from None
        except (URLError, TimeoutError, OSError, HTTPTransportError) as exc:
            message = tls_error_message(exc)
            if message:
                raise PlayerError(message) from None
            raise PlayerError("Backend bağlantısı kurulamadı. Adresi ve ağı kontrol edin.") from None
        except (ValueError, UnicodeError):
            raise PlayerError("Backend geçerli JSON döndürmedi.") from None
        if not isinstance(result, dict):
            raise PlayerError("Backend yanıtı beklenen yapıda değil.")
        return result

    def config(self):
        try:result = self.request("/player/config")
        except PlayerError as exc:
            if exc.status in (401,403):raise
            result=self.cached_program('config')
            if result is None:raise
            result={**result,'offline_cache':True}
        if not isinstance(result.get("device_id"), str) or not result["device_id"] or not isinstance(result.get("name"), str) or type(result.get("volume")) is not int or not 0 <= result["volume"] <= 100:
            raise PlayerError("Cihaz config yanıtı geçersiz.")
        if self.playback_stop: self.playback_stop.sync_volume(result["volume"], result.get("volume_revision"))
        if self.program_store is not None:self.setup_program(result)
        return result

    def program_path(self):
        directory=self.program_root or Settings().path.parent
        scope=hashlib.sha256((self.base+':'+self.key).encode()).hexdigest()[:32]
        return directory/('program-'+scope+'.bin')

    def revoke_offline(self):
        self.offline_revoked=True
        try:
            from program import ProgramStore
            if self.program_store is None and self.program_path().is_file():self.program_store=ProgramStore(self.program_path())
            if self.program_store:self.program_store.put('revoked',{'value':True})
        except (OSError,PlayerError):pass  # A failed cache write also blocks subsequent cache startup.

    def cached_program(self,key):
        from datetime import datetime,timezone
        from program import ProgramStore
        if self.offline_revoked:return None
        if self.program_store is None:
            if not self.program_path().is_file():return None
            self.program_store=ProgramStore(self.program_path())
        if self.program_store.get('revoked',{}).get('value'):return None
        config=self.program_store.get('config',{})
        try:
            expiry=datetime.fromisoformat(config['automation']['offline_valid_until'])
            if datetime.now(timezone.utc)>=expiry:return None
        except (KeyError,ValueError,TypeError):return None
        return self.program_store.get(key)

    def setup_program(self,config):
        from datetime import datetime,timezone,timedelta
        from program import ProgramStore,Controller,DEFAULT
        with self._program_lock:
            if self.program_store is None:self.program_store=ProgramStore(self.program_path())
            if not config.get('offline_cache'):
                self.offline_revoked=False;self.program_store.put('revoked',{'value':False})
            self.program_wire_supported=bool(config.get('program_wire_supported','automation' in config))
            config['program_wire_supported']=self.program_wire_supported
            if not config.get('automation'):
                config['automation']={'program':dict(DEFAULT),'calendar':{'days':{}},'scope':config.get('device_id',''),
                    'offline_valid_until':(datetime.now(timezone.utc)+timedelta(seconds=config.get('valid_for_seconds',300))).isoformat()}
            auto={**config['automation'],'playlist_id':config.get('current_playlist_id')}
            remaining=max(0,int((datetime.fromisoformat(auto['offline_valid_until'])-datetime.now(timezone.utc)).total_seconds()))
            if not (config.get('playlist') or {}).get('schedule_expires_at'):config['valid_for_seconds']=remaining
            self.program_store.put('config',config)
            if self.playback_stop:
                if self.program_controller:self.program_controller.update(auto)
                else:self.program_controller=Controller(self.playback_stop,self.program_store,auto,self)
            warning=auto.get('warning_audio')
        if warning and monotonic()-self._warning_attempt>=60:
            self._warning_attempt=monotonic()
            if not self.program_store.cached('announcement',warning['id']):
                import tempfile
                try:
                    with tempfile.TemporaryDirectory(prefix='xras-warning-cache-') as directory:
                        self.download_announcement(warning,directory,self.playback_stop)
                except (PlayerError,OSError):pass

    def initialize_journal(self, config, directory=None):
        from delivery_journal import DeliveryJournal
        directory = Path(directory) if directory else Settings().path.parent
        scope = hashlib.sha256((self.base + ":" + config["device_id"]).encode()).hexdigest()[:24]
        if self.journal is None: self.journal = DeliveryJournal(directory / ("deliveries-" + scope + ".bin"))
        self.program_root=directory
        self.setup_program(config)

    def recover_deliveries(self):
        if self.journal is None: return
        for key, record in self.journal.snapshot().items():
            if key in self.live_deliveries: continue
            phase = "completed" if record["phase"] == "completed" else ("failed" if record["phase"] == "prepared" else "uncertain")
            try:
                if record["kind"] == "emergency": self.emergency_state(record["request_id"], phase)
                else: self.delivery_state(record, record["attempt_id"], phase)
                self.journal.write(key)
            except PlayerError as exc:
                if exc.status == 404: self.journal.write(key)
                elif exc.status in (401, 403): raise
                elif self.playback_stop: self.playback_stop.last_error = "ack"

    def login_staff(self, email, password):
        result = self.request("/auth/login", {"email": email, "password": password})
        if not isinstance(result.get("access_token"), str): raise PlayerError("Personel doğrulaması başarısız.")
        return result["access_token"]

    def emergency_status(self): return self.request("/player/emergency")
    def reserve_emergency(self, request_id, text, locale, bearer):
        return self.request("/player/emergency/reserve", {"request_id": request_id,
            "text_hash": hashlib.sha256(text.encode("utf-8")).hexdigest(), "locale": locale}, bearer=bearer)
    def emergency_state(self, request_id, phase):
        return self.request("/player/emergency/" + request_id + "/state", {"phase": phase})
    def prepare_delivery(self, event, attempt_id):
        return self.request("/player/announcements/" + event["id"] + "/prepare", {"event_id": event["event_id"], "attempt_id": attempt_id})
    def delivery_state(self, event, attempt_id, phase):
        return self.request("/player/announcements/" + event["id"] + "/state", {"event_id": event["event_id"], "attempt_id": attempt_id, "phase": phase})

    def heartbeat(self):
        try:
            ip = socket.gethostbyname(socket.gethostname())
        except OSError:
            ip = ""
        with self._telemetry_lock:
            telemetry = dict(self._telemetry)
        if self.playback_stop: telemetry.update(self.playback_stop.telemetry_snapshot())
        self.recover_deliveries()
        result = self.request("/player/heartbeat", {"ip": ip, "version": VERSION, **telemetry})
        if result.get("ok") is not True or not isinstance(result.get("server_time"), str):
            raise PlayerError("Heartbeat yanıtı geçersiz.")
        if self.playback_stop:
            with self.playback_stop.audio_lock:
                for track in result.get("track_metadata", []):
                    if not isinstance(track, dict): continue
                    if track.get("id") == self.playback_stop.track_id:
                        self.playback_stop.track_title = str(track.get("title") or "")[:120]
                        self.playback_stop.track_artist = str(track.get("artist") or "")[:120]
                    if track.get("id") == self.playback_stop.next_track_id:
                        self.playback_stop.next_track_title = str(track.get("title") or "")[:120]
        return result

    def poll_music_command(self):
        stop = self.playback_stop
        if self.navigation_ack:
            cid, deadline = self.navigation_ack
            status = stop.navigation_result
            if status is None and monotonic() >= deadline:
                status = 'failed'
                with stop.audio_lock:
                    if stop.navigation_id == cid:
                        stop.navigation = None
                        stop.navigation_waiting = False
                        stop.transition_phase('failed')
            if status is not None:
                self.send_music_ack(cid, status)
                self.navigation_ack = None
                stop.navigation_result = None
        if self.music_ack:
            cid, status = self.music_ack
            if status is None:
                status = self.playback_stop.navigation_result
                if status is None:
                    if monotonic() < self.music_deadline: status = None
                    else: status = "failed"
                    if status is not None:
                      with self.playback_stop.audio_lock:
                        self.playback_stop.navigation = None
                        self.playback_stop.navigation_waiting = False
            if status is not None:
                self.send_music_ack(cid, status)
                self.music_ack = None
                self.playback_stop.navigation_result = None
        if self.progress_protocol is False:
            result = self.request("/player/music-command")
        else:
            try:
                result = self.request("/player/music-command/poll", self.music_sample())
                self.progress_protocol = result.get("progress_supported") is True
                self.preparation_protocol = result.get('preparation_supported') is True
            except PlayerError as exc:
                if exc.status not in (404, 405): raise
                self.progress_protocol = False
                result = self.request("/player/music-command")
        command = result.get("command")
        if not command: return
        status = "failed"
        stop = self.playback_stop
        try:
            with stop.audio_lock:
                action = command["action"]
                if stop.is_set(): raise PlayerError("Player stopped")
                if action in ("play", "pause"):
                    stop.set_manual_pause(action == 'pause')
                    if action=='play' and stop.policy_paused:raise PlayerError('Program müziği kapalı tutuyor')
                elif action in ("next", "previous"):
                    if not (stop.active_audio or stop.navigation_available): raise PlayerError("Music unavailable")
                    stop.navigation = action
                    stop.navigation_id = command['id']
                    stop.navigation_result = None
                    stop.transition = {'command_id': command['id'], 'phase': 'received', 'track_id': None,
                                       'bytes_received': 0, 'bytes_total': None}
                    stop.trace('command_received', command_id=command['id'], action=action,server_issued_at=command.get('issued_at'))
                    timeout=command.get('timeout_seconds',60)
                    if type(timeout)!=int or not 1<=timeout<=900:timeout=60
                    self.music_deadline = monotonic() + timeout
                    self.navigation_ack = (command['id'], self.music_deadline)
                    stop.music_wake.set()
                    return
                elif action == "volume": stop.set_local_volume(command["volume"])
                else: raise PlayerError("Unknown command")
                status = "applied"
        except Exception:
            pass
        self.music_ack = (command["id"], status)
        self.send_music_ack(command["id"], status)
        self.music_ack = None

    def send_music_ack(self, cid, status):
        body = {"status": status}
        if self.progress_protocol and self.playback_stop:
            body["progress"] = self.music_sample()
        self.request("/player/music-command/" + cid + "/ack", body)

    def music_sample(self):
        sample=self.playback_stop.progress_snapshot()
        if self.preparation_protocol:
            sample['transition_protocol'] = 1
            with self.playback_stop.audio_lock:
                sample['transition'] = dict(self.playback_stop.transition) if self.playback_stop.transition else None
        if not self.program_wire_supported:
            sample.pop('program_phase',None);sample.pop('program_status',None)
        return sample

    def prepare_tracks(self, directory, stop):
        from preparation import PreparedMusic
        from delivery_journal import DeliveryJournal
        if self.program_store:
            journal = DeliveryJournal(self.program_store.path.with_suffix('.metrics.bin'), self.program_store.journal.protector)
            def persist(record):
                journal.write('events', {'items': list(stop.timing_events)[-64:]})
            stop.trace_hook = persist
        return PreparedMusic(self, directory, stop)

    def playlist(self):
        try:result = self.request("/player/playlist")
        except PlayerError as exc:
            if exc.status in (401,403):raise
            result=self.cached_program('playlist')
            if result is None:raise
            config=self.program_store.get('config',{})
            if (result.get('playlist') or {}).get('id')!=config.get('current_playlist_id'):
                raise PlayerError('Önbellek playlist güncel yayın yetkisiyle eşleşmiyor.') from None
        if not isinstance(result.get("tracks"), list) or (result.get("playlist") is not None and not isinstance(result["playlist"], dict)):
            raise PlayerError("Playlist yanıtı geçersiz.")
        if self.program_store:self.program_store.put('playlist',result)
        return result

    def download_track(self, track, directory, stop):
        return self.download_cached_audio(track,directory,stop,'track')

    def announcements(self):
        result = self.request("/player/announcements")
        if not isinstance(result.get("events"), list):
            raise PlayerError("Anons yanıtı geçersiz.")
        for event in result["events"]:
            if (not isinstance(event, dict) or not isinstance(event.get("event_id"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", event["event_id"])):
                raise PlayerError("Anons olay kimliği geçersiz.")
        return result

    def claim_announcement(self, event):
        aid = event.get("id")
        if not isinstance(aid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", aid):
            raise PlayerError("Anons kimliği geçersiz.")
        result = self.request("/player/announcements/" + aid + "/claim", {"event_id": event["event_id"]})
        if type(result.get("claimed")) is not bool:
            raise PlayerError("Anons tüketim yanıtı geçersiz.")
        return result["claimed"]

    def download_announcement(self, event, directory, stop):
        return self.download_cached_audio(event,directory,stop,'announcement')

    def download_cached_audio(self,track,directory,stop,kind):
        import shutil
        tid=track.get('id')
        if not isinstance(tid,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',tid) or track.get('stream_url')!='/api/audio/'+kind+'/'+tid:
            return self.download_audio(track,directory,stop,kind)
        store=self.program_store
        if self.offline_revoked or (store and store.get('revoked',{}).get('value')):raise PlayerError('Çevrimdışı yayın yetkisi kaldırılmış',403)
        started=monotonic()
        from preparation import media_key
        version=media_key(track)
        stored=store.get('media:'+kind+':'+tid,{}) if store else {}
        matching=stored.get('version')==version or (stored.get('version') is None and not track.get('storage_path'))
        cached=store.cached(kind,tid) if store and matching else None
        if self.playback_stop and kind=='track':
            self.playback_stop.trace('cache_check', track_id=tid, hit=bool(cached), elapsed_ms=round((monotonic()-started)*1000,2))
        if cached:
            suffix=store.get('media:'+kind+':'+tid,{}).get('suffix','.mp3')
            if suffix not in ('.mp3','.wav','.m4a','.ogg','.aac'):suffix='.mp3'
            path=Path(directory)/(tid+suffix)
            if stop.is_set():raise PlayerError('İndirme durduruldu')
            try:os.link(str(cached),str(path))
            except OSError:shutil.copyfile(cached,path)
            return path
        path=self.download_audio(track,directory,stop,kind)
        if store:
            try:store.keep(kind,tid,path,version=version)
            except OSError:pass
        return path

    def download_audio(self, track, directory, stop, kind):
        tid = track.get("id")
        if kind not in ("track", "announcement") or not isinstance(tid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", tid) or track.get("stream_url") != f"/api/audio/{kind}/{tid}":
            raise PlayerError("Parça audio adresi geçersiz.")
        # Construct the URL ourselves: never send a device key to a metadata URL.
        request = Request(self.base + "/audio/" + kind + "/" + tid, headers={"X-Device-Key": self.key})
        path = None
        try:
            limit = (500 if kind == "track" else 25) * 1024 * 1024
            deadline = monotonic() + (900 if kind == "track" else 300)
            if self.playback_stop and kind=='track':self.playback_stop.trace('download_start',track_id=tid)
            started=monotonic()
            with self.opener.open(request, timeout=5) as response:
                declared = response.headers.get("Content-Length")
                try:
                    expected = int(declared) if declared is not None else None
                except (TypeError, ValueError):
                    raise PlayerError("Audio aktarım boyutu geçersiz.") from None
                if expected is not None and not 0 < expected <= limit:
                    raise PlayerError("Audio aktarım boyutu geçersiz.")
                extensions = {"audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/x-wav": ".wav",
                              "audio/mp4": ".m4a", "audio/ogg": ".ogg", "audio/aac": ".aac"}
                ext = extensions.get(response.headers.get_content_type())
                if not ext:
                    raise PlayerError("Audio yanıtı desteklenen ses türünde değil.")
                path = Path(directory) / (tid + ext)
                size = 0
                with path.open("wb") as output:
                    while not stop.is_set():
                        if monotonic() >= deadline:
                            raise PlayerError("Ses indirme süre sınırını aştı.")
                        chunk = response.read1(64 * 1024) if callable(getattr(type(response),'read1',None)) else response.read(64 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > limit:
                            raise PlayerError("Ses dosyası boyut sınırını aşıyor.")
                        output.write(chunk)
                        callback=getattr(self._download_context,'progress',None)
                        hint=track.get('file_size',track.get('size_bytes'))
                        total=expected or (hint if type(hint)==int and 0<hint<=limit else None)
                        if callback:callback(size,total)
                if stop.is_set() or size == 0:
                    raise PlayerError("Ses indirme durduruldu veya dosya boş.")
                if expected is not None and size != expected:
                    raise PlayerError("Ses aktarımı tamamlanmadı; tekrar denenecek.")
            if self.playback_stop and kind=='track':self.playback_stop.trace('download_complete',track_id=tid,bytes_received=size,elapsed_ms=round((monotonic()-started)*1000,2))
            return path
        except HTTPError as exc:
            if exc.code in (401,403):self.revoke_offline()
            exc.close()
            if path:
                path.unlink(missing_ok=True)
            raise PlayerError(f"Audio erişimi reddedildi (HTTP {exc.code}).", exc.code) from None
        except Exception as exc:
            if path:
                path.unlink(missing_ok=True)
            if isinstance(exc, PlayerError):
                raise
            message = tls_error_message(exc)
            if message:
                raise PlayerError(message) from None
            raise PlayerError("Ses indirilemedi. Ağ bağlantısı tekrar denenecek.") from None


class Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def protect(data, decrypt=False):
    """DPAPI current-user protection; ciphertext works only for this Windows user."""
    if os.name != "nt":
        raise PlayerError("Güvenli anahtar saklama Windows gerektirir.")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        function = crypt.CryptUnprotectData
        function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        args = [ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)]
    else:
        function = crypt.CryptProtectData
        function.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        args = [ctypes.byref(source), "XRAS device key", None, None, None, 1, ctypes.byref(target)]
    function.restype = wintypes.BOOL
    if not function(*args):
        raise PlayerError(f"Windows güvenli anahtar saklama işlemi başarısız (kod {ctypes.get_last_error()}).")
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class Settings:
    def __init__(self, path=None):
        self.path = Path(path) if path else Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / ("XRASPlayerPilot014Test" if PILOT_BUILD else "XRASPlayerTest" if TEST_BUILD else "XRASPlayer") / "settings.json"

    def save(self, client):
        encrypted = base64.b64encode(protect(client.key.encode())).decode("ascii")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"address": client.base, "protected_key": encrypted}), encoding="utf-8")
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def load(self):
        if not self.path.exists():
            return None
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            key = protect(base64.b64decode(data["protected_key"], validate=True), decrypt=True).decode()
            return Client(data["address"], key)
        except (ValueError, KeyError, OSError, PlayerError):
            raise PlayerError("Kayıtlı kurulum okunamadı. Adresi ve cihaz anahtarını yeniden girin.") from None


def run_music_commands(client, stop, shutdown, emit, interval=MUSIC_COMMAND_SECONDS):
    """One command consumer, independent of heartbeat/DNS/delivery recovery."""
    while not stop.is_set() and not shutdown.is_set():
        delay = interval
        try:
            client.poll_music_command()
        except (PlayerError, OSError) as exc:
            emit("music", str(exc))
            if isinstance(exc, PlayerError) and exc.status in (401, 403):
                stop.set()
                return
            delay = max(interval, HEARTBEAT_SECONDS)
        except Exception:
            emit("music", "Müzik komut işleyicisi durdu; yeniden bağlanın.")
            stop.set()
            return
        if shutdown.wait(delay):
            break


def run_session(client, stop, emit, save=None, interval=HEARTBEAT_SECONDS):
    shutdown = threading.Event()
    worker = None
    policy_worker = None

    def session_event(kind, value):
        nonlocal worker,policy_worker
        # Start only after successful device configuration and credential save.
        if (kind == "config" and worker is None and not stop.is_set()
                and callable(getattr(type(client), "poll_music_command", None))
                and isinstance(client.playback_stop, PlaybackStop)):
            worker = threading.Thread(target=run_music_commands,
                args=(client, stop, shutdown, emit), daemon=True)
            worker.start()
        if kind=='config' and policy_worker is None and isinstance(client,Client) and client.program_controller:
            policy_worker=threading.Thread(target=client.program_controller.run,args=(shutdown,),daemon=True)
            policy_worker.start()
        emit(kind, value)

    try:
        _run_session(client, stop, session_event, save, interval)
    finally:
        shutdown.set()
        if policy_worker is not None:
            stop.set();policy_worker.join()
        if worker is not None:
            # The parent is tracked by App's Exit drain; do not orphan a worker
            # or let an in-flight old command affect a replacement session.
            stop.set()
            worker.join()


def _run_session(client, stop, emit, save=None, interval=HEARTBEAT_SECONDS):
    """Validate before saving, heartbeat immediately, retry network errors periodically."""
    verified = False
    while not stop.is_set():
        try:
            if not verified:
                config = client.config()
                if callable(getattr(type(client), "initialize_journal", None)):
                    client.initialize_journal(config)
                    client.recover_deliveries()
                if stop.is_set():
                    break
                if save:
                    save(client)
                verified = True
                emit("config", config)
            if stop.is_set():
                break
            result = client.heartbeat()
            if stop.is_set():
                break
            emit("online", result["server_time"])
        except (PlayerError, OSError) as exc:
            emit("error", str(exc))
            if isinstance(exc, PlayerError) and exc.status in (401, 403):
                emit("stopped", None)
                return
        if stop.wait(interval):
            break
    emit("stopped", None)


class App:
    def __init__(self, root, instance=None, tray_factory=None, autostart=None):
        self.root, self.settings = root, Settings()
        self.events, self.stop = queue.Queue(), PlaybackStop()
        self.generation = 0
        self.session_lock = threading.Lock()
        self.entries = []
        self.worker = None
        self.music_worker = None
        self.instance = instance
        self.tray = None
        self.desktop_events = queue.Queue()
        self.sessions = []
        self.workers = []
        self.exiting = False
        self.address, self.key = tk.StringVar(value=DEFAULT_SERVER_ADDRESS), tk.StringVar()
        self.status, self.device = tk.StringVar(value="Bağlantı bekleniyor"), tk.StringVar()
        self.music_status = tk.StringVar(value="Müzik bekleniyor")
        from desktop import AutoStart
        self.autostart = autostart or AutoStart()
        self.start_at_login = tk.BooleanVar(value=False)
        try:
            self.start_at_login.set(self.autostart.enabled())
        except (OSError, PlayerError):
            self.status.set("Windows başlangıç kaydı okunamadı.")
        self.view = PlayerView(self)
        self.entries, self.button = self.view.entries, self.view.connect_button
        if tray_factory:
            self.tray = tray_factory(root, self.desktop_events.put)
        try:
            client = self.settings.load()
            if client:
                self.address.set(client.base)
                self.key.set(client.key)
                root.after(0, self.connect)
                if "--background" in sys.argv and self.tray:
                    root.after(0, self.hide_to_tray)
            else:
                self.pairing_after = root.after(0, self.view.open_pairing)
        except PlayerError as exc:
            self.status.set(str(exc))
            self.pairing_after = root.after(0, self.view.open_pairing)
        root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)
        self.poll_id = root.after(100, self.poll)

    def connect(self):
        if self.exiting:
            return
        if not self.stop.is_set() and ((self.worker and self.worker.is_alive()) or (self.music_worker and self.music_worker.is_alive())):
            return
        try:
            client = Client(self.address.get(), self.key.get())
        except PlayerError as exc:
            messagebox.showerror("Kurulum", str(exc))
            return
        self.stop = PlaybackStop()
        self.sessions = [stop for stop in self.sessions if not stop.is_set()]
        self.sessions.append(self.stop)
        self.workers = [worker for worker in self.workers if worker.is_alive()]
        with self.session_lock:
            self.generation += 1
        generation = self.generation
        session_stop = self.stop
        self.music_worker = None
        self.last_presentation = None
        self.client = client
        client.playback_stop = session_stop
        self.emergency_busy = False
        self.update_busy = False
        self.button.configure(state="disabled")
        for entry in self.entries:
            entry.configure(state="disabled")
        self.status.set("Config doğrulanıyor…")
        if getattr(self, "view", None):
            self.view.reset()
        def save_current(client):
            with self.session_lock:
                if generation == self.generation and not session_stop.is_set():
                    self.settings.save(client)
        self.worker = threading.Thread(target=run_session, args=(client, session_stop, lambda kind, value: self.events.put((generation, kind, value)), save_current), daemon=True)
        self.worker.start()
        self.workers.append(self.worker)

    def stop_connection(self):
        with self.session_lock:
            self.generation += 1  # Ignore any late event from the old connection.
        try:
            self.stop.set()
        except (PlayerError, OSError) as exc:
            self.music_status.set(str(exc))
        else:
            self.music_status.set("Müzik durduruldu.")
        self.button.configure(state="normal")
        for entry in self.entries:
            entry.configure(state="normal")
        self.status.set("Bağlantı durduruldu.")
        if getattr(self, "view", None):
            self.view.reset()

    def set_volume(self, volume):
        if self.exiting or self.stop.is_set():
            return
        try:
            self.stop.set_local_volume(volume)
        except (PlayerError, OSError) as exc:
            self.view.music_event("music", str(exc))

    def refresh_emergency(self):
        if self.exiting or self.stop.is_set() or not getattr(self, "client", None): return
        generation, client = self.generation, self.client
        def work():
            try: self.events.put((generation, "emergency_quota", client.emergency_status()))
            except PlayerError: self.events.put((generation, "emergency_error", "Hak bilgisi alınamadı; bağlantıyı kontrol edin."))
        worker = threading.Thread(target=work, daemon=True)
        worker.start(); self.workers.append(worker)

    def check_updates(self):
        if self.exiting or self.stop.is_set() or not getattr(self, "client", None):
            self.view.update_status.set("Güncelleme kontrolü için önce cihazı doğrulayın.")
            return
        if getattr(self, "update_busy", False): return
        self.update_busy = True
        generation, client = self.generation, self.client
        self.view.update_status.set("Güncelleme bilgisi kontrol ediliyor…")
        def work():
            from updates import select_release
            text = "Güncelleme bilgisi alınamadı veya doğrulanamadı."
            try:
                release = select_release(client.request("/player/releases"))
                text = ("Yeni sürüm " + release["version"] + ": yönetici hash/imza doğrulamasıyla kurabilir. Otomatik kurulum yok.") if release else "Bu hedef için daha yeni yayınlanmış sürüm yok."
            except PlayerError: pass
            finally: self.events.put((generation, "update_result", text))
        worker = threading.Thread(target=work, daemon=True)
        worker.start(); self.workers.append(worker)

    def publish_emergency(self, text, email, password):
        if self.exiting or self.stop.is_set() or getattr(self, "emergency_busy", False): return
        if not text.strip() or len(text) > 100 or not email.strip() or not password:
            self.view.emergency_result(False, "Metin ve yetkili personel bilgilerini girin."); return
        self.emergency_busy = True
        self.stop.emergency_pending = True
        self.view.emergency_working()
        generation, client, session = self.generation, self.client, self.stop
        from emergency import run_emergency
        def work():
            try:
                result = run_emergency(client, session, text, email, password)
                self.events.put((generation, "emergency_result", result))
            except Exception:
                self.events.put((generation, "emergency_result", {"ok": False, "message": "Acil anons başarısız; tekrar bağlanıp hak durumunu kontrol edin."}))
            finally: session.emergency_pending = False
        worker = threading.Thread(target=work, daemon=True)
        worker.start(); self.workers.append(worker)

    def poll(self):
        if getattr(self, "exiting", False):
            return
        if getattr(self, "instance", None) and self.instance.open_requested():
            self.show_window()
        desktop_events = getattr(self, "desktop_events", None)
        while desktop_events is not None and not desktop_events.empty():
            action = desktop_events.get_nowait()
            if action == "exit":
                self.close()
                return
            if action == "open":
                self.show_window()
            elif action == "announcement" and getattr(self, "view", None):
                self.view.open_announcement()
            elif action == "repair_tray":
                if not self.tray.ensure_visible():
                    self.show_window()
            elif action == "tray_error":
                self.show_window()
                self.status.set("Sistem tepsisi işlemi başarısız; Player penceresi açıldı.")
        while not self.events.empty():
            generation, kind, value = self.events.get_nowait()
            if generation != self.generation:
                continue
            if kind == "config":
                self.device.set(f"{value['name']} | Cihaz: {value['device_id']} | Ses: %{value['volume']}")
                self.refresh_emergency()
                if getattr(self, "view", None):
                    self.view.config_received(value)
                if not self.stop.is_set() and not (self.music_worker and self.music_worker.is_alive()):
                    from playback import run_music
                    self.music_worker = threading.Thread(target=run_music, args=(self.client, self.stop, lambda kind, value, generation=generation: self.events.put((generation, kind, value))), daemon=True)
                    self.music_worker.start()
                    self.workers.append(self.music_worker)
            elif kind == "online":
                self.status.set(f"Bağlı — Son heartbeat (UTC): {value}")
            elif kind == "error":
                self.status.set(value)
            elif kind == "stopped":
                was_stopping = self.stop.is_set()
                self.stop.set()
                self.button.configure(state="normal")
                for entry in self.entries:
                    entry.configure(state="normal")
                if was_stopping:
                    self.status.set("Bağlantı durduruldu.")
                if getattr(self, "view", None):
                    self.view.reset()
                    if not was_stopping:
                        self.view.open_pairing()
            elif kind == "music":
                self.music_status.set(value)
            elif kind == "emergency_quota":
                self.view.emergency_quota(value)
            elif kind == "emergency_result":
                self.emergency_busy = False
                self.view.emergency_result(value["ok"], value["message"])
                self.refresh_emergency()
            elif kind == "emergency_error":
                self.view.emergency_result(False, value)
            elif kind == "update_result":
                self.update_busy = False
                self.view.update_status.set(value)
            if kind in ("track", "volume", "music") and getattr(self, "view", None):
                self.view.music_event(kind, value)
        if isinstance(self.stop, PlaybackStop) and getattr(self, "view", None) and not self.stop.is_set():
            with self.stop.audio_lock:
                volume = self.stop.current_volume()
                presentation = ((self.stop.track_title, self.stop.track_artist, self.stop.track_duration)
                                if self.stop.active_audio and self.stop.track_title else None)
            if type(volume) is int:
                self.view.sync_volume(volume)
            if presentation and presentation != getattr(self, "last_presentation", None):
                self.view.music_event("track", {"title": presentation[0], "artist": presentation[1] or "Sanatçı bilgisi yok", "duration": presentation[2]})
                self.last_presentation = presentation
            if ((self.stop.active_audio or self.stop.program_controller is not None)
                    and monotonic() - getattr(self, "last_progress_update", 0) >= 1):
                self.view.music_event("progress", self.stop.progress_snapshot())
                self.last_progress_update = monotonic()
        self.poll_id = self.root.after(100, self.poll)

    def toggle_autostart(self):
        enabled = self.start_at_login.get()
        try:
            self.autostart.set_enabled(enabled)
        except (OSError, PlayerError):
            self.start_at_login.set(not enabled)
            messagebox.showerror("Windows başlangıcı", "Başlangıç kaydı değiştirilemedi. Python kurulumunu ve kullanıcı izinlerini kontrol edin.")

    def hide_to_tray(self):
        if self.exiting:
            return
        if self.tray and self.tray.ensure_visible():
            if getattr(self, "view", None):
                self.view.hide_auxiliary()
            self.root.withdraw()
        else:
            self.status.set("Sistem tepsisi kullanılamıyor. Kapatmak için Çıkış düğmesini kullanın.")

    def show_window(self):
        if not self.exiting:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()

    def close(self):
        """Real Exit: stop immediately, then drain every current/previous session."""
        if self.exiting:
            return
        self.exiting = True
        if getattr(self, "pairing_after", None):
            self.root.after_cancel(self.pairing_after)
        self.root.after_cancel(self.poll_id)
        self.stop_connection()
        for stop in self.sessions:
            try:
                stop.set()
            except (PlayerError, OSError):
                self.music_status.set("Ses kaynakları kapatılırken hata oluştu.")
        if self.tray:
            self.tray.close()
        self.show_exit_progress()

    def show_exit_progress(self):
        self.status.set("Player kapanıyor; bekleyen ağ işlemleri tamamlanıyor…")
        self.button.configure(state="disabled")
        for entry in self.entries:
            entry.configure(state="disabled")
        self.finish_exit()

    def finish_exit(self):
        if any(worker.is_alive() for worker in self.workers):
            self.root.after(100, self.finish_exit)
            return
        for worker in self.workers:
            worker.join()
        if self.instance:
            self.instance.close()
            self.instance = None
        self.root.destroy()


def main():
    from desktop import SingleInstance, WindowsTray
    instance = None
    root = None
    app = None
    try:
        validate_runtime()
        instance = SingleInstance()
        if not instance.primary:
            return
        root = tk.Tk()
        app = App(root, instance=instance, tray_factory=WindowsTray)
        root.mainloop()
    except Exception as exc:
        # Never display exception strings: HTTP exceptions may contain credentials.
        import sys
        if "--debug" in sys.argv:
            import traceback
            traceback.print_tb(sys.exc_info()[2])  # Stack frames only, no exception values.
        message = str(exc) if isinstance(exc, PlayerError) else "Player başlatılamadı veya beklenmedik hata oluştu. Kurulumu onarın ve Windows ses/sertifika bileşenlerini kontrol edin."
        messagebox.showerror("XRAS Windows Player", message)
    finally:
        if app:
            for stop in app.sessions:
                try:
                    stop.set()
                except (PlayerError, OSError):
                    pass
            for worker in app.workers:
                worker.join()
            if app.tray:
                app.tray.close()
        if instance:
            instance.close()
        if root:
            try:
                root.destroy()
            except tk.TclError:
                pass


if __name__ == "__main__":
    main()
